"""Load the user's profile: skills, background, and target roles.

The profile lives outside the repo (default: ~/.applymap/profile.yaml) so
personal details are never committed. See examples/profile.example.yaml.
"""

from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any, Dict, List

import yaml

from . import matcher

DEFAULT_PROFILE_PATH = Path(os.environ.get("APPLYMAP_PROFILE", "~/.applymap/profile.yaml")).expanduser()


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys.

    A hand-edited profile with two `skills:` blocks used to load fine
    with the second silently winning, so half the skills vanished with
    no warning. A repeated key is almost always a copy-paste slip:
    fail loudly instead of dropping data.
    """


def _construct_mapping_no_duplicates(loader, node):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        try:
            if key in mapping:
                raise yaml.YAMLError(
                    f"duplicate key {key!r} in profile — the first value "
                    "is silently dropped by plain YAML parsers"
                )
        except TypeError:
            raise yaml.YAMLError(
                f"unsupported mapping key {key!r} in profile"
            ) from None
        mapping[key] = loader.construct_object(value_node, deep=True)
    return mapping


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping_no_duplicates,
)

# Fields normalize() knows. Anything else in the YAML is silently
# ignored — usually a typo, which check-profile now flags.
KNOWN_FIELDS = {"name", "headline", "location", "target_roles", "skills", "experience"}


def unknown_fields(data: Dict[str, Any]) -> List[str]:
    """Top-level keys normalize() doesn't know, sorted for stable output.

    A hand-edited profile can hold a non-string key (a bare `123:` line
    in YAML): report it as text instead of crashing difflib's
    get_close_matches, which only accepts strings.
    """
    return sorted(str(key) for key in set(data) - KNOWN_FIELDS)


def _read_profile_yaml(path: str | Path | None = None) -> Dict[str, Any]:
    """Read the profile YAML mapping without normalizing it."""
    resolved = Path(path).expanduser() if path else DEFAULT_PROFILE_PATH
    if not resolved.exists():
        raise FileNotFoundError(
            f"Profile not found at {resolved}. Run `applymap init-profile` to create one, "
            "or set APPLYMAP_PROFILE to its location."
        )
    try:
        with open(resolved, "r", encoding="utf-8") as fh:
            data = yaml.load(fh, Loader=_StrictLoader) or {}
    except yaml.YAMLError as exc:
        raise RuntimeError(
            f"Profile at {resolved} is not valid YAML: {exc}. "
            "Fix the syntax (quoting, indentation, brackets), then try again."
        ) from exc
    except UnicodeDecodeError as exc:
        # A profile saved in a legacy encoding used to escape as a raw
        # traceback; posting files already get the friendly version of
        # this error (see cli._read_posting).
        raise RuntimeError(
            f"Profile at {resolved} is not valid UTF-8 text. "
            "Save it as plain UTF-8 text and try again."
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(
            f"Profile at {resolved} must be a YAML mapping of profile fields, "
            f"but contains {type(data).__name__}."
        )
    return data


def load_raw_profile(path: str | Path | None = None) -> Dict[str, Any]:
    """Load the profile YAML mapping without normalizing (for typo checks)."""
    return _read_profile_yaml(path)


def load_profile(path: str | Path | None = None) -> Dict[str, Any]:
    """Load a profile YAML file and return a normalized dict."""
    return normalize(_read_profile_yaml(path))


def _is_scalar(value) -> bool:
    """True for a plain YAML scalar a list field can hold.

    A mapping or sequence nested in `skills:` (a `- {a: b}` line in
    hand-edited YAML) used to stringify into garbage like "{'a': 'b'}"
    that matched nothing and leaked into reports and cover letters.
    Only real scalars belong in these lists. A bool is not one: an
    unquoted `yes` in YAML parses as True, which used to become the
    skill "true" or the name "True". Neither is a non-finite float: a
    `.nan` or `.inf` in hand-edited YAML used to stringify into "nan"
    and "inf" and leak the same way.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return isinstance(value, (str, int, float))


def _skill_parts(value) -> List[str]:
    """The skill(s) one profile skill entry names.

    A bare `skills: python, javascript` (issue #75) parses as a single
    YAML string; splitting it here loads the two real skills instead
    of one bogus skill that never matches a posting. A non-string
    scalar (a bare `123`) has no commas to split.

    The same slip with other separators: "python; javascript",
    "python+java", and "python/java" are one string too, so they split
    the same way. A plus next to another plus is not a separator, so
    "c++" survives (same guard as the matcher's compound split), and a
    slash only splits when the whole entry is not already one skill —
    "ci/cd" stays whole, "python/java" names two. The plain-English
    form ("python and java") splits the same way; "android" has no
    spaces around the "and", so it survives whole. "&" and "|" lists
    split too, and a known slash skill ("ci/cd") stays whole even
    next to another separator ("python and ci/cd").
    """
    if not isinstance(value, str):
        return [str(value).strip().lower()]
    parts = []
    for chunk in re.split(r"[,;]", value):
        chunk = chunk.strip().lower()
        if not chunk:
            continue
        # Split the word separators before the slash check: "python
        # and ci/cd" used to hit the slash split first and shred the
        # known skill "ci/cd" into "ci" + "cd". "&" and "|" lists
        # ("python & java", "java|kotlin") name several skills too.
        for piece in re.split(r"\s+and\s+|\s*[&|]\s*", chunk):
            for sub in re.split(r"(?<!\+)\+(?!\+)", piece):
                sub = sub.strip()
                if not sub:
                    continue
                if "/" in sub and matcher.match_key(sub) not in matcher.SKILL_TOKENS:
                    parts.extend(p.strip() for p in sub.split("/") if p.strip())
                else:
                    parts.append(sub)
    return parts


def normalize(data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize raw profile data into the fields applymap expects."""
    def _as_list(value):
        if value is None:
            # A bare `experience:` (or `skills:`) key in hand-edited YAML is
            # None, not an empty list — treat it as empty instead of
            # producing ["None"].
            return []
        # A hand-edited profile might use a bare `skills: python` instead of
        # a YAML list; wrap it so we never iterate over a string's characters.
        return value if isinstance(value, list) else [value]

    def _as_text(value):
        # The scalar fields used to pass through raw: a bare `name:` in
        # hand-edited YAML is None, and the cover letter opened with
        # "Candidate: None — ...". Coerce like the list fields do. A
        # list or mapping here (a `name:` followed by a list, or a
        # `headline:` mapping) used to stringify into "['Guillermo',
        # 'Barreto']" and leak into cover letters the same way — only
        # real scalars are text, the rest is no value.
        if value is None or not _is_scalar(value):
            return ""
        return str(value).strip()

    profile = {
        "name": _as_text(data.get("name", "")),
        "headline": _as_text(data.get("headline", "")),
        # Coerce non-string skills (e.g. a bare `123` in YAML) to strings so
        # a hand-edited profile never crashes the matcher. A comma-separated
        # string names several skills (see _skill_parts); empty pieces are
        # dropped, not kept as "" skills.
        "skills": [
            part
            for s in _as_list(data.get("skills", []))
            if _is_scalar(s) and s and str(s).strip()
            for part in _skill_parts(s)
            if part
        ],
        # Skills already filtered nulls; experience and target roles did
        # not, so a bare `experience: [null]` in hand-edited YAML leaked
        # the literal string "None" into cover letters and reports.
        "experience": [str(e).strip() for e in _as_list(data.get("experience", []))
                       if _is_scalar(e) and e is not None and str(e).strip()],
        "target_roles": [str(r).strip() for r in _as_list(data.get("target_roles", []))
                         if _is_scalar(r) and r is not None and str(r).strip()],
        "location": _as_text(data.get("location", "")),
    }
    # De-duplicate skills while preserving order.
    profile["skills"] = list(dict.fromkeys(profile["skills"]))
    # Experience and target roles get the same treatment: a repeated line
    # in a hand-edited profile used to repeat in cover letters and reports.
    # Case and spacing don't make it a different line ("Built X" next to
    # "built x" repeated too), so de-dupe on the folded text and keep
    # the first spelling.
    def _dedupe(lines):
        seen = {}
        for line in lines:
            seen.setdefault(" ".join(line.casefold().split()), line)
        return list(seen.values())

    profile["experience"] = _dedupe(profile["experience"])
    profile["target_roles"] = _dedupe(profile["target_roles"])
    return profile


def skill_list(profile: Dict[str, Any]) -> List[str]:
    return list(profile.get("skills", []))
