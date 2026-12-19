"""Optional LLM layer over an OpenAI-compatible API.

Enabled only when APPLYMAP_API_KEY is set. All usage is explicit:
the user runs a command and the request goes out; nothing runs in the
background. No keys are ever stored — the env var is read at call time.
"""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, Optional


def _config() -> Optional[Dict[str, str]]:
    # Strip both values: a pasted key or base URL with surrounding
    # whitespace used to slip through (a whitespace-only key even passed
    # the "is set" check) and fail later with a confusing 401 or a
    # malformed request URL (issue #46).
    api_key = os.environ.get("APPLYMAP_API_KEY", "").strip()
    if not api_key:
        return None
    # A blank base URL falls back to the default, like the model below:
    # a whitespace-only value used to slip through as "" and send
    # requests to the relative URL "/chat/completions".
    base_url = (
        os.environ.get("APPLYMAP_API_BASE", "https://api.openai.com/v1")
        .strip().rstrip("/")
        or "https://api.openai.com/v1"
    )
    return {
        "api_key": api_key,
        "base_url": base_url,
        # The key and base URL are stripped (issue #46); the model was
        # not, so a pasted model name with trailing whitespace 404'd as
        # an unknown model. A blank value falls back to the default.
        "model": os.environ.get("APPLYMAP_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
    }


def is_configured() -> bool:
    """True when an API key is available."""
    return _config() is not None


def _retry_delay_seconds(exc: urllib.error.HTTPError) -> float:
    """Wait before retrying a 429/5xx, honoring Retry-After when the
    server sent one. Capped so a bad header can't stall the CLI."""
    headers = getattr(exc, "headers", None) or {}
    raw = headers.get("Retry-After", 1.0)
    try:
        delay = float(raw)
    except (AttributeError, TypeError, ValueError):
        # Retry-After may be an HTTP-date instead of delay-seconds
        # (RFC 7231): a date header used to fall through to the 1s
        # fallback, retrying minutes before the server asked us to.
        # Honor it when it parses; a garbage value still waits 1s.
        try:
            when = parsedate_to_datetime(str(raw))
        except (TypeError, ValueError, OverflowError):
            return 1.0
        if when is None:
            return 1.0
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        delay = (when - datetime.now(timezone.utc)).total_seconds()
    # NaN parses fine but survives min/max unchanged, and time.sleep(nan)
    # raises ValueError — so a "Retry-After: nan" header used to crash
    # the retry instead of waiting. A non-finite delay is no delay at all.
    if not math.isfinite(delay):
        return 1.0
    return min(max(delay, 0.0), 10.0)


def chat(system: str, user: str, *, max_tokens: int = 800) -> str:
    """Send one chat-completion request and return the assistant text."""
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int):
        # True and 1.5 used to sail into the payload, and a string or
        # None died on the comparison below with a raw TypeError. A
        # token limit is a whole number; say so up front.
        raise ValueError("max_tokens must be a positive integer")
    if max_tokens < 1:
        # A 0 or negative limit goes straight to the API, which rejects
        # it with a confusing provider error. Fail fast, before the key
        # check, so the problem reads as a bad argument, not bad setup.
        raise ValueError("max_tokens must be at least 1")
    cfg = _config()
    if cfg is None:
        raise RuntimeError(
            "APPLYMAP_API_KEY is not set. Export it to enable AI features."
        )
    # A base URL pasted without its scheme (api.openai.com/v1) used to
    # escape as a raw ValueError from urllib, and a file:// base made
    # urlopen try a local path with the key in the headers. Only an
    # http(s) endpoint with a host is an API base.
    parsed_base = urllib.parse.urlparse(cfg["base_url"])
    if parsed_base.scheme not in ("http", "https") or not parsed_base.netloc:
        raise RuntimeError(
            "APPLYMAP_API_BASE must be an http(s) URL like "
            f"https://api.openai.com/v1, got {cfg['base_url']!r}."
        )
    # A base pasted with a query string (Azure-style
    # ?api-version=...) used to get the path glued on after it:
    # /v1?api-version=1/chat/completions. Put the path before the
    # query and drop any fragment, which is never sent to a server.
    endpoint = urllib.parse.urlunparse(
        parsed_base._replace(
            path=parsed_base.path.rstrip("/") + "/chat/completions",
            fragment="",
        )
    )
    payload = {
        "model": cfg["model"],
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
        method="POST",
    )
    raw = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
            break
        except urllib.error.HTTPError as exc:
            # A 429 or 5xx is usually momentary (rate limit, blip): retry
            # once after a short wait instead of wasting the command
            # (issue #57). Anything else (bad key, unknown model) fails
            # right away — retrying those never helps.
            if attempt == 0 and (exc.code == 429 or exc.code >= 500):
                time.sleep(_retry_delay_seconds(exc))
                continue
            # Read a snippet of the error body: a 401 that only says "check
            # your key" hides that the server actually said "Incorrect API key
            # provided", and a quota error looks identical to a bad key — that
            # distinction decides the user's next step. Read at most 512 bytes:
            # a huge error page used to be downloaded and decoded in full
            # before the slice to 200 characters.
            try:
                detail = exc.read(512).decode("utf-8", "replace")[:200]
            except Exception:
                detail = ""
            suffix = f" Server said: {detail}" if detail else ""
            raise RuntimeError(
                f"API request failed with HTTP {exc.code} "
                f"({exc.reason}).{suffix} Check APPLYMAP_API_KEY, APPLYMAP_API_BASE, "
                "and your network connection."
            ) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"API request failed: {exc.reason}. Check APPLYMAP_API_BASE "
                "and your network connection."
            ) from exc
        except (TimeoutError, OSError) as exc:
            # urlopen can surface bare socket timeouts / OS-level network
            # errors that are not wrapped in URLError.
            raise RuntimeError(
                f"API request failed: {exc}. Check APPLYMAP_API_BASE "
                "and your network connection."
            ) from exc
        except UnicodeDecodeError as exc:
            # A 200 with a non-UTF-8 body (bad proxy, misconfigured endpoint)
            # used to escape as a raw traceback (issue #48); same class of
            # bug as the non-JSON body handled below.
            raise RuntimeError(
                "API response was not valid UTF-8 text. Check APPLYMAP_API_BASE "
                "— it may point at a non-API endpoint."
            ) from exc
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        # A proxy or a wrong APPLYMAP_API_BASE can answer 200 with HTML;
        # that used to surface as a bare JSONDecodeError traceback (issue #26).
        raise RuntimeError(
            "API response was not valid JSON. Check APPLYMAP_API_BASE "
            "— it may point at a non-API endpoint."
        ) from exc
    try:
        content = body["choices"][0]["message"]["content"]
        if content is None:
            raise TypeError("message content is null")
        return content.strip()
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        # Cap the repr: a misconfigured endpoint can answer with a huge
        # body, and printing the whole thing would flood the terminal.
        raise RuntimeError(f"Unexpected API response shape: {body!r:.500}") from exc


def _truncate_at_word_boundary(text: str, limit: int = 4000) -> str:
    """Cut a long posting at the last word boundary within the limit.

    A hard slice can end mid-word, so the prompt sent to the model
    trails off with half a token. Cutting at the last whitespace keeps
    the text readable. Falls back to the hard cut when the first
    `limit` characters hold no whitespace at all (one very long word).
    """
    if len(text) <= limit:
        return text
    cut = text[:limit]
    boundary = max(cut.rfind(" "), cut.rfind("\n"), cut.rfind("\t"))
    if boundary <= 0:
        return cut
    return cut[:boundary]


def draft_cover_letter(profile: Dict[str, Any], posting: str, company: str, role: str) -> str:
    """Draft a tailored cover letter. Never invents experience: it only
    works from the profile facts and flags gaps instead of fabricating."""
    skills = ", ".join(profile.get("skills", []))
    experience = "\n".join(f"- {e}" for e in profile.get("experience", []))
    system = (
        "You write honest, concise cover letters. Rules you must follow:\n"
        "1. Only describe experience and skills present in the candidate's profile.\n"
        "2. Never invent companies, metrics, job titles, or projects.\n"
        "3. If the posting asks for something the profile lacks, say the "
        "candidate is 'eager to grow in' it instead of claiming it.\n"
        "4. Keep it under 200 words. First person."
    )
    user = (
        f"Candidate: {profile.get('name', '')} — {profile.get('headline', '')}\n"
        f"Skills: {skills}\n"
        f"Experience:\n{experience}\n\n"
        f"Job posting for {role} at {company}:\n{_truncate_at_word_boundary(posting)}"
    )
    return chat(system, user)


def summarize_gaps(profile: Dict[str, Any], missing: list) -> str:
    """Explain the missing skills in plain language and suggest next steps."""
    system = (
        "You are a pragmatic career coach. Given a candidate's skills and the "
        "skills missing from a job posting, write 3-5 short, concrete study "
        "suggestions. Be specific (docs, tutorials, projects), not motivational."
    )
    user = (
        f"Candidate skills: {', '.join(profile.get('skills', []))}\n"
        f"Missing for this role: {', '.join(missing)}"
    )
    return chat(system, user)
