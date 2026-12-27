"""applymap command-line interface."""

from __future__ import annotations

import argparse
import csv
import datetime
import difflib
import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path

from . import __version__, matcher, profile as profile_mod
from .llm import draft_cover_letter, is_configured, summarize_gaps


# Posting files are plain text: cap what _read_posting loads so a huge
# file passed by mistake doesn't eat all memory. Tests shrink this.
MAX_POSTING_CHARS = 1_000_000


def _read_posting(path: str) -> str:
    """Read a posting file, with a friendly error when it is missing.

    Posting files are plain text, so anything above ~1MB is almost
    certainly a mistake (e.g. a log file passed instead of a posting).
    Overlong files are truncated with a warning rather than read fully
    into memory, so analyze/rank/track still work on the text that
    matters.
    """
    resolved = Path(path).expanduser()
    try:
        with open(resolved, "r", encoding="utf-8") as fh:
            text = fh.read(MAX_POSTING_CHARS + 1)
    except FileNotFoundError:
        raise FileNotFoundError(
            f"Posting file not found: {resolved}. Check the path and try again."
        )
    except UnicodeDecodeError:
        raise RuntimeError(
            f"Posting file {resolved} is not valid UTF-8 text. "
            "Save it as plain UTF-8 text and try again."
        )
    except OSError as exc:
        # IsADirectoryError ("applymap analyze ~/postings/") or a
        # PermissionError would otherwise dump a traceback; main()
        # already turns RuntimeError into a friendly message.
        raise RuntimeError(
            f"Cannot read posting file {resolved}: "
            f"{exc.strerror or exc}."
        ) from exc
    if len(text) > MAX_POSTING_CHARS:
        # stderr, not stdout: the warning used to land in front of the
        # JSON when analyze/rank ran with --json, breaking parsers (issue #31).
        print(f"Warning: {resolved} is over {MAX_POSTING_CHARS:,} characters; "
              f"using only the first {MAX_POSTING_CHARS:,} — this is probably "
              "not a job posting.", file=sys.stderr)
        text = text[:MAX_POSTING_CHARS]
    return text


def cmd_init_profile(args: argparse.Namespace) -> int:
    path = Path(args.path or str(profile_mod.DEFAULT_PROFILE_PATH)).expanduser()
    if path.exists() and not args.force:
        print(f"Profile already exists at {path} (use --force to overwrite).")
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    template = (
        "# applymap profile — your real skills and background. Keep it honest;\n"
        "# every cover letter and score is derived from this file.\n"
        "name: Your Name\n"
        "headline: B.S. Software Engineering student, IT support technician\n"
        "location: Chicago, IL\n"
        "target_roles:\n"
        "  - Software Development Engineer\n"
        "  - Backend Developer\n"
        "skills:\n"
        "  - python\n"
        "  - javascript\n"
        "  - typescript\n"
        "  - react\n"
        "  - sql\n"
        "  - git\n"
        "  - linux\n"
        "  - docker\n"
        "  - fastapi\n"
        "experience:\n"
        "  - Resolved thousands of support tickets across switches, routers, and access points\n"
        "  - Automated routine tasks with Python scripts, saving ~31 hours/week\n"
    )
    path.write_text(template, encoding="utf-8")
    print(f"Created profile template at {path}. Edit it with your real details.")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    prof = profile_mod.load_profile(args.profile)
    posting = _read_posting(args.posting)
    required = matcher.extract_required_skills(posting)
    report = matcher.match(prof["skills"], required)
    report["mentions"] = matcher.skill_mentions(posting, required)

    if args.json:
        # Machine-readable output for scripting (e.g. piping into jq).
        if args.ai:
            # --ai used to be silently ignored alongside --json (issue #12):
            # the gap analysis now rides along as a field, or null with a
            # warning when it can't run.
            if is_configured() and report["missing"]:
                report["gap_analysis"] = summarize_gaps(prof, report["missing"])
            else:
                report["gap_analysis"] = None
                reason = (
                    "no missing skills to analyze"
                    if not report["missing"]
                    else "APPLYMAP_API_KEY is not set"
                )
                print(f"Warning: --ai had no effect ({reason}).",
                      file=sys.stderr)
        print(json.dumps(report, indent=2))
        return 0

    if report["score"] is None:
        # No recognizable skills (issue #10): printing "Fit score: 0/100"
        # here would be indistinguishable from a posting that matched
        # nothing.
        print("(No recognizable tech skills found in the posting — "
              "the fit score is not meaningful.)")
        return 0

    print(f"Fit score: {report['score']}/100\n")
    if report["matched"]:
        print("Matched skills:")
        for s in report["matched"]:
            print(f"  + {s} (mentioned {report['mentions'][s]}x)")
    if report["missing"]:
        print("\nMissing skills:")
        for s in report["missing"]:
            print(f"  - {s} (mentioned {report['mentions'][s]}x)")

    if args.ai:
        if not is_configured():
            print("\nAI features need APPLYMAP_API_KEY. Skipping AI summary.")
            return 0
        if not report["missing"]:
            # Nothing to analyze — skip the paid API call entirely.
            print("\nNo missing skills — nothing for the AI gap analysis to cover.")
            return 0
        print("\n--- AI gap analysis ---")
        print(summarize_gaps(prof, report["missing"]))
    return 0


def _unique_labels(postings: list) -> list:
    """(label, text) pairs with a unique label for every posting.

    cmd_rank labels postings by filename stem, so backend.txt in two
    different folders prints as two identical rows. Suffix later copies
    with (2), (3), ... so every ranking row maps back to its file.
    """
    seen: dict = {}
    used: set = set()
    labeled = []
    for path, text in postings:
        stem = Path(path).stem
        seen[stem] = seen.get(stem, 0) + 1
        label = stem if seen[stem] == 1 else f"{stem} ({seen[stem]})"
        # A posting literally named "a (2).txt" can already hold the
        # suffixed label (or be handed it later): keep bumping the
        # suffix until the label is actually unused.
        suffix = seen[stem]
        while label in used:
            suffix += 1
            label = f"{stem} ({suffix})"
        used.add(label)
        labeled.append((label, text))
    return labeled


def cmd_rank(args: argparse.Namespace) -> int:
    prof = profile_mod.load_profile(args.profile)
    postings = []
    for path in args.postings:
        postings.append((path, _read_posting(path)))
    ranked = matcher.rank_postings(prof["skills"], _unique_labels(postings))
    # A None score (no recognizable skills, issue #10) is not comparable
    # to --min-score: it always shows, sorted last, as "n/a".
    hidden = [r for r in ranked
              if r["score"] is not None and r["score"] < args.min_score]
    ranked = [r for r in ranked
              if r["score"] is None or r["score"] >= args.min_score]
    # --limit keeps only the top N after scoring and filtering, so a long
    # posting list stays readable; the cut-off count is reported below.
    limited = []
    if args.limit is not None and len(ranked) > args.limit:
        limited = ranked[args.limit:]
        ranked = ranked[:args.limit]
    if args.json:
        # Machine-readable output for scripting (e.g. piping into jq).
        print(json.dumps(ranked, indent=2))
        # The hidden/limited counts that text mode prints after the rows
        # never made it into --json output (issue #53): a scripted run
        # silently lost postings. They go to stderr so the JSON on
        # stdout stays parseable, same rule as the CSV notice below.
        if hidden:
            print(f"({len(hidden)} posting(s) below --min-score {args.min_score} hidden)",
                  file=sys.stderr)
        if limited:
            print(f"({len(limited)} posting(s) below --limit {args.limit} hidden)",
                  file=sys.stderr)
    else:
        for r in ranked:
            score_txt = (f"{r['score']:>3}/100"
                         if r["score"] is not None else "  n/a")
            # The tie-breaker is mention depth (rank_postings sorts equal
            # scores by it), but the rows never showed it — two postings
            # at the same score looked arbitrarily ordered.
            depth_txt = (f", depth {r['depth']}"
                         if r.get("depth") is not None else "")
            print(f"{score_txt}  {r['label']}  "
                  f"({len(r['matched'])}/{len(r['required'])} skills{depth_txt})")
        if hidden:
            print(f"({len(hidden)} posting(s) below --min-score {args.min_score} hidden)")
        if limited:
            print(f"({len(limited)} posting(s) below --limit {args.limit} hidden)")
    if args.csv:
        _write_rank_csv(args.csv, ranked)
        # With --json the CSV notice used to land on stdout after the JSON
        # (issue #33), breaking parsers piping the output into jq. Status
        # chatter goes to stderr whenever stdout is machine-readable.
        print(f"Wrote ranking to {args.csv}",
              file=sys.stderr if args.json else sys.stdout)
    return 0


def _csv_cell(value):
    """A CSV cell that can't run as a spreadsheet formula.

    Company, role, notes, and posting labels are free text: a cell
    starting with =, +, -, or @ (after any leading whitespace a
    spreadsheet would skip) executes as a formula when the export is
    opened in Excel/Sheets (issue #94). Prefix those with a single
    quote, which spreadsheets read as "this is text". Numbers and
    plain text pass through untouched.
    """
    if isinstance(value, str) and value.lstrip(" \t\r\n")[:1] in (
        "=", "+", "-", "@",
    ):
        return "'" + value
    return value


def _write_rank_csv(path: str, ranked: list) -> None:
    """Write ranked posting results to a CSV file for spreadsheets.

    The text rows show the mention depth that ordered equal scores;
    the CSV used to drop it, so a spreadsheet reader could not tell
    why two postings at the same score ordered the way they did.
    """
    # Expand ~ like the posting inputs do, so `--csv ~/reports/r.csv`
    # doesn't create a literal "~" directory.
    out = Path(path).expanduser()
    # So `--csv reports/ranking.csv` works without pre-creating the folder.
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["label", "score", "matched_count", "required_count",
             "depth", "matched_skills", "missing_skills"]
        )
        for r in ranked:
            writer.writerow([
                _csv_cell(r["label"]),
                r["score"],
                len(r["matched"]),
                len(r["required"]),
                r.get("depth", ""),
                _csv_cell("; ".join(r["matched"])),
                _csv_cell("; ".join(r["missing"])),
            ])


TRACKING_PATH = (
    Path(os.environ.get("APPLYMAP_DATA_DIR", "~/.applymap")).expanduser()
    / "applications.json"
)


def _save_applications(entries: list) -> None:
    """Persist the tracked log atomically: temp file + os.replace.

    A plain write_text can leave applications.json half-written (and the
    whole log unreadable) if the process is killed mid-write. Writing to
    a temp file in the same directory first makes the swap one
    filesystem operation. A failed write removes the temp file instead
    of leaving a corrupt log behind.
    """
    TRACKING_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=TRACKING_PATH.parent, prefix=".applications-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entries, fh, indent=2)
        os.replace(tmp_name, TRACKING_PATH)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _track_date(value: str | None) -> str:
    """The date to stamp on a tracked application.

    Defaults to today; accepts an explicit YYYY-MM-DD for backfilling
    applications sent before tracking started (followup and stats date
    math depend on real dates). Malformed and future dates are rejected
    with a friendly error instead of logging nonsense.
    """
    if not value:
        return datetime.date.today().isoformat()
    try:
        parsed = datetime.date.fromisoformat(value)
    except ValueError:
        raise RuntimeError(
            f"--date {value!r} is not a valid date; use YYYY-MM-DD."
        )
    if parsed > datetime.date.today():
        raise RuntimeError(
            f"--date {value!r} is in the future; log the application on the "
            "day you actually applied."
        )
    return parsed.isoformat()


def cmd_track(args: argparse.Namespace) -> int:
    """Log an application: date, company, role, and this profile's fit score."""
    prof = profile_mod.load_profile(args.profile)
    posting = _read_posting(args.posting)
    # Store the posting as an absolute path so the record still points at
    # the right file when applymap runs from a different directory.
    posting_path = str(Path(args.posting).expanduser().resolve())
    report = matcher.match(prof["skills"], matcher.extract_required_skills(posting))
    if not report["required"]:
        # A None score from "no recognizable skills" is not a real
        # mismatch — say so instead of logging a meaningless score. The
        # record below is still saved (score null); the old wording
        # implied nothing was logged at all.
        print("(No recognizable tech skills found in the posting — "
              "no fit score was recorded, but the application is "
              "still logged.)")
    record = {
        "date": _track_date(args.date),
        # Company, role, and notes are stored stripped: "  Acme  " typed
        # on the command line used to stay padded in the log forever and
        # print as a blank-looking company in `applications`.
        "company": (args.company or "").strip(),
        "role": (args.role or "").strip(),
        "posting": posting_path,
        # Content hash of the posting text: two different postings that
        # share a filename are not the same application (issue #54), so
        # the dedup check compares content, not just the filename.
        "posting_sha256": hashlib.sha256(posting.encode("utf-8")).hexdigest(),
        "score": report["score"],
        "matched_skills": report["matched"],
        "missing_skills": report["missing"],
        # Free-text note (recruiter name, referral, deadline): shown in
        # `applications` and exported, so the context stays with the record.
        "notes": (args.notes or "").strip(),
        "status": args.status,
    }
    TRACKING_PATH.parent.mkdir(parents=True, exist_ok=True)
    entries = _load_applications()  # friendly error on corrupted log, not a traceback
    if _already_tracked(entries, posting_path, record["company"],
                        record["role"], record["posting_sha256"]):
        return 0
    entries.append(record)
    _save_applications(entries)
    score_txt = (f"{record['score']}/100"
                 if _is_numeric_score(record["score"]) else "n/a")
    print(f"Logged application ({record['date']}, score {score_txt}) "
          f"to {TRACKING_PATH}")
    return 0


def _norm_identity(value: str) -> str:
    """Normalize a company/role name for duplicate detection.

    Company names typed as "Acme", "acme", or "  Acme " are the same
    application; compare case- and whitespace-insensitively. A
    hand-edited log can hold a non-string here (a bare 123): str() it
    instead of crashing on .strip() — the record is still findable
    under its text form.
    """
    return str(value or "").strip().casefold()


def _posting_key(value: str) -> str:
    """Normalize a posting path for duplicate detection (issue #20).

    New entries store absolute paths, but entries logged before that
    change (or hand-edited logs) keep whatever string was passed —
    typically a relative "posting.txt". Resolving against the current
    directory maps both spellings to the same file so the dedup check
    still recognizes it. A non-string value (a bare number in a
    hand-edited log) resolves as its text form instead of crashing
    Path() — it simply matches nothing.
    """
    return str(Path(str(value or "")).expanduser().resolve())


def _already_tracked(entries: list, posting_path: str, company: str, role: str,
                     posting_sha256: str | None = None) -> bool:
    """True when this exact application is already logged; warns the user.

    The same file (resolved path) with the same company/role is a
    duplicate. A different file that merely shares the filename is not:
    it only counts as the same posting when the content hash matches
    too (issue #54). Records logged before hashes existed carry none,
    so a bare-name match against one keeps the old rule — there is no
    content to compare, and the file may live on another machine.
    """
    # Compare case- and whitespace-insensitively, but report the
    # company and role the way the user typed them: the normalized
    # forms used to leak into the message ("Already tracking acme
    # corp — backend dev").
    company_norm, role_norm = _norm_identity(company), _norm_identity(role)
    base = Path(posting_path).name
    for entry in entries:
        # A hand-edited log can hold a non-string posting (a bare
        # number): compare its text form instead of crashing Path()
        # below — it simply matches nothing.
        stored = str(entry.get("posting") or "")
        if _posting_key(stored) == posting_path:
            same_file = True
        elif Path(stored).name == base:
            # The bare-name fallback covers entries logged from a different
            # directory, where no absolute spelling can ever match.
            stored_sha = entry.get("posting_sha256")
            if stored_sha is None or posting_sha256 is None:
                same_file = True
            else:
                same_file = stored_sha == posting_sha256
        else:
            continue
        if not same_file:
            continue
        if (_norm_identity(entry.get("company")) == company_norm
                and _norm_identity(entry.get("role")) == role_norm):
            print(
                f"Already tracking {company or 'this posting'}"
                f"{' — ' + role if role else ''} "
                f"(logged {entry.get('date', 'on an unknown date')}). "
                "Skipping the duplicate."
            )
            return True
    return False


def _load_applications() -> list:
    """Read the tracked applications log as a list of records.

    Returns an empty list when nothing has been tracked yet. Raises a
    friendly RuntimeError (instead of a traceback) when the log exists
    but is corrupted or not shaped like a list.
    """
    if not TRACKING_PATH.exists():
        return []
    try:
        entries = json.loads(TRACKING_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise RuntimeError(
            f"Applications log at {TRACKING_PATH} is not valid JSON. "
            "Fix or remove the file, then try again."
        )
    except UnicodeDecodeError:
        # A log saved in some other encoding (latin-1 from a hand edit,
        # say) is not an OSError or a JSON error, so it used to escape
        # as a traceback. Same friendly shape as the profile loader.
        raise RuntimeError(
            f"Applications log at {TRACKING_PATH} is not valid UTF-8. "
            "Fix or remove the file, then try again."
        )
    except OSError as exc:
        # A directory (or unreadable path) at the log location used to
        # surface as a raw "[Errno 21] Is a directory" message; name the
        # file and the fix like the corrupt-JSON case above.
        raise RuntimeError(
            f"Cannot read applications log at {TRACKING_PATH}: "
            f"{exc.strerror or exc}. Fix or remove the file, then try again."
        ) from exc
    if not isinstance(entries, list):
        raise RuntimeError(
            f"Applications log at {TRACKING_PATH} should be a JSON list of "
            f"records, but contains {type(entries).__name__}."
        )
    for entry in entries:
        if not isinstance(entry, dict):
            # A stray string or number in the log used to surface later as
            # a bare AttributeError in stats, applications, export, and
            # followup (e.get(...) on a non-dict). Name the file and the
            # fix here, like the corrupt-JSON case above.
            raise RuntimeError(
                f"Applications log at {TRACKING_PATH} contains a record "
                f"that is not an object ({type(entry).__name__}). Fix or "
                "remove that record, then try again."
            )
        # A hand-edited status ("Applied", "APPLIED", " applied ") is the
        # same status: normalize it here so stats, followup, and the
        # --status filters all see it, instead of silently dropping the
        # record from the pipeline. A status that isn't text at all (a
        # list, a number) is not a status: stats used it as a dict key
        # and crashed on the unhashable type, so treat it like a
        # missing one instead.
        if isinstance(entry.get("status"), str):
            entry["status"] = entry["status"].strip().casefold()
        elif entry.get("status") is not None:
            entry["status"] = None
    return entries


def _posting_changed(entry: dict) -> bool:
    """True when the posting file on disk no longer matches the hash
    recorded at track time — the posting was edited or replaced after
    the application was logged, so the stored score may be stale.
    Records without a hash, and files that can no longer be read,
    report False: no hash means nothing to compare against, and a
    missing file is not a changed posting. A hand-edited posting path
    that isn't text (a number in the log) raises TypeError inside
    _read_posting, not one of the file errors below — treat it as
    unreadable too, instead of crashing applications --json and export.
    A non-string stored hash is the same story: nothing to compare
    against, so it reports False like a missing hash.
    """
    stored_sha = entry.get("posting_sha256")
    if not stored_sha or not isinstance(stored_sha, str):
        return False
    try:
        text = _read_posting(entry.get("posting") or "")
    except (FileNotFoundError, OSError, RuntimeError, UnicodeDecodeError, TypeError):
        return False
    return hashlib.sha256(text.encode("utf-8")).hexdigest() != stored_sha


def _sort_date(entry: dict) -> str:
    """Sort key for tracked-application dates, newest first.

    A hand-edited log can hold a non-string date (a bare 20261127):
    comparing it against real "YYYY-MM-DD" strings raises TypeError
    and crashes `applications` and `export`. Parse what is a date
    (the bare YYYYMMDD form included) and normalize it; anything
    else ("unknown", a stray word) sorts as undated — last in the
    newest-first listing, instead of ahead of every real date the
    way the raw text sorted. The record itself is untouched.
    """
    text = str(entry.get("date") or "").strip()
    try:
        return datetime.date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    try:
        return datetime.datetime.strptime(text, "%Y%m%d").date().isoformat()
    except ValueError:
        return ""


def cmd_applications(args: argparse.Namespace) -> int:
    """List tracked applications, newest first, optionally filtered by status."""
    entries = _load_applications()
    if args.status:
        entries = [e for e in entries if e.get("status") == args.status]
    # Newest first, same order as the text listing below — the JSON
    # output used to come back in raw insertion order, which disagreed
    # with what `applications` prints.
    entries = sorted(entries, key=_sort_date, reverse=True)
    if args.changed:
        # Only the ones whose posting was edited after tracking: those
        # are the records whose stored score may be stale.
        entries = [e for e in entries if _posting_changed(e)]
    if args.json:
        # Machine-readable output for scripting (e.g. piping into jq).
        # Text fields are blanked like the text listing and the CSV
        # export (see _json_entry): the raw record used to hand scripts
        # a company that was a list. A NaN score (hand-edited log —
        # json.loads accepts the literal) is not valid JSON, so it is
        # nulled like export does; otherwise the --json output itself
        # fails to parse.
        print(json.dumps([_json_entry(e) for e in entries], indent=2))
        return 0
    if not entries:
        if args.changed:
            print("No applications with a changed posting.")
        elif args.status:
            print(f"No applications with status '{args.status}' tracked yet.")
        else:
            print("No applications tracked yet. Log one with `applymap track`.")
        return 0
    for e in sorted(entries, key=_sort_date, reverse=True):
        # A list or mapping where a text field belongs (a hand-edited
        # log) used to print here as its Python repr; export already
        # blanks those cells, so the listing reads them the same way.
        company = _as_text_cell(e.get("company")) or "(unknown company)"
        role = _as_text_cell(e.get("role")) or "(unknown role)"
        # A null score means the posting had no recognizable skills when
        # it was tracked (issue #10) — "n/a", never "None/100".
        score = e.get("score")
        score_txt = f"{score}/100" if _is_numeric_score(score) else "n/a"
        date = _as_text_cell(e.get("date")) or "?"
        # A non-string status loads as None (see _load_applications)
        # and used to print here as the literal "None".
        line = (f"{date}  {score_txt}  "
                f"{company} — {role}  [{e.get('status') or '?'}]")
        notes = _as_text_cell(e.get("notes"))
        if notes:
            line += f"  — {notes}"
        if _posting_changed(e):
            line += "  (posting changed since tracked)"
        print(line)
    print(f"\n{len(entries)} application(s) tracked.")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    """Write tracked applications to a CSV or JSON file for spreadsheets/scripts."""
    entries = _load_applications()
    if args.status:
        entries = [e for e in entries if e.get("status") == args.status]
    # Newest first, same as `applications` prints and `applications --json`
    # returns: the export used to come back in raw insertion order, which
    # disagreed with both (issue #36).
    entries = sorted(entries, key=_sort_date, reverse=True)
    # Expand ~ like `rank --csv`, so `--csv ~/apps.csv` doesn't create a
    # literal "~" directory; create missing parent folders too.
    out = Path(args.csv).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.format == "json":
        # Same posting_changed flag `applications --json` adds: an export
        # that drops it hides which stored scores may be stale. Text
        # fields are blanked like the CSV branch (see _json_entry).
        out.write_text(json.dumps(
            [_json_entry(e) for e in entries], indent=2) + "\n",
            encoding="utf-8")
    else:
        with open(out, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow([
                "date", "company", "role", "status", "score",
                "matched_skills", "missing_skills", "posting", "notes",
                "posting_changed",
            ])
            for e in entries:
                writer.writerow([
                    _csv_cell(_as_text_cell(e.get("date", ""))),
                    _csv_cell(_as_text_cell(e.get("company", ""))),
                    _csv_cell(_as_text_cell(e.get("role", ""))),
                    _csv_cell(_as_text_cell(e.get("status", ""))),
                    # A bool score (hand-edited log, issue #66) is not a
                    # number: export a blank cell, not "True".
                    e.get("score") if _is_numeric_score(e.get("score")) else "",
                    # A null skill list (hand-edited log, or a record
                    # written before those fields existed) is not a
                    # missing field: .get() returns None and join()
                    # raised TypeError, killing the whole export.
                    _csv_cell("; ".join(_as_skill_list(e.get("matched_skills")))),
                    _csv_cell("; ".join(_as_skill_list(e.get("missing_skills")))),
                    _csv_cell(_as_text_cell(e.get("posting", ""))),
                    # Records tracked before --notes existed have no notes
                    # field; export an empty cell, not the literal "None".
                    _csv_cell(_as_text_cell(e.get("notes", ""))),
                    # "true"/"false" to match the JSON boolean below.
                    str(_posting_changed(e)).lower(),
                ])
    print(f"Wrote {len(entries)} application(s) to {args.csv} ({args.format})")
    return 0


def _is_numeric_score(value) -> bool:
    """True for a real fit score; a bool is not a score.

    JSON has no separate boolean/int distinction in isinstance() —
    True is an int — so a hand-edited `"score": true` used to count as
    1 in stats and print as "True/100" (issue #66). A bool in that
    field is a hand-edit mistake, not a score: treat it like no score.

    NaN and Infinity parse from a hand-edited log too (json.loads
    accepts both literals), but they are not scores either: round(nan)
    raises ValueError and round(inf) OverflowError, so one bad row used
    to crash `applymap stats`. Only a finite number counts as a score.

    A finite number outside 0-100 is not a score either: the matcher
    only ever produces 0-100, so a hand-edited 250 or -5 is the same
    kind of corruption, and it used to print as "250/100" and drag the
    stats average past 100.
    """
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and 0 <= value <= 100)


def _as_skill_list(value) -> list:
    """A skill list from a hand-edited log, tolerating a bare string.

    A bare "python" where a list belongs used to iterate character by
    character in stats and export ("p", "y", ... as skills, "p; y; t; ..."
    in the CSV). Treat it as one skill; anything else that isn't a list
    counts as no skills, like a null. A non-string entry inside the list
    (a hand-edited 5 or true) is dropped the same way: it used to reach
    stats, where the tie-break sort compared it against real skill names
    and raised TypeError, and export, where join() raised the same way.
    Only real text is a skill. A bare "" is no skills, not one skill
    named "": it used to count as a missing skill in stats' most-missing
    list. Blank entries inside the list are the same non-skill (they
    counted as "" / "  " there and joined as stray separators in the
    export), and surrounding whitespace is trimmed so " python " is
    the skill it names.
    """
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [item.strip() for item in value
                if isinstance(item, str) and item.strip()]
    return []


def _as_text_cell(value) -> str:
    """A CSV cell from a hand-edited log: plain text, never a repr.

    A list or mapping where a text field belongs (a `company: [Acme]`
    line in hand-edited JSON) used to land in the spreadsheet as the
    literal "['Acme']". Only plain text is a cell; anything else is
    blank, like a missing field. A finite number keeps its text form
    (an int date still exports as 20261127); a bool or a non-finite
    float is not text.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, float) and not math.isfinite(value):
        return ""
    if isinstance(value, (str, int, float)):
        return str(value)
    return ""


def _json_entry(entry: dict) -> dict:
    """A tracked application safe for --json output.

    The text listings already blank a list or mapping where a text
    field belongs (via _as_text_cell) and the CSV export does the same,
    but the --json outputs spread the raw record, so a hand-edited log
    handed scripts a company that was a list and a role that was a
    dict. Text fields are blanked the same way here, skill lists are
    coerced the way export does, and a bool score is nulled, not true
    (issue #66). A missing key stays missing and a null stays null;
    only a present non-text value is blanked.
    """
    out = {**entry,
           "score": entry.get("score")
           if _is_numeric_score(entry.get("score")) else None,
           "posting_changed": _posting_changed(entry)}
    for field in ("date", "company", "role", "status", "posting", "notes"):
        if field in out and out[field] is not None:
            out[field] = _as_text_cell(out[field])
    for field in ("matched_skills", "missing_skills"):
        if field in out:
            out[field] = _as_skill_list(out[field])
    return out


def _most_missing_skills(entries: list, limit: int = 5) -> list:
    """Most often missing skills across tracked applications.

    Each skill counts once per application, so a skill missing from
    three postings outranks one missing from a single posting. Ties
    break alphabetically so the order is stable run to run. Records
    written before missing_skills existed carry none and are skipped.
    Case doesn't split a skill: a hand-edited "Python" and the matcher's
    "python" are one missing skill, not two entries with half the count.
    Aliases and versions don't split one either: "k8s" in one record
    and "kubernetes" in another (or "python3" next to "python") are
    the same missing skill, so they count under the matcher's
    canonical name — match_key, the same folding check-profile uses
    for duplicate skills. A skill outside the vocabulary keeps its
    folded spelling.
    """
    counts: dict = {}
    for e in entries:
        for skill in {matcher.match_key(s)
                      for s in _as_skill_list(e.get("missing_skills"))}:
            counts[skill] = counts.get(skill, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    return [{"skill": skill, "count": count}
            for skill, count in ranked[:limit]]


def cmd_stats(args: argparse.Namespace) -> int:
    """Print a summary of tracked applications: totals, status counts, best fit."""
    entries = _load_applications()
    counts: dict = {}
    for e in entries:
        status = e.get("status") or "(unknown)"
        counts[status] = counts.get(status, 0) + 1
    scores = [
        e["score"] for e in entries
        if _is_numeric_score(e.get("score"))
    ]
    most_missing = _most_missing_skills(entries)
    if getattr(args, "json", False):
        # Machine-readable form of the same summary, for scripts: the
        # other report commands (analyze, rank, applications, export)
        # already offer one, stats was the odd one out.
        best = None
        if scores:
            top = max(
                entries,
                key=lambda e: e.get("score")
                if _is_numeric_score(e.get("score")) else -1,
            )
            # Same non-string rule as the text line below: a list or
            # mapping where company/role belongs is not a name a JSON
            # consumer can use, so it reads as null instead.
            best = {"company": _as_text_cell(top.get("company")) or None,
                    "role": _as_text_cell(top.get("role")) or None,
                    "score": top.get("score")}
        print(json.dumps({
            "total": len(entries),
            "by_status": counts,
            "average_score": round(sum(scores) / len(scores)) if scores else None,
            "best_fit": best,
            "most_missing_skills": most_missing,
        }, indent=2))
        return 0
    if not entries:
        print("No applications tracked yet. Log one with `applymap track`.")
        return 0
    print(f"{len(entries)} application(s) tracked.\n")
    print("By status:")
    for status in sorted(counts):
        print(f"  {status}: {counts[status]}")
    if scores:
        avg = round(sum(scores) / len(scores))
        best = max(
            entries,
            key=lambda e: e.get("score")
            if _is_numeric_score(e.get("score")) else -1,
        )
        # A list or mapping where a text field belongs (a hand-edited
        # log) used to print here as its Python repr; the applications
        # and followup listings already blank those cells, so stats
        # reads them the same way (issue #82).
        company = _as_text_cell(best.get("company")) or "(unknown company)"
        role = _as_text_cell(best.get("role")) or "(unknown role)"
        print(f"\nAverage fit score: {avg}/100")
        print(f"Best fit: {company} — {role} ({best.get('score')}/100)")
    if most_missing:
        # What to study next: the skills the tracked postings keep asking
        # for that the profile doesn't have yet.
        print("\nMost often missing:")
        for item in most_missing:
            print(f"  {item['skill']}: missing from {item['count']} application(s)")
    _print_funnel(counts)
    return 0


def _print_funnel(counts: dict) -> None:
    """Print applied -> interview -> offer conversion rates.

    An offer implies an interview, so interviews include offers. Only
    counts statuses that represent real pipeline movement; "interested"
    entries are wishlists, not applications, and are excluded.
    """
    applied = counts.get("applied", 0)
    interviews = counts.get("interview", 0) + counts.get("offer", 0)
    offers = counts.get("offer", 0)
    pipeline = applied + counts.get("interview", 0) + offers + counts.get("rejected", 0)
    if not pipeline:
        return
    print("\nConversion funnel (applied -> interview -> offer):")
    print(f"  {applied} applied, {interviews} reached interview, {offers} offers")
    print(f"  interview rate: {round(100 * interviews / pipeline)}% of {pipeline}")
    if interviews:
        print(f"  offer rate: {round(100 * offers / interviews)}% of interviews")


def _resolve_posting_selector(value: str) -> str:
    """Resolve an --posting selector to something comparable against records.

    A path to an existing file becomes its absolute path (matching what
    `track` stores); anything else becomes a bare filename, so the user
    can type just ``posting-b.txt``.
    """
    resolved = Path(value).expanduser()
    if resolved.exists():
        return str(resolved.resolve())
    return Path(value).name


def _find_application_indexes(
    entries: list, company: str, role: str, posting: str | None = None
) -> list:
    """Indexes of entries matching the company/role, normalized like _already_tracked.

    When ``posting`` is given, only entries tracked from that posting file
    count — the escape hatch when company+role alone matches several
    applications (re-applied under a new requisition, see issue #18).
    """
    company, role = _norm_identity(company), _norm_identity(role)
    selector = _resolve_posting_selector(posting) if posting else None
    matched = []
    for i, entry in enumerate(entries):
        if (_norm_identity(entry.get("company")) != company
                or _norm_identity(entry.get("role")) != role):
            continue
        if selector is not None:
            # A hand-edited log can hold a non-string posting (a bare
            # number): compare its text form instead of crashing
            # Path() — it simply matches nothing.
            stored = str(entry.get("posting") or "")
            # _posting_key resolves a stored relative path the way
            # _already_tracked does: entries logged before absolute-path
            # storage keep "posting.txt", which only matches once both
            # spellings are resolved against the current directory.
            if not (stored == selector or Path(stored).name == selector
                    or _posting_key(stored) == selector):
                continue
        matched.append(i)
    return matched


def cmd_update_status(args: argparse.Namespace) -> int:
    """Change the status of a tracked application, e.g. applied -> interview."""
    entries = _load_applications()
    matches = _find_application_indexes(
        entries, args.company, args.role, args.posting
    )
    if not matches:
        hint = (
            f" from '{args.posting}'" if args.posting else ""
        )
        print(f"No tracked application for '{args.company}' — '{args.role}'"
              f"{hint}. Log it first with `applymap track`.")
        return 1
    if len(matches) > 1:
        print(f"Multiple applications match '{args.company}' — '{args.role}':")
        for i in matches:
            e = entries[i]
            score = e.get("score")
            score_txt = (f"{score}/100"
                         if _is_numeric_score(score) else "n/a")
            # A list or mapping where a text field belongs (a
            # hand-edited log) used to print here as its Python repr;
            # a non-string status is normalized to None on load, which
            # printed as the literal "None". Blank them the way the
            # applications listing does.
            print(f"  {_as_text_cell(e.get('date')) or '?'}  {score_txt}  "
                  f"[{_as_text_cell(e.get('status')) or '?'}]  "
                  f"{_as_text_cell(e.get('posting')) or '?'}")
        print("Re-run with --posting <posting file> to pick one.")
        return 1
    entries[matches[0]]["status"] = args.status
    # Stamp the change so followup measures the wait from here, not
    # from the day the application was first logged.
    entries[matches[0]]["updated"] = datetime.date.today().isoformat()
    _save_applications(entries)
    print(f"Updated {args.company} — {args.role} to status '{args.status}'.")
    return 0


def cmd_untrack(args: argparse.Namespace) -> int:
    """Remove a tracked application from the log.

    Matches entries exactly like update-status (see
    _find_application_indexes), including the --posting escape hatch for
    company+role duplicates. The log is rewritten atomically, like every
    other write.
    """
    entries = _load_applications()
    matches = _find_application_indexes(
        entries, args.company, args.role, args.posting
    )
    if not matches:
        hint = (
            f" from '{args.posting}'" if args.posting else ""
        )
        print(f"No tracked application for '{args.company}' — '{args.role}'"
              f"{hint}. Nothing to remove.")
        return 1
    if len(matches) > 1:
        print(f"Multiple applications match '{args.company}' — '{args.role}':")
        for i in matches:
            e = entries[i]
            # Same non-string rule as the update-status listing above:
            # a list or mapping prints as its Python repr, and a
            # non-string status loads as None and prints literally.
            print(f"  {_as_text_cell(e.get('date')) or '?'}  "
                  f"[{_as_text_cell(e.get('status')) or '?'}]  "
                  f"{_as_text_cell(e.get('posting')) or '?'}")
        print("Re-run with --posting <posting file> to pick one.")
        return 1
    removed = entries.pop(matches[0])
    _save_applications(entries)
    # A list or mapping where a text field belongs (a hand-edited log)
    # used to print here as its Python repr; the applications and
    # followup listings already blank those cells, so the removal
    # message reads them the same way.
    company = _as_text_cell(removed.get("company")) or "(unknown company)"
    role = _as_text_cell(removed.get("role")) or "(unknown role)"
    print(f"Removed {company} — {role} "
          f"(logged {removed.get('date', 'on an unknown date')}).")
    return 0


def _last_activity_date(entry: dict) -> datetime.date | None:
    """Latest of the track date and the last status-change date.

    Records written before update-status started stamping `updated`
    carry no such field, so they fall back to the track date. A
    hand-edited record with no usable date returns None and the caller
    skips it, the way followup already skipped bad track dates.
    """
    dates = []
    for key in ("date", "updated"):
        try:
            dates.append(datetime.date.fromisoformat(entry.get(key) or ""))
        except (ValueError, TypeError):
            continue
    return max(dates) if dates else None


def cmd_followup(args: argparse.Namespace) -> int:
    """List applications still waiting for a response after --days days.

    Both "applied" and "interview" applications count: an interview
    that has gone quiet for weeks still needs a nudge (issue #24).
    Offers, rejections, and wishlist ("interested") entries don't.
    """
    entries = _load_applications()
    today = datetime.date.today()
    stale = []
    for e in entries:
        if e.get("status") not in ("applied", "interview"):
            continue
        # Waiting time runs from the last status change, not the day the
        # application was first logged: an interview booked yesterday is
        # not a 40-day silence just because the application is old.
        logged = _last_activity_date(e)
        if logged is None:
            continue
        waiting = (today - logged).days
        if waiting >= args.days:
            stale.append((waiting, e))
    stale.sort(key=lambda pair: pair[0], reverse=True)  # longest waiting first
    if getattr(args, "json", False):
        # Machine-readable form of the same list, for scripts: the other
        # report commands (analyze, rank, applications, stats) already
        # offer one, followup was the odd one out. Text fields are
        # blanked like the text listing below (see _json_entry).
        rows = []
        for waiting, e in stale:
            sanitized = _json_entry(e)
            rows.append({"days_waiting": waiting,
                         "date": sanitized.get("date"),
                         "company": sanitized.get("company"),
                         "role": sanitized.get("role"),
                         "status": sanitized.get("status"),
                         "notes": sanitized.get("notes"),
                         "posting": sanitized.get("posting"),
                         "posting_changed": sanitized["posting_changed"]})
        print(json.dumps(rows, indent=2))
        return 0
    if not stale:
        print(f"No applications waiting {args.days}+ days. All caught up.")
        return 0
    print(f"{len(stale)} application(s) waiting {args.days}+ days — "
          f"time to follow up:\n")
    for waiting, e in stale:
        # A list or mapping where a text field belongs (a hand-edited
        # log) used to print here as its Python repr; the applications
        # listing already blanks those cells, so followup reads them
        # the same way.
        company = _as_text_cell(e.get("company")) or "(unknown company)"
        role = _as_text_cell(e.get("role")) or "(unknown role)"
        line = (f"  {waiting}d  [{e.get('status')}]  {company} — {role} "
                f"(logged {_as_text_cell(e.get('date')) or '?'})")
        if _posting_changed(e):
            # The posting was edited after tracking, so the score this
            # nudge is based on may be stale — say so, like `applications`.
            line += "  (posting changed since tracked)"
        print(line)
    return 0


def cmd_cover_letter(args: argparse.Namespace) -> int:
    if not is_configured():
        print("Cover letters need APPLYMAP_API_KEY set to an OpenAI-compatible key.")
        return 1
    prof = profile_mod.load_profile(args.profile)
    posting = _read_posting(args.posting)
    letter = draft_cover_letter(prof, posting, args.company, args.role)
    if args.output:
        # Expand ~ like the posting inputs do (see _read_posting), so
        # `--output ~/letters/acme.md` doesn't create a literal "~" dir.
        out = Path(args.output).expanduser()
        # Like `rank --csv`: don't fail when the target folder doesn't exist yet.
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(letter + "\n", encoding="utf-8")
        print(f"Wrote cover letter to {args.output}")
    else:
        print(letter)
    return 0


def _parse_int(value: str) -> int:
    """int() for command-line values, minus Python's literal syntax.

    int("1_0") is 10 and int() also accepts non-ASCII digits, so
    --min-score 1_0 used to parse as 10 instead of reading as the
    typo it almost certainly is. Only an optional sign and plain
    ASCII digits count here.
    """
    text = value.strip()
    digits = text[1:] if text[:1] in ("+", "-") else text
    if not digits or not digits.isascii() or not digits.isdigit():
        raise argparse.ArgumentTypeError(f"{value!r} is not an integer")
    return int(text)


def _score_type(value: str) -> int:
    """argparse type for 0-100 score thresholds like --min-score."""
    score = _parse_int(value)
    if not 0 <= score <= 100:
        raise argparse.ArgumentTypeError(f"{value!r} is not between 0 and 100")
    return score


def _limit_type(value: str) -> int:
    """argparse type for --limit: a positive integer."""
    limit = _parse_int(value)
    if limit < 1:
        raise argparse.ArgumentTypeError(
            f"{value!r} is not positive; --limit needs 1 or more"
        )
    return limit


def _days_type(value: str) -> int:
    """argparse type for --days: a non-negative integer.

    A negative threshold would flag every tracked application, so it is
    rejected up front with a friendly error instead of silently
    matching everything.
    """
    days = _parse_int(value)
    if days < 0:
        raise argparse.ArgumentTypeError(
            f"{value!r} is negative; --days needs 0 or more"
        )
    return days


def cmd_check_profile(args: argparse.Namespace) -> int:
    """Validate the profile and report gaps the matcher and AI need filled.

    Exits 1 when anything is missing so it can gate scripts; exits 0
    with "Profile looks good." when the profile is complete.
    """
    # One read, normalized from it: the profile used to be loaded twice
    # (load_profile, then load_raw_profile for the typo check), so a
    # file that changed between the reads could warn about fields the
    # scored profile never had.
    raw = profile_mod.load_raw_profile(args.profile)
    prof = profile_mod.normalize(raw)
    warnings = []
    # A typo'd top-level key (skils, targt_roles) used to load fine and
    # only surface as a vague "no skills listed" warning; point at it
    # directly, with the likely intended spelling when one is obvious.
    for key in profile_mod.unknown_fields(raw):
        close = difflib.get_close_matches(
            key, sorted(profile_mod.KNOWN_FIELDS), n=1, cutoff=0.6
        )
        warnings.append(
            f"unrecognized profile field '{key}'"
            + (f" (did you mean '{close[0]}'?)" if close else "")
            + " — it is ignored."
        )
    if not prof.get("name"):
        warnings.append(
            "name is empty — set it so cover letters address you correctly."
        )
    if not prof.get("headline"):
        warnings.append(
            "headline is empty — one line about who you are sharpens AI prompts."
        )
    skills = prof.get("skills", [])
    if not skills:
        warnings.append(
            "no skills listed — analyze has no fit score to report and "
            "track records n/a."
        )
    else:
        unknown = [
            s for s in skills
            if matcher.match_key(s) not in matcher.SKILL_TOKENS
        ]
        if unknown:
            # Point at the likely intended spelling when one is obvious —
            # "typscript" is almost certainly a typo for "typescript".
            hints = []
            for skill in unknown:
                close = difflib.get_close_matches(
                    skill, matcher.SKILL_TOKENS, n=1, cutoff=0.75
                )
                hints.append(
                    skill + (f" (did you mean '{close[0]}'?)" if close else "")
                )
            warnings.append(
                "these skills aren't in the matcher's vocabulary and will "
                f"never match a posting: {', '.join(hints)}"
            )
    if skills:
        # Two spellings of one skill ("k8s" and "kubernetes", or
        # "python3" and "python") both match as the same skill, so one
        # of them is dead weight in the profile.
        by_skill: dict = {}
        for s in skills:
            by_skill.setdefault(matcher.match_key(s), []).append(s)
        dupes = {c: names for c, names in by_skill.items()
                 if len(names) > 1}
        if dupes:
            details = "; ".join(
                f"{', '.join(names)} all match as '{canon}'"
                for canon, names in sorted(dupes.items())
            )
            warnings.append(
                "these skills are the same skill under different names "
                f"and only one counts: {details} — drop the extras."
            )
    if not prof.get("target_roles"):
        warnings.append("no target_roles listed — add the roles you're aiming for.")
    if not prof.get("experience"):
        warnings.append(
            "no experience entries — cover letters are built from these facts."
        )
    if warnings:
        print("Profile issues found:")
        for w in warnings:
            print(f"  - {w}")
        return 1
    print("Profile looks good.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="applymap",
        description="Score job postings against your profile; draft honest cover letters.",
    )
    p.add_argument("--version", action="version", version=f"applymap {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    pi = sub.add_parser("init-profile", help="Create a profile template.")
    pi.add_argument("--path", default=None)
    pi.add_argument("--force", action="store_true")
    pi.set_defaults(func=cmd_init_profile)

    pk = sub.add_parser("check-profile", help="Validate your profile for gaps.")
    pk.add_argument("--profile", default=None)
    pk.set_defaults(func=cmd_check_profile)

    pa = sub.add_parser("analyze", help="Score one posting against your profile.")
    pa.add_argument("posting", help="Path to the job posting text file.")
    pa.add_argument("--profile", default=None)
    pa.add_argument("--ai", action="store_true", help="Add AI gap analysis (needs API key).")
    pa.add_argument("--json", action="store_true",
                    help="Print the fit report as JSON instead of text.")
    pa.set_defaults(func=cmd_analyze)

    pr = sub.add_parser("rank", help="Rank several postings by fit score.")
    pr.add_argument("postings", nargs="+", help="Paths to posting text files.")
    pr.add_argument("--profile", default=None)
    pr.add_argument("--csv", default=None, metavar="PATH",
                    help="Also write the ranking to a CSV file.")
    pr.add_argument("--min-score", default=0, type=_score_type, metavar="0-100",
                    help="Hide postings scoring below this fit score.")
    pr.add_argument("--limit", default=None, type=_limit_type, metavar="N",
                    help="Show only the top N postings after ranking.")
    pr.add_argument("--json", action="store_true",
                    help="Print the ranking as JSON instead of text.")
    pr.set_defaults(func=cmd_rank)

    pc = sub.add_parser("cover-letter", help="Draft a tailored cover letter (needs API key).")
    pc.add_argument("posting", help="Path to the job posting text file.")
    pc.add_argument("--company", required=True)
    pc.add_argument("--role", required=True)
    pc.add_argument("--profile", default=None)
    pc.add_argument("--output", "-o", default=None)
    pc.set_defaults(func=cmd_cover_letter)

    pt = sub.add_parser("track", help="Log an application with its fit score.")
    pt.add_argument("posting", help="Path to the job posting text file.")
    pt.add_argument("--profile", default=None)
    pt.add_argument("--company", default="", help="Company name.")
    pt.add_argument("--role", default="", help="Role title.")
    pt.add_argument("--status", default="applied",
                    choices=["interested", "applied", "interview", "offer", "rejected"],
                    help="Application status.")
    pt.add_argument("--date", default=None, metavar="YYYY-MM-DD",
                    help="Log the application under this date (default: today); "
                         "use when backfilling applications you sent earlier.")
    pt.add_argument("--notes", default="", metavar="TEXT",
                    help="Free-text note stored with the record (recruiter name, "
                         "referral, deadline); shown by `applications` and exported.")
    pt.set_defaults(func=cmd_track)

    pu = sub.add_parser("update-status", help="Change a tracked application's status.")
    pu.add_argument("--company", required=True, help="Company name (matches track --company).")
    pu.add_argument("--role", required=True, help="Role title (matches track --role).")
    pu.add_argument("--status", required=True,
                    choices=["interested", "applied", "interview", "offer", "rejected"],
                    help="New status.")
    pu.add_argument("--posting", default=None, metavar="FILE",
                    help="Only match the application tracked from this posting file; "
                         "use when company+role alone matches more than one.")
    pu.set_defaults(func=cmd_update_status)

    prm = sub.add_parser("untrack", help="Remove a tracked application.")
    prm.add_argument("--company", required=True, help="Company name (matches track --company).")
    prm.add_argument("--role", required=True, help="Role title (matches track --role).")
    prm.add_argument("--posting", default=None, metavar="FILE",
                    help="Only remove the application tracked from this posting file; "
                         "use when company+role alone matches more than one.")
    prm.set_defaults(func=cmd_untrack)

    ps = sub.add_parser("applications", help="List tracked applications.")
    ps.add_argument("--status", default=None,
                    choices=["interested", "applied", "interview", "offer", "rejected"],
                    help="Only show applications with this status.")
    ps.add_argument("--changed", action="store_true",
                    help="Only show applications whose posting changed since tracked.")
    ps.add_argument("--json", action="store_true",
                    help="Print the tracked records as JSON instead of text.")
    ps.set_defaults(func=cmd_applications)

    pst = sub.add_parser("stats", help="Summarize tracked applications.")
    pst.add_argument("--json", action="store_true",
                     help="Print the summary as JSON.")
    pst.set_defaults(func=cmd_stats)

    pe = sub.add_parser("export", help="Export tracked applications to CSV or JSON.")
    # --output is the honest name for this flag: the file's content is
    # set by --format, so a JSON export written via --csv was confusing
    # (issue #38). --csv stays as an alias so existing scripts keep working.
    pe.add_argument("--csv", "--output", required=True, metavar="PATH",
                    help="File to write (creates parent folders).")
    pe.add_argument("--status", default=None,
                    choices=["interested", "applied", "interview", "offer", "rejected"],
                    help="Only export applications with this status.")
    pe.add_argument("--format", default="csv", choices=["csv", "json"],
                    help="Export format (default: csv).")
    pe.set_defaults(func=cmd_export)

    pf = sub.add_parser("followup", help="Find applications waiting too long for a response.")
    pf.add_argument("--days", type=_days_type, default=30, metavar="N",
                    help="Flag applications in 'applied' or 'interview' status for at least N days (default: 30).")
    pf.add_argument("--json", action="store_true",
                    help="Print the stale applications as JSON instead of text.")
    pf.set_defaults(func=cmd_followup)

    return p


def main(argv: list | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        # A directory (or unwritable path) passed to init-profile or a
        # cover-letter --output used to dump a raw traceback: IsADirectoryError
        # and PermissionError are OSErrors but not FileNotFoundErrors.
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # Ctrl+C during a long AI call should exit quietly, not dump a traceback.
        print(file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
