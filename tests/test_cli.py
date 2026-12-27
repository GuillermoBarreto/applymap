import yaml

from applymap.cli import build_parser, main


def _write_profile_and_posting(tmp_path):
    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        yaml.safe_dump(
            {
                "name": "Test Dev",
                "headline": "Software engineering student",
                "skills": ["python", "sql", "docker"],
                "experience": ["automated deployments"],
            }
        ),
        encoding="utf-8",
    )
    posting_path = tmp_path / "posting.txt"
    posting_path.write_text(
        "Backend developer: Python, SQL, and Kubernetes experience required.",
        encoding="utf-8",
    )
    return profile_path, posting_path


def test_analyze_reports_score(tmp_path, capsys):
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Fit score:" in out
    assert "python" in out
    assert "kubernetes" in out


def test_analyze_without_ai_key_skips_ai(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("APPLYMAP_API_KEY", raising=False)
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path), "--ai"])
    assert rc == 0
    assert "APPLYMAP_API_KEY" in capsys.readouterr().out


def test_cover_letter_requires_key(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("APPLYMAP_API_KEY", raising=False)
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(
        [
            "cover-letter",
            str(posting_path),
            "--company",
            "Acme",
            "--role",
            "Backend Dev",
            "--profile",
            str(profile_path),
        ]
    )
    assert rc == 1
    assert "APPLYMAP_API_KEY" in capsys.readouterr().out


def test_rank_text_rows_show_mention_depth(tmp_path, capsys):
    # Two postings tied at 100: the text rows must show the depth that
    # ordered them, or the order looks arbitrary.
    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        yaml.safe_dump({"name": "Test", "skills": ["python"]}),
        encoding="utf-8",
    )
    shallow = tmp_path / "shallow.txt"
    shallow.write_text("We need python.", encoding="utf-8")
    deep = tmp_path / "deep.txt"
    deep.write_text("Python python python! Python everywhere.",
                    encoding="utf-8")
    rc = main(["rank", str(shallow), str(deep),
               "--profile", str(profile_path)])
    assert rc == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert "deep" in lines[0] and "depth 4" in lines[0]
    assert "shallow" in lines[1] and "depth 1" in lines[1]


def test_rank_orders_postings(tmp_path, capsys):
    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    rc = main(["rank", str(good), str(bad), "--profile", str(profile_path)])
    assert rc == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert "good" in lines[0]
    assert "bad" in lines[1]


def test_main_handles_keyboard_interrupt(monkeypatch):
    import argparse

    from applymap import cli as cli_mod

    def raiser(args):
        raise KeyboardInterrupt()

    parser = argparse.ArgumentParser()
    parser.set_defaults(func=raiser)
    monkeypatch.setattr(cli_mod, "build_parser", lambda: parser)
    assert main([]) == 130


def test_parser_has_subcommands():
    parser = build_parser()
    subparsers = parser._subparsers._group_actions[0]
    for cmd in ("init-profile", "analyze", "rank", "cover-letter"):
        assert cmd in subparsers.choices
        assert callable(subparsers.choices[cmd].get_default("func"))


def test_rank_csv_export(tmp_path):
    import csv

    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    csv_path = tmp_path / "rank.csv"
    rc = main(
        [
            "rank",
            str(good),
            str(bad),
            "--profile",
            str(profile_path),
            "--csv",
            str(csv_path),
        ]
    )
    assert rc == 0
    with open(csv_path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert rows[0]["label"] == "good"
    assert int(rows[0]["score"]) >= int(rows[1]["score"])
    assert "python" in rows[0]["matched_skills"]
    assert "kubernetes" in rows[1]["missing_skills"]


def test_rank_csv_includes_mention_depth(tmp_path):
    # The text rows show the depth that ordered equal scores; the CSV
    # used to drop it, so a spreadsheet reader could not tell why two
    # postings at the same score ordered the way they did.
    import csv

    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        yaml.safe_dump({"name": "Test", "skills": ["python"]}),
        encoding="utf-8",
    )
    shallow = tmp_path / "shallow.txt"
    shallow.write_text("We need python.", encoding="utf-8")
    deep = tmp_path / "deep.txt"
    deep.write_text("Python python python! Python everywhere.",
                    encoding="utf-8")
    csv_path = tmp_path / "rank.csv"
    rc = main(["rank", str(shallow), str(deep), "--profile",
               str(profile_path), "--csv", str(csv_path)])
    assert rc == 0
    with open(csv_path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["label"] for r in rows] == ["deep", "shallow"]
    assert rows[0]["depth"] == "4"
    assert rows[1]["depth"] == "1"


def test_rank_csv_creates_parent_dirs(tmp_path):
    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    csv_path = tmp_path / "reports" / "rank.csv"
    rc = main(
        ["rank", str(good), "--profile", str(profile_path),
         "--csv", str(csv_path)]
    )
    assert rc == 0
    assert csv_path.exists()


def test_track_logs_application(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(
        [
            "track",
            str(posting_path),
            "--profile",
            str(profile_path),
            "--company",
            "Acme",
            "--role",
            "Backend Dev",
        ]
    )
    assert rc == 0
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1
    record = entries[0]
    assert record["company"] == "Acme"
    assert record["role"] == "Backend Dev"
    assert record["status"] == "applied"
    assert record["score"] == 67  # python + sql of python/sql/kubernetes
    assert "kubernetes" in record["missing_skills"]
    assert "Logged application" in capsys.readouterr().out


def test_track_logs_application_with_no_recognizable_skills(tmp_path, monkeypatch, capsys):
    # A posting with no recognizable skills still gets logged (score
    # null) — the warning must say so instead of implying nothing was
    # recorded.
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, _ = _write_profile_and_posting(tmp_path)
    posting_path = tmp_path / "posting.txt"
    posting_path.write_text(
        "We need a friendly person with great communication skills.",
        encoding="utf-8",
    )
    rc = main(["track", str(posting_path), "--profile", str(profile_path),
               "--company", "Acme", "--role", "Greeter"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "still logged" in out
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1
    assert entries[0]["score"] is None


def test_track_appends_to_existing_log(tmp_path, monkeypatch):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(json.dumps([{"date": "2026-01-01"}]), encoding="utf-8")
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["track", str(posting_path), "--profile", str(profile_path)])
    assert rc == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert len(entries) == 2


def test_track_stores_notes_and_applications_shows_them(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(
        [
            "track",
            str(posting_path),
            "--profile",
            str(profile_path),
            "--company",
            "Acme",
            "--role",
            "Backend Dev",
            "--notes",
            "referred by Dana",
        ]
    )
    assert rc == 0
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert entries[0]["notes"] == "referred by Dana"
    rc = main(["applications"])
    assert rc == 0
    assert "referred by Dana" in capsys.readouterr().out


def test_parser_has_track_subcommand():
    from applymap.cli import build_parser

    parser = build_parser()
    subparsers = parser._subparsers._group_actions[0]
    assert "track" in subparsers.choices
    assert callable(subparsers.choices["track"].get_default("func"))


def _seed_applications_log(tmp_path, monkeypatch):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
                 "score": 67, "status": "applied"},
                {"date": "2026-10-12", "company": "Globex", "role": "SDE",
                 "score": 82, "status": "interview"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    return log


def test_applications_lists_newest_first(tmp_path, monkeypatch, capsys):
    _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["applications"])
    assert rc == 0
    lines = [l for l in capsys.readouterr().out.splitlines() if "/100" in l]
    assert len(lines) == 2
    assert "Globex" in lines[0]  # newest first
    assert "Acme" in lines[1]


def test_applications_filters_by_status(tmp_path, monkeypatch, capsys):
    _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["applications", "--status", "interview"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Globex" in out
    assert "Acme" not in out
    assert "1 application(s) tracked." in out


def test_applications_empty_log_message(tmp_path, monkeypatch, capsys):
    _seed_applications_log(tmp_path, monkeypatch).unlink()
    rc = main(["applications"])
    assert rc == 0
    assert "No applications tracked yet" in capsys.readouterr().out


def test_applications_corrupted_log_is_friendly_error(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["applications"])
    assert rc == 1
    assert "not valid JSON" in capsys.readouterr().err


def test_applications_non_utf8_log_is_friendly_error(tmp_path, monkeypatch, capsys):
    # A log saved in latin-1 (hand-edited on Windows, say) used to escape
    # as a raw UnicodeDecodeError traceback; the corrupt-JSON and profile
    # paths already turn that into a friendly message.
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_bytes(b'[{"company": "caf\xe9", "role": "Backend Dev"}]')
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["applications"])
    assert rc == 1
    assert "not valid UTF-8" in capsys.readouterr().err


def test_applications_non_list_log_is_friendly_error(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text('{"oops": "not a list"}', encoding="utf-8")
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["applications"])
    assert rc == 1
    assert "should be a JSON list" in capsys.readouterr().err


def test_applications_non_object_record_is_friendly_error(tmp_path, monkeypatch, capsys):
    # A stray string in the log used to surface later as a bare
    # AttributeError in stats/applications/export/followup (e.get(...) on
    # a non-dict). It now fails at load with the file and the fix named,
    # like the corrupt-JSON case.
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text('["not a record"]', encoding="utf-8")
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["applications"])
    assert rc == 1
    assert "is not an object (str)" in capsys.readouterr().err


def test_applications_tolerates_non_string_date(tmp_path, monkeypatch, capsys):
    # A hand-edited log with a bare numeric date used to crash the
    # newest-first sort with TypeError (int vs str comparison) in both
    # `applications` and `export`. Both list the record instead.
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": 20261127, "company": "Acme", "role": "Backend Dev",
                 "score": 67, "status": "applied"},
                {"date": "2026-10-12", "company": "Globex", "role": "SDE",
                 "score": 82, "status": "interview"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["applications"]) == 0
    out = capsys.readouterr().out
    assert "Acme" in out and "Globex" in out
    out_csv = tmp_path / "out.csv"
    assert main(["export", "--csv", str(out_csv)]) == 0
    assert "Acme" in out_csv.read_text(encoding="utf-8")


def test_applications_shows_unknown_status_for_non_string_status(tmp_path, monkeypatch, capsys):
    # A hand-edited status that isn't text loads as None (see
    # _load_applications), and the listing printed it as the literal
    # "[None]". It reads as unknown now, like a missing status.
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme",
                 "role": "Backend Dev", "score": 67,
                 "status": ["applied"]},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["applications"]) == 0
    out = capsys.readouterr().out
    assert "[None]" not in out
    assert "Acme — Backend Dev  [?]" in out


def test_track_corrupted_log_is_friendly_error(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text("{corrupted", encoding="utf-8")
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["track", str(posting_path), "--profile", str(profile_path)])
    assert rc == 1
    assert "not valid JSON" in capsys.readouterr().err


def test_analyze_missing_posting_is_friendly_error(tmp_path, capsys):
    profile_path, _ = _write_profile_and_posting(tmp_path)
    rc = main(
        ["analyze", str(tmp_path / "missing.txt"),
         "--profile", str(profile_path)]
    )
    assert rc == 1
    assert "Posting file not found" in capsys.readouterr().err


def test_track_stores_absolute_posting_path(tmp_path, monkeypatch):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    assert main(["track", str(posting_path), "--profile", str(profile_path)]) == 0
    record = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))[0]
    assert record["posting"] == str(posting_path.resolve())


def test_track_duplicate_is_skipped(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    argv = ["track", str(posting_path), "--profile", str(profile_path),
            "--company", "Acme", "--role", "Backend Dev"]
    assert main(argv) == 0
    capsys.readouterr()
    assert main(argv) == 0
    assert "Already tracking" in capsys.readouterr().out
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1


def test_track_duplicate_message_keeps_company_casing(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    argv = ["track", str(posting_path), "--profile", str(profile_path),
            "--company", "Acme Corp", "--role", "Backend Dev"]
    assert main(argv) == 0
    capsys.readouterr()
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "Already tracking Acme Corp — Backend Dev" in out


def test_analyze_json_output(tmp_path, capsys):
    import json

    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path), "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["score"] == 67
    assert "python" in report["matched"]
    assert "kubernetes" in report["missing"]


def test_read_posting_expands_home(tmp_path, monkeypatch):
    from applymap.cli import _read_posting

    monkeypatch.setenv("HOME", str(tmp_path))
    posting = tmp_path / "posting.txt"
    posting.write_text("Python developer", encoding="utf-8")
    assert _read_posting("~/posting.txt") == "Python developer"


def test_cover_letter_output_creates_parent_dirs(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setattr(
        cli_mod, "draft_cover_letter", lambda prof, posting, company, role: "Dear Acme"
    )
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    out = tmp_path / "letters" / "acme.md"
    rc = main(
        [
            "cover-letter",
            str(posting_path),
            "--company", "Acme",
            "--role", "Backend Dev",
            "--profile", str(profile_path),
            "--output", str(out),
        ]
    )
    assert rc == 0
    assert out.read_text(encoding="utf-8") == "Dear Acme\n"
    assert "Wrote cover letter" in capsys.readouterr().out


def test_track_duplicate_ignores_case_and_whitespace(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    base = ["track", str(posting_path), "--profile", str(profile_path)]
    assert main(base + ["--company", "Acme", "--role", "Backend Dev"]) == 0
    capsys.readouterr()
    # Same application with different casing/whitespace must not double-log.
    assert main(base + ["--company", "  acme ", "--role", "BACKEND dev"]) == 0
    assert "Already tracking" in capsys.readouterr().out
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1


def test_analyze_ai_skips_api_call_when_nothing_missing(tmp_path, capsys, monkeypatch):
    import yaml
    from applymap import cli as cli_mod

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    called = []
    monkeypatch.setattr(
        cli_mod, "summarize_gaps",
        lambda prof, missing: called.append(missing) or "summary",
    )
    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        yaml.safe_dump({"name": "T", "skills": ["python", "sql"]}), encoding="utf-8"
    )
    posting_path = tmp_path / "posting.txt"
    posting_path.write_text("Python and SQL developer.", encoding="utf-8")
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path), "--ai"])
    assert rc == 0
    assert called == []  # no paid API call when there is nothing to analyze
    assert "No missing skills" in capsys.readouterr().out


def test_analyze_shows_mention_counts(tmp_path, capsys):
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    posting_path.write_text(
        "Backend developer: Python, Python, SQL, and Kubernetes, Kubernetes, "
        "Kubernetes experience required.",
        encoding="utf-8",
    )
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "python (mentioned 2x)" in out
    assert "kubernetes (mentioned 3x)" in out


def test_analyze_json_includes_mentions(tmp_path, capsys):
    import json

    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path), "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mentions"]["python"] == 1
    assert report["mentions"]["kubernetes"] == 1


def test_rank_min_score_hides_low_fit(tmp_path, capsys):
    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    rc = main(["rank", str(good), str(bad), "--profile", str(profile_path),
               "--min-score", "50"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "good" in out
    assert "bad" not in out.split("hidden")[0]
    assert "1 posting(s) below --min-score 50 hidden" in out


def test_rank_min_score_filters_csv(tmp_path):
    import csv

    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    csv_path = tmp_path / "rank.csv"
    rc = main(["rank", str(good), str(bad), "--profile", str(profile_path),
               "--csv", str(csv_path), "--min-score", "50"])
    assert rc == 0
    with open(csv_path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["label"] for r in rows] == ["good"]


def test_rank_min_score_rejects_out_of_range(capsys):
    with __import__("pytest").raises(SystemExit) as exc:
        main(["rank", "x.txt", "--min-score", "101"])
    assert exc.value.code == 2
    assert "between 0 and 100" in capsys.readouterr().err


def test_rank_csv_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    rc = main(["rank", str(good), "--profile", str(profile_path),
               "--csv", "~/reports/rank.csv"])
    assert rc == 0
    assert (tmp_path / "reports" / "rank.csv").exists()
    assert not (tmp_path / "~").exists()


def test_cover_letter_output_expands_home(tmp_path, monkeypatch):
    from applymap import cli as cli_mod

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setattr(
        cli_mod, "draft_cover_letter", lambda prof, posting, company, role: "Dear Acme"
    )
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(
        [
            "cover-letter", str(posting_path),
            "--company", "Acme", "--role", "Backend Dev",
            "--profile", str(profile_path),
            "--output", "~/letters/acme.md",
        ]
    )
    assert rc == 0
    assert (tmp_path / "letters" / "acme.md").read_text(encoding="utf-8") == "Dear Acme\n"
    assert not (tmp_path / "~").exists()


def test_rank_json_output(tmp_path, capsys):
    import json

    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    rc = main(["rank", str(good), str(bad), "--profile", str(profile_path),
               "--json"])
    assert rc == 0
    ranked = json.loads(capsys.readouterr().out)
    assert ranked[0]["label"] == "good"
    assert ranked[1]["label"] == "bad"
    assert ranked[0]["score"] >= ranked[1]["score"]
    assert "matched" in ranked[0] and "missing" in ranked[0]


def test_rank_json_respects_min_score(tmp_path, capsys):
    import json

    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    rc = main(["rank", str(good), str(bad), "--profile", str(profile_path),
               "--json", "--min-score", "50"])
    assert rc == 0
    ranked = json.loads(capsys.readouterr().out)
    assert [r["label"] for r in ranked] == ["good"]


def test_rank_json_reports_hidden_counts(tmp_path, capsys):
    import json

    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    rc = main(["rank", str(good), str(bad), "--profile", str(profile_path),
               "--json", "--min-score", "50"])
    assert rc == 0
    captured = capsys.readouterr()
    ranked = json.loads(captured.out)
    assert [r["label"] for r in ranked] == ["good"]
    assert "1 posting(s) below --min-score 50 hidden" in captured.err


def test_rank_json_reports_limited_counts(tmp_path, capsys):
    import json

    profile_path, _ = _write_profile_and_posting(tmp_path)
    first = tmp_path / "first.txt"
    first.write_text("Python and SQL developer.", encoding="utf-8")
    second = tmp_path / "second.txt"
    second.write_text("Python developer.", encoding="utf-8")
    third = tmp_path / "third.txt"
    third.write_text("Python and Docker developer.", encoding="utf-8")
    rc = main(["rank", str(first), str(second), str(third),
               "--profile", str(profile_path), "--json", "--limit", "1"])
    assert rc == 0
    captured = capsys.readouterr()
    ranked = json.loads(captured.out)
    assert len(ranked) == 1
    assert "2 posting(s) below --limit 1 hidden" in captured.err


def _write_sparse_profile(tmp_path, **overrides):
    import yaml

    data = {"name": "", "headline": "", "skills": [],
            "experience": [], "target_roles": []}
    data.update(overrides)
    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_check_profile_clean_passes(tmp_path, capsys):
    import yaml

    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        yaml.safe_dump(
            {
                "name": "Test Dev",
                "headline": "Software engineering student",
                "skills": ["python", "sql", "docker"],
                "experience": ["automated deployments"],
                "target_roles": ["Backend Developer"],
            }
        ),
        encoding="utf-8",
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 0
    assert "Profile looks good." in capsys.readouterr().out


def test_check_profile_reports_gaps(tmp_path, capsys):
    profile_path = _write_sparse_profile(tmp_path)
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Profile issues found:" in out
    assert "name is empty" in out
    assert "no skills listed" in out
    assert "no target_roles" in out
    assert "no experience entries" in out


def test_check_profile_warns_on_unknown_skills(tmp_path, capsys):
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h", skills=["python", "cobol"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "cobol" in out
    assert "matcher's vocabulary" in out


def test_check_profile_accepts_versioned_skills(tmp_path, capsys):
    # Issue #68 fixed matching for "python3", but check-profile still
    # called it unknown ("will never match a posting") — it matches as
    # "python", so the profile is fine.
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h", skills=["python3", "sql"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 0
    assert "Profile looks good." in capsys.readouterr().out


def test_check_profile_accepts_hyphenated_skill_spellings(tmp_path, capsys):
    # Same shape as the versioned-skill case: "spring-boot" is how
    # postings spell the skill, so it matches as "spring boot" and is
    # not unknown vocabulary.
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h",
        skills=["spring-boot", "power-bi", "github-actions"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 0
    assert "Profile looks good." in capsys.readouterr().out


def test_check_profile_missing_file_is_friendly_error(tmp_path, capsys):
    rc = main(["check-profile", "--profile", str(tmp_path / "nope.yaml")])
    assert rc == 1
    assert "Profile not found" in capsys.readouterr().err


def test_parser_has_check_profile_subcommand():
    parser = build_parser()
    subparsers = parser._subparsers._group_actions[0]
    assert "check-profile" in subparsers.choices
    assert callable(subparsers.choices["check-profile"].get_default("func"))


def test_applications_json_output(tmp_path, monkeypatch, capsys):
    import json

    _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["applications", "--json"])
    assert rc == 0
    entries = json.loads(capsys.readouterr().out)
    assert len(entries) == 2
    assert entries[0]["company"] == "Globex"  # newest first, same as text output
    assert entries[1]["company"] == "Acme"


def test_applications_json_respects_status_filter(tmp_path, monkeypatch, capsys):
    import json

    _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["applications", "--json", "--status", "interview"])
    assert rc == 0
    entries = json.loads(capsys.readouterr().out)
    assert len(entries) == 1
    assert entries[0]["company"] == "Globex"


def test_applications_json_sanitizes_non_numeric_scores(tmp_path, monkeypatch, capsys):
    # A hand-edited log can carry a NaN score (json.loads accepts the
    # literal); dumping it raw printed a bare NaN, which is not valid
    # JSON and broke anything piping the output into jq. It reads as
    # null now, like export --format json already did.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-11-20", "company": "Acme", "role": "Backend Dev",
                 "score": float("nan"), "status": "applied"},
                {"date": "2026-11-21", "company": "Beta", "role": "SDE",
                 "score": 80, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["applications", "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "NaN" not in out
    entries = json.loads(
        out, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    assert entries[0]["company"] == "Beta"
    assert entries[0]["score"] == 80
    assert entries[1]["company"] == "Acme"
    assert entries[1]["score"] is None


def test_applications_json_blanks_non_string_text_fields(tmp_path, monkeypatch, capsys):
    # The text listing and the CSV export already blank a list or
    # mapping where a text field belongs; applications --json spread
    # the raw record instead, so a hand-edited log handed scripts a
    # company that was a list and a role that was a dict. Non-string
    # fields read blank now, like a missing field, a bare skill string
    # reads as one skill, and valid fields are untouched.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": {"y": 2026}, "company": ["Acme"],
              "role": {"title": "Dev"}, "score": 67, "status": "applied",
              "posting": {"path": "p.txt"}, "notes": ["call", "Dana"],
              "matched_skills": "python",
              "missing_skills": ["docker", 5, True]}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["applications", "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "['Acme']" not in out
    assert "{'title': 'Dev'}" not in out
    entries = json.loads(out)
    assert entries == [
        {"date": "", "company": "", "role": "", "score": 67,
         "status": "applied", "posting": "", "notes": "",
         "matched_skills": ["python"], "missing_skills": ["docker"],
         "posting_changed": False}
    ]


def test_parser_has_update_status_subcommand():
    parser = build_parser()
    subparsers = parser._subparsers._group_actions[0]
    assert "update-status" in subparsers.choices
    assert callable(subparsers.choices["update-status"].get_default("func"))


def test_update_status_changes_record(tmp_path, monkeypatch, capsys):
    import json

    log = _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview"])
    assert rc == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    acme = [e for e in entries if e["company"] == "Acme"][0]
    assert acme["status"] == "interview"
    assert "Updated Acme" in capsys.readouterr().out


def test_update_status_matches_case_insensitively(tmp_path, monkeypatch):
    import json

    log = _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "  ACME ", "--role", "backend dev",
               "--status", "rejected"])
    assert rc == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert [e for e in entries if e["company"] == "Acme"][0]["status"] == "rejected"


def test_update_status_not_found_is_friendly_error(tmp_path, monkeypatch, capsys):
    _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "Nope", "--role", "Dev",
               "--status", "offer"])
    assert rc == 1
    assert "No tracked application" in capsys.readouterr().out


def test_update_status_ambiguous_match_lists_candidates(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
                 "score": 67, "status": "applied"},
                {"date": "2026-10-11", "company": "Acme", "role": "Backend Dev",
                 "score": 50, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Multiple applications" in out
    # Neither record is changed when the match is ambiguous.
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert all(e["status"] == "applied" for e in entries)


def test_ambiguous_match_listings_hide_non_string_fields(tmp_path, monkeypatch, capsys):
    # The candidate listings printed the raw log values, so a
    # hand-edited date or posting showed as its Python repr and a
    # non-string status (normalized to None on load) showed as the
    # literal "None". Both listings blank those cells now, like the
    # applications listing does.
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": ["2026-10-10"], "company": "Acme",
                 "role": "Backend Dev", "score": 67,
                 "status": ["applied"], "posting": ["/a.txt"]},
                {"date": "2026-10-11", "company": "Acme",
                 "role": "Backend Dev", "score": 50, "status": "applied",
                 "posting": "/b.txt"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Multiple applications" in out
    assert "['2026-10-10']" not in out
    assert "['/a.txt']" not in out
    assert "[None]" not in out
    assert "[?]  ?" in out
    rc = main(["untrack", "--company", "Acme", "--role", "Backend Dev"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Multiple applications" in out
    assert "['2026-10-10']" not in out
    assert "['/a.txt']" not in out
    assert "[None]" not in out


def test_track_warns_when_no_skills_recognized(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, _ = _write_profile_and_posting(tmp_path)
    posting_path = tmp_path / "vague.txt"
    posting_path.write_text(
        "We are hiring a motivated team player for exciting opportunities.",
        encoding="utf-8",
    )
    rc = main(["track", str(posting_path), "--profile", str(profile_path),
               "--company", "Vague", "--role", "Person"])
    assert rc == 0
    assert "No recognizable tech skills" in capsys.readouterr().out
    # The application is still logged — the warning is informational only.
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1
    # No recognizable skills means no meaningful score (issue #10).
    assert entries[0]["score"] is None


def test_track_no_warning_when_skills_found(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["track", str(posting_path), "--profile", str(profile_path)])
    assert rc == 0
    assert "No recognizable tech skills" not in capsys.readouterr().out


def test_applications_json_empty_log(tmp_path, monkeypatch, capsys):
    import json

    _seed_applications_log(tmp_path, monkeypatch).unlink()
    rc = main(["applications", "--json"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == []


def test_stats_empty_log_message(tmp_path, monkeypatch, capsys):
    _seed_applications_log(tmp_path, monkeypatch).unlink()
    rc = main(["stats"])
    assert rc == 0
    assert "No applications tracked yet" in capsys.readouterr().out


def test_stats_summarizes_by_status_average_and_best_fit(tmp_path, monkeypatch, capsys):
    _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["stats"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "2 application(s) tracked" in out
    assert "applied: 1" in out
    assert "interview: 1" in out
    assert "Average fit score: 74/100" in out  # round((67 + 82) / 2)
    assert "Best fit: Globex — SDE (82/100)" in out


def test_stats_best_fit_hides_non_string_company_and_role(tmp_path, monkeypatch, capsys):
    # Issue #82: the Best fit line printed the raw log value, so a
    # hand-edited `company: ["Acme"]` on the best-fitting record showed
    # "['Acme']". Non-string fields read as unknown now, like the
    # applications and followup listings do.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-11-20", "company": ["Acme"],
                 "role": {"title": "Dev"}, "score": 90, "status": "applied"},
                {"date": "2026-11-21", "company": "Beta", "role": "SDE",
                 "score": 80, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "['Acme']" not in out
    assert "{'title': 'Dev'}" not in out
    assert "Best fit: (unknown company) — (unknown role) (90/100)" in out


def test_stats_json_reports_totals_statuses_and_best_fit(tmp_path, monkeypatch, capsys):
    import json

    _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["stats", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["total"] == 2
    assert data["by_status"] == {"applied": 1, "interview": 1}
    assert data["average_score"] == 74  # round((67 + 82) / 2)
    assert data["best_fit"] == {"company": "Globex", "role": "SDE", "score": 82}


def test_stats_json_best_fit_nulls_non_string_company_and_role(tmp_path, monkeypatch, capsys):
    # Same family as the text line (issue #82), on the JSON side: a
    # list or mapping where company/role belongs is not a name, so the
    # field reads as null instead of leaking the raw shape to scripts.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-11-20", "company": ["Acme"],
                 "role": {"title": "Dev"}, "score": 90, "status": "applied"},
                {"date": "2026-11-21", "company": "Beta", "role": "SDE",
                 "score": 80, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["stats", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["best_fit"] == {"company": None, "role": None, "score": 90}


def test_stats_json_empty_log_reports_zeros(tmp_path, monkeypatch, capsys):
    import json

    _seed_applications_log(tmp_path, monkeypatch).unlink()
    rc = main(["stats", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {"total": 0, "by_status": {}, "average_score": None,
                    "best_fit": None, "most_missing_skills": []}


def test_stats_ignores_non_finite_scores(tmp_path, monkeypatch, capsys):
    # json.loads accepts NaN/Infinity literals, so a hand-edited log can
    # carry one; round(nan) raises ValueError and round(inf) raises
    # OverflowError, so a single bad row used to crash `applymap stats`.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-11-20", "company": "Acme", "role": "Backend Dev",
                 "score": float("nan"), "status": "applied"},
                {"date": "2026-11-21", "company": "Beta", "role": "SDE",
                 "score": float("inf"), "status": "applied"},
                {"date": "2026-11-22", "company": "Gamma", "role": "SDE",
                 "score": 80, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "Average fit score: 80/100" in out
    assert "Best fit: Gamma — SDE (80/100)" in out
    assert main(["stats", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["average_score"] == 80
    assert data["best_fit"]["score"] == 80


def test_stats_ignores_out_of_range_scores(tmp_path, monkeypatch, capsys):
    # The matcher only produces 0-100, so a hand-edited 250 or -5 is
    # corruption like a bool or NaN: it used to print as "250/100" and
    # drag the average past 100. It counts as no score now, everywhere
    # _is_numeric_score is the gate.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-11-20", "company": "Acme", "role": "Backend Dev",
                 "score": 250, "status": "applied"},
                {"date": "2026-11-21", "company": "Beta", "role": "SDE",
                 "score": -5, "status": "applied"},
                {"date": "2026-11-22", "company": "Gamma", "role": "SDE",
                 "score": 80, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "Average fit score: 80/100" in out
    assert "Best fit: Gamma — SDE (80/100)" in out
    assert "250/100" not in out
    assert main(["stats", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["average_score"] == 80
    assert data["best_fit"]["score"] == 80
    assert main(["applications"]) == 0
    out = capsys.readouterr().out
    assert "250/100" not in out
    assert "n/a" in out


def test_parser_has_stats_subcommand():
    assert "stats" in build_parser()._subparsers._group_actions[0].choices


def test_export_writes_csv_with_header_and_rows(tmp_path, monkeypatch, capsys):
    import csv

    _seed_applications_log(tmp_path, monkeypatch)
    out = tmp_path / "apps.csv"
    rc = main(["export", "--csv", str(out)])
    assert rc == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert rows[0] == ["date", "company", "role", "status", "score",
                       "matched_skills", "missing_skills", "posting", "notes",
                       "posting_changed"]
    assert rows[1][1:5] == ["Globex", "SDE", "interview", "82"]
    assert rows[2][1:5] == ["Acme", "Backend Dev", "applied", "67"]
    # Records seeded before --notes existed have no notes field: empty cell.
    assert rows[1][-2] == "" and rows[2][-2] == ""
    # Seeded records have no posting file, so nothing can have changed.
    assert rows[1][-1] == "false" and rows[2][-1] == "false"
    assert "Wrote 2 application(s)" in capsys.readouterr().out


def test_export_creates_parent_dirs_and_expands_home(tmp_path, monkeypatch):
    log = _seed_applications_log(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    rc = main(["export", "--csv", "~/reports/apps.csv"])
    assert rc == 0
    assert (tmp_path / "reports" / "apps.csv").exists()


def test_export_empty_log_writes_header_only(tmp_path, monkeypatch):
    import csv

    _seed_applications_log(tmp_path, monkeypatch).unlink()
    out = tmp_path / "apps.csv"
    rc = main(["export", "--csv", str(out)])
    assert rc == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 1  # header only


def test_parser_has_export_subcommand():
    assert "export" in build_parser()._subparsers._group_actions[0].choices


def test_read_posting_bad_encoding_is_friendly_error(tmp_path, capsys):
    profile_path, _ = _write_profile_and_posting(tmp_path)
    bad = tmp_path / "posting.bin"
    bad.write_bytes(b"\xff\xfe\x00not text")
    rc = main(["analyze", str(bad), "--profile", str(profile_path)])
    assert rc == 1
    assert "not valid UTF-8" in capsys.readouterr().err


def test_read_posting_bad_encoding_on_track_is_friendly_error(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, _ = _write_profile_and_posting(tmp_path)
    bad = tmp_path / "posting.bin"
    bad.write_bytes(b"\xff\xfe\x00not text")
    rc = main(["track", str(bad), "--profile", str(profile_path)])
    assert rc == 1
    assert "not valid UTF-8" in capsys.readouterr().err


def test_stats_prints_conversion_funnel(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "A", "role": "R", "score": 80, "status": "applied"},
                {"date": "2026-10-02", "company": "B", "role": "R", "score": 70, "status": "applied"},
                {"date": "2026-10-03", "company": "C", "role": "R", "score": 90, "status": "interview"},
                {"date": "2026-10-04", "company": "D", "role": "R", "score": 85, "status": "offer"},
                {"date": "2026-10-05", "company": "E", "role": "R", "score": 60, "status": "rejected"},
                {"date": "2026-10-06", "company": "F", "role": "R", "score": 50, "status": "interested"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["stats"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Conversion funnel" in out
    assert "interview rate: 40% of 5" in out  # 2 interviews (interview+offer) of 5 in pipeline
    assert "offer rate: 50% of interviews" in out  # 1 offer of 2 interviews


def test_stats_funnel_handles_zero_interviews(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": "2026-10-01", "company": "A", "role": "R", "score": 80, "status": "applied"}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["stats"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "interview rate: 0% of 1" in out
    assert "offer rate" not in out  # no interviews yet, so no offer rate


def test_export_json_writes_records(tmp_path, monkeypatch, capsys):
    _seed_applications_log(tmp_path, monkeypatch)
    out = tmp_path / "apps.json"
    rc = main(["export", "--csv", str(out), "--format", "json"])
    assert rc == 0
    import json

    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data) == 2
    assert data[0]["company"] == "Globex"  # newest first, like `applications`
    assert data[1]["company"] == "Acme"
    assert "(json)" in capsys.readouterr().out


def test_export_json_blanks_non_string_text_fields(tmp_path, monkeypatch, capsys):
    # Same gap as applications --json (see the test above): the JSON
    # export spread the raw record while the CSV branch blanked the
    # same fields. Non-string fields read blank now; valid fields and
    # the posting_changed flag are untouched.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": {"y": 2026}, "company": ["Acme"],
              "role": {"title": "Dev"}, "score": 67, "status": "applied",
              "posting": {"path": "p.txt"}, "notes": ["call", "Dana"]}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    out = tmp_path / "apps.json"
    rc = main(["export", "--csv", str(out), "--format", "json"])
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data == [
        {"date": "", "company": "", "role": "", "score": 67,
         "status": "applied", "posting": "", "notes": "",
         "posting_changed": False}
    ]


def test_export_still_defaults_to_csv(tmp_path, monkeypatch):
    _seed_applications_log(tmp_path, monkeypatch)
    out = tmp_path / "apps.csv"
    rc = main(["export", "--csv", str(out)])
    assert rc == 0
    header = out.read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("date,company,role")


def test_followup_lists_stale_applications_oldest_first(tmp_path, monkeypatch, capsys):
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    old = (today - datetime.timedelta(days=45)).isoformat()
    older = (today - datetime.timedelta(days=60)).isoformat()
    recent = (today - datetime.timedelta(days=5)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": old, "company": "StaleCo", "role": "Dev", "score": 80, "status": "applied"},
                {"date": older, "company": "OlderCo", "role": "Dev", "score": 75, "status": "applied"},
                {"date": old, "company": "InterviewCo", "role": "Dev", "score": 85, "status": "interview"},
                {"date": recent, "company": "RecentCo", "role": "Dev", "score": 70, "status": "applied"},
                {"date": "not-a-date", "company": "BadDateCo", "role": "Dev", "score": 60, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup"])
    assert rc == 0
    lines = [l for l in capsys.readouterr().out.splitlines() if " 45d" in l or " 60d" in l]
    assert len(lines) == 3
    assert "OlderCo" in lines[0]  # longest waiting first
    assert "StaleCo" in lines[1]
    assert "InterviewCo" in lines[2]  # interview status counts too (issue #24)
    assert "[interview]" in lines[2]
    assert "RecentCo" not in capsys.readouterr().out
    assert "BadDateCo" not in capsys.readouterr().out  # bad date skipped, not crashed


def test_followup_ignores_offer_rejected_and_interested(tmp_path, monkeypatch, capsys):
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    old = (today - datetime.timedelta(days=45)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": old, "company": "OfferCo", "role": "Dev", "score": 90, "status": "offer"},
                {"date": old, "company": "RejectedCo", "role": "Dev", "score": 50, "status": "rejected"},
                {"date": old, "company": "WishlistCo", "role": "Dev", "score": 70, "status": "interested"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup"])
    assert rc == 0
    assert "All caught up" in capsys.readouterr().out


def test_followup_custom_days_threshold(tmp_path, monkeypatch, capsys):
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": (today - datetime.timedelta(days=10)).isoformat(),
                 "company": "WeekCo", "role": "Dev", "score": 80, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup", "--days", "7"])
    assert rc == 0
    assert "WeekCo" in capsys.readouterr().out
    rc = main(["followup", "--days", "30"])
    assert rc == 0
    assert "All caught up" in capsys.readouterr().out


def test_parser_has_followup_subcommand():
    parser = build_parser()
    args = parser.parse_args(["followup", "--days", "14"])
    assert args.command == "followup"
    assert args.days == 14


def test_followup_json_reports_stale_applications(tmp_path, monkeypatch, capsys):
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    old = (today - datetime.timedelta(days=45)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": old, "company": "StaleCo", "role": "Dev", "score": 80, "status": "applied"},
                {"date": old, "company": "OfferCo", "role": "Dev", "score": 90, "status": "offer"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup", "--json"])
    assert rc == 0
    # Pure JSON on stdout: nothing before the array, so scripts can pipe it.
    parsed = json.loads(capsys.readouterr().out)
    assert parsed == [
        {"days_waiting": 45, "date": old, "company": "StaleCo",
         "role": "Dev", "status": "applied", "notes": None, "posting": None,
         "posting_changed": False}
    ]


def test_followup_json_includes_notes_and_posting(tmp_path, monkeypatch, capsys):
    """The follow-up decision needs the note (who to contact, deadline)
    and the posting file, so --json carries both instead of dropping them."""
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    old = (today - datetime.timedelta(days=45)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": old, "company": "StaleCo", "role": "Dev", "score": 80,
                 "status": "applied",
                 "notes": "Recruiter: Dana, deadline Nov 20",
                 "posting": "postings/staleco-dev.txt"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup", "--json"])
    assert rc == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed == [
        {"days_waiting": 45, "date": old, "company": "StaleCo",
         "role": "Dev", "status": "applied",
         "notes": "Recruiter: Dana, deadline Nov 20",
         "posting": "postings/staleco-dev.txt", "posting_changed": False}
    ]


def test_followup_json_blanks_non_string_text_fields(tmp_path, monkeypatch, capsys):
    # Same gap as applications --json: followup --json read the raw
    # record while the text listing blanked the same fields. Non-string
    # fields read blank now; the wait and the valid fields are untouched.
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    old = (today - datetime.timedelta(days=45)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": old, "company": ["StaleCo"],
              "role": {"title": "Dev"}, "score": 80, "status": "applied",
              "notes": ["call Dana"], "posting": {"path": "x.txt"}}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup", "--json"])
    assert rc == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed == [
        {"days_waiting": 45, "date": old, "company": "",
         "role": "", "status": "applied", "notes": "",
         "posting": "", "posting_changed": False}
    ]


def test_followup_json_empty_log_reports_empty_list(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup", "--json"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == []


def test_rank_disambiguates_identical_stems(tmp_path, monkeypatch, capsys):
    import os
    from applymap import cli as cli_mod

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    p1 = tmp_path / "a" / "backend.txt"
    p2 = tmp_path / "b" / "backend.txt"
    p1.write_text("We need Python and SQL.", encoding="utf-8")
    p2.write_text("We need Python and Docker.", encoding="utf-8")
    profile = tmp_path / "profile.yaml"
    profile.write_text("name: T\nskills: [python, sql, docker]\n", encoding="utf-8")
    old_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        rc = main(["rank", "--profile", str(profile), str(p1), str(p2)])
    finally:
        os.chdir(old_cwd)
    assert rc == 0
    lines = [l for l in capsys.readouterr().out.splitlines() if "/100" in l]
    assert len(lines) == 2
    labels = [l.split("  ")[-1].strip() if False else l for l in lines]
    assert any("backend" in l and "(2)" not in l for l in lines)
    assert any("backend (2)" in l for l in lines)


def _seed_duplicate_company_role_log(tmp_path, monkeypatch):
    """Two Acme/Backend Dev entries tracked from different posting files."""
    import json
    from applymap import cli as cli_mod

    posting_a = tmp_path / "posting-a.txt"
    posting_a.write_text("Python backend role.", encoding="utf-8")
    posting_b = tmp_path / "posting-b.txt"
    posting_b.write_text("Python backend role, new requisition.", encoding="utf-8")
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
                 "posting": str(posting_a), "score": 67, "status": "applied"},
                {"date": "2026-10-15", "company": "Acme", "role": "Backend Dev",
                 "posting": str(posting_b), "score": 55, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    return log, posting_a, posting_b


def test_update_status_posting_disambiguates_duplicates(tmp_path, monkeypatch):
    import json

    log, _, posting_b = _seed_duplicate_company_role_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview", "--posting", str(posting_b)])
    assert rc == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert entries[0]["status"] == "applied"      # untouched
    assert entries[1]["status"] == "interview"   # the posting-b one


def test_update_status_posting_accepts_bare_filename(tmp_path, monkeypatch):
    import json

    log, _, _ = _seed_duplicate_company_role_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "offer", "--posting", "posting-a.txt"])
    assert rc == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert entries[0]["status"] == "offer"
    assert entries[1]["status"] == "applied"


def test_update_status_posting_matches_old_relative_path(tmp_path, monkeypatch):
    """An entry logged before absolute-path storage kept a relative
    posting string; update-status --posting the same file must still
    find it, the way track's duplicate check already does."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    monkeypatch.chdir(tmp_path)
    _write_profile_and_posting(tmp_path)
    (tmp_path / "applications.json").write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "Acme",
                 "role": "Backend Dev", "posting": "posting.txt",
                 "score": 67, "status": "applied"}
            ]
        ),
        encoding="utf-8",
    )
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview", "--posting", "posting.txt"])
    assert rc == 0
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert entries[0]["status"] == "interview"


def test_update_status_posting_no_match_is_friendly_error(tmp_path, monkeypatch, capsys):
    _seed_duplicate_company_role_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview", "--posting", "posting-c.txt"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "No tracked application" in out
    assert "posting-c.txt" in out


def test_update_status_ambiguity_lists_posting_files(tmp_path, monkeypatch, capsys):
    _seed_duplicate_company_role_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "posting-a.txt" in out
    assert "posting-b.txt" in out
    assert "--posting" in out


def test_track_failed_write_leaves_no_partial_log(tmp_path, monkeypatch, capsys):
    """A crash during the save leaves no half-written log and no temp file."""
    import os
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    # main() reports the failed save as "Error: ..." with exit 1 instead
    # of letting the OSError traceback escape.
    rc = main(["track", str(posting_path), "--profile", str(profile_path),
               "--company", "Acme", "--role", "Backend Dev"])
    assert rc == 1
    assert "Error: disk full" in capsys.readouterr().err
    assert not (tmp_path / "applications.json").exists()
    assert list(tmp_path.glob(".applications-*.tmp")) == []


def test_update_status_save_survives_roundtrip(tmp_path, monkeypatch):
    """Atomic save writes valid JSON that _load_applications reads back."""
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    cli_mod._save_applications([{"company": "Acme"}])
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert entries == [{"company": "Acme"}]
    assert list(tmp_path.glob(".applications-*.tmp")) == []


def test_read_posting_truncates_huge_file_with_warning(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "MAX_POSTING_CHARS", 50)
    big = tmp_path / "huge.txt"
    big.write_text("python " * 40, encoding="utf-8")
    text = cli_mod._read_posting(str(big))
    assert len(text) == 50
    assert text.startswith("python")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Warning" in captured.err
    assert "probably not a job posting" in captured.err


def test_analyze_json_output_stays_valid_for_oversized_posting(
    tmp_path, monkeypatch, capsys
):
    import json

    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "MAX_POSTING_CHARS", 50)
    profile_path, _ = _write_profile_and_posting(tmp_path)
    big = tmp_path / "huge.txt"
    big.write_text("python sql docker " * 20, encoding="utf-8")
    rc = main(["analyze", str(big), "--profile", str(profile_path), "--json"])
    assert rc == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["score"] is not None
    assert "Warning" in captured.err


def test_read_posting_normal_file_untouched(tmp_path, capsys):
    from applymap import cli as cli_mod

    small = tmp_path / "small.txt"
    small.write_text("python backend role", encoding="utf-8")
    assert cli_mod._read_posting(str(small)) == "python backend role"
    assert capsys.readouterr().out == ""


def test_track_backdates_application(tmp_path, monkeypatch):
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["track", str(posting_path), "--profile", str(profile_path),
               "--company", "Acme", "--role", "Backend Dev",
               "--date", "2026-10-01"])
    assert rc == 0
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert entries[0]["date"] == "2026-10-01"


def test_track_invalid_date_is_friendly_error(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["track", str(posting_path), "--profile", str(profile_path),
               "--company", "Acme", "--role", "Backend Dev",
               "--date", "2026-13-99"])
    assert rc == 1
    assert "not a valid date" in capsys.readouterr().err


def test_track_future_date_is_rejected(tmp_path, monkeypatch, capsys):
    import datetime
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    future = (datetime.date.today() + datetime.timedelta(days=7)).isoformat()
    rc = main(["track", str(posting_path), "--profile", str(profile_path),
               "--company", "Acme", "--role", "Backend Dev",
               "--date", future])
    assert rc == 1
    assert "in the future" in capsys.readouterr().err
    assert not (tmp_path / "applications.json").exists()


def test_track_duplicate_recognizes_old_relative_posting(tmp_path, monkeypatch, capsys):
    """Issue #20: an entry logged before absolute-path storage kept a
    relative posting string; re-tracking the same file must warn instead
    of logging a duplicate."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    monkeypatch.chdir(tmp_path)
    profile_path, _ = _write_profile_and_posting(tmp_path)
    (tmp_path / "applications.json").write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "Acme",
                 "role": "Backend Dev", "posting": "posting.txt",
                 "score": 67, "status": "applied"}
            ]
        ),
        encoding="utf-8",
    )
    rc = main(["track", "posting.txt", "--profile", str(profile_path),
               "--company", "Acme", "--role", "Backend Dev"])
    assert rc == 0
    assert "Already tracking" in capsys.readouterr().out
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1


def test_track_duplicate_matches_posting_by_bare_filename(tmp_path, monkeypatch, capsys):
    """An entry logged from another machine keeps an absolute path that
    can never resolve here; the bare filename still identifies the file."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    monkeypatch.chdir(tmp_path)
    profile_path, _ = _write_profile_and_posting(tmp_path)
    (tmp_path / "applications.json").write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "Acme",
                 "role": "Backend Dev", "posting": "/old/machine/posting.txt",
                 "score": 67, "status": "applied"}
            ]
        ),
        encoding="utf-8",
    )
    rc = main(["track", "posting.txt", "--profile", str(profile_path),
               "--company", "Acme", "--role", "Backend Dev"])
    assert rc == 0
    assert "Already tracking" in capsys.readouterr().out
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1


def test_analyze_json_ai_includes_gap_analysis(tmp_path, capsys, monkeypatch):
    """Issue #12: --json --ai puts the gap analysis in the JSON report
    instead of silently dropping it."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "is_configured", lambda: True)
    monkeypatch.setattr(
        cli_mod, "summarize_gaps",
        lambda prof, missing: f"Study: {', '.join(missing)}.",
    )
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path),
               "--json", "--ai"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert "kubernetes" in report["missing"]
    assert report["gap_analysis"] == "Study: kubernetes."


def test_analyze_json_ai_without_key_warns_and_nulls(tmp_path, capsys, monkeypatch):
    """Without a key, --json --ai yields gap_analysis: null plus a stderr
    warning — never a silent skip."""
    import json

    monkeypatch.delenv("APPLYMAP_API_KEY", raising=False)
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path),
               "--json", "--ai"])
    assert rc == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["gap_analysis"] is None
    assert "--ai had no effect" in out.err


def test_analyze_no_recognizable_skills_reports_not_meaningful(tmp_path, capsys):
    # A posting with no recognizable skills must not print "Fit score:
    # 0/100" — it would read as a true 0% fit (issue #10).
    profile_path, _ = _write_profile_and_posting(tmp_path)
    posting_path = tmp_path / "vague.txt"
    posting_path.write_text(
        "We are hiring a motivated team player for exciting opportunities.",
        encoding="utf-8",
    )
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Fit score:" not in out
    assert "not meaningful" in out


def test_analyze_json_null_score_when_no_requirements(tmp_path, capsys):
    import json

    profile_path, _ = _write_profile_and_posting(tmp_path)
    posting_path = tmp_path / "vague.txt"
    posting_path.write_text(
        "We are hiring a motivated team player for exciting opportunities.",
        encoding="utf-8",
    )
    rc = main(["analyze", str(posting_path), "--profile", str(profile_path), "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["score"] is None
    assert report["no_requirements"] is True


def test_rank_shows_na_for_skill_less_posting(tmp_path, capsys):
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    vague_path = tmp_path / "vague.txt"
    vague_path.write_text(
        "We are hiring a motivated team player for exciting opportunities.",
        encoding="utf-8",
    )
    rc = main(["rank", str(posting_path), str(vague_path),
               "--profile", str(profile_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "n/a" in out
    assert "None/100" not in out


def test_rank_min_score_keeps_skill_less_posting(tmp_path, capsys):
    # A skill-less posting (score None) is not comparable to --min-score:
    # it stays visible as n/a instead of being hidden or crashing the
    # comparison (issue #10).
    profile_path, _ = _write_profile_and_posting(tmp_path)
    vague_path = tmp_path / "vague.txt"
    vague_path.write_text(
        "We are hiring a motivated team player for exciting opportunities.",
        encoding="utf-8",
    )
    rc = main(["rank", str(vague_path), "--profile", str(profile_path),
               "--min-score", "50"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "n/a" in out
    assert "None/100" not in out


def test_applications_shows_na_for_null_score(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "VagueCo", "role": "Person",
                 "score": None, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["applications"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "n/a" in out
    assert "None/100" not in out


def test_read_posting_directory_is_friendly_error(tmp_path, capsys):
    # Passing a directory as the posting used to dump an
    # IsADirectoryError traceback.
    profile_path, _ = _write_profile_and_posting(tmp_path)
    rc = main(["analyze", str(tmp_path), "--profile", str(profile_path)])
    assert rc == 1
    assert "Cannot read posting file" in capsys.readouterr().err


def test_parser_has_untrack_subcommand():
    parser = build_parser()
    args = parser.parse_args(["untrack", "--company", "Acme", "--role", "Dev"])
    assert args.func.__name__ == "cmd_untrack"


def test_untrack_removes_matching_entry(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "Acme", "role": "Dev",
                 "score": 70, "status": "applied", "posting": "/a.txt"},
                {"date": "2026-10-02", "company": "Beta", "role": "Dev",
                 "score": 80, "status": "applied", "posting": "/b.txt"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["untrack", "--company", "Acme", "--role", "Dev"])
    assert rc == 0
    assert "Removed Acme" in capsys.readouterr().out
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert [e["company"] for e in entries] == ["Beta"]


def test_untrack_removal_hides_non_string_company_and_role(tmp_path, monkeypatch, capsys):
    # The removal message printed the raw log value, so a hand-edited
    # `company: ["Acme"]` showed "['Acme']" on the way out. Non-string
    # fields read as unknown now, like the listings do. The match uses
    # the record's text form ("['Acme']"), which is how the duplicate
    # check sees a non-string company too.
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": ["Acme"],
                 "role": {"title": "Dev"}, "score": 70, "status": "applied",
                 "posting": "/a.txt"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["untrack", "--company", "['Acme']",
               "--role", "{'title': 'Dev'}"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "['Acme']" not in out
    assert "{'title': 'Dev'}" not in out
    assert "Removed (unknown company) — (unknown role)" in out
    assert json.loads(log.read_text(encoding="utf-8")) == []


def test_untrack_not_found_is_friendly_error(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(json.dumps([]), encoding="utf-8")
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["untrack", "--company", "Nobody", "--role", "Nothing"])
    assert rc == 1
    assert "Nothing to remove" in capsys.readouterr().out


def test_untrack_ambiguous_match_needs_posting(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "Acme", "role": "Dev",
                 "score": 70, "status": "applied", "posting": "/a.txt"},
                {"date": "2026-10-05", "company": "Acme", "role": "Dev",
                 "score": 75, "status": "applied", "posting": "/b.txt"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["untrack", "--company", "Acme", "--role", "Dev"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Multiple applications match" in out
    assert "--posting" in out
    # Nothing was removed.
    assert len(json.loads(log.read_text(encoding="utf-8"))) == 2


def test_untrack_posting_disambiguates_duplicates(tmp_path, monkeypatch):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "Acme", "role": "Dev",
                 "score": 70, "status": "applied", "posting": "/tmp/a.txt"},
                {"date": "2026-10-05", "company": "Acme", "role": "Dev",
                 "score": 75, "status": "applied", "posting": "/tmp/b.txt"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["untrack", "--company", "Acme", "--role", "Dev",
               "--posting", "b.txt"])
    assert rc == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert [e["posting"] for e in entries] == ["/tmp/a.txt"]


def test_check_profile_suggests_close_skill_spelling(tmp_path, capsys):
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h", skills=["pythn"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "pythn" in out
    assert "did you mean 'python'?" in out


def test_check_profile_no_suggestion_when_nothing_close(tmp_path, capsys):
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h", skills=["cobol"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "cobol" in out
    assert "did you mean" not in out


def test_followup_negative_days_is_rejected(capsys):
    with __import__("pytest").raises(SystemExit) as exc:
        main(["followup", "--days", "-5"])
    assert exc.value.code == 2
    assert "needs 0 or more" in capsys.readouterr().err


def test_followup_zero_days_is_allowed(tmp_path, monkeypatch, capsys):
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": today.isoformat(), "company": "TodayCo",
                 "role": "Dev", "score": 80, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup", "--days", "0"])
    assert rc == 0
    assert "TodayCo" in capsys.readouterr().out


def test_rank_json_with_csv_keeps_stdout_parseable(tmp_path, capsys):
    # Issue #33: rank --json --csv used to print "Wrote ranking to ..."
    # on stdout after the JSON, so piping stdout into jq failed. The
    # notice now goes to stderr and stdout stays pure JSON.
    import json

    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    csv_path = tmp_path / "rank.csv"
    rc = main(["rank", str(good), "--profile", str(profile_path),
               "--json", "--csv", str(csv_path)])
    assert rc == 0
    captured = capsys.readouterr()
    ranked = json.loads(captured.out)
    assert [r["label"] for r in ranked] == ["good"]
    assert "Wrote ranking" not in captured.out
    assert "Wrote ranking" in captured.err
    assert csv_path.exists()


def test_rank_limit_shows_only_top_postings(tmp_path, capsys):
    profile_path, _ = _write_profile_and_posting(tmp_path)
    good = tmp_path / "good.txt"
    good.write_text("Python and SQL developer.", encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("Rust and Kubernetes engineer.", encoding="utf-8")
    rc = main(["rank", str(good), str(bad), "--profile", str(profile_path),
               "--limit", "1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "good" in out
    assert "bad" not in out.split("hidden")[0]
    assert "1 posting(s) below --limit 1 hidden" in out


def test_rank_limit_rejects_zero(capsys):
    with __import__("pytest").raises(SystemExit) as exc:
        main(["rank", "x.txt", "--limit", "0"])
    assert exc.value.code == 2
    assert "not positive" in capsys.readouterr().err


def test_export_output_flag_writes_json(tmp_path, monkeypatch, capsys):
    # Issue #38: --csv as the only output flag was misleading when the
    # format is JSON. --output does the same job with an honest name,
    # and --csv still works as an alias.
    import json

    _seed_applications_log(tmp_path, monkeypatch)
    out = tmp_path / "apps.json"
    rc = main(["export", "--output", str(out), "--format", "json"])
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data) == 2
    assert data[0]["company"] == "Globex"  # newest first, like `applications`
    assert data[1]["company"] == "Acme"
    assert "(json)" in capsys.readouterr().out


def test_export_null_skill_lists_writes_blank_columns(tmp_path, monkeypatch):
    # Issue #40: a tracked record with null skill lists (hand-edited
    # log, or written before those fields existed) crashed export
    # with TypeError instead of writing the row with blank columns.
    import csv
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
              "score": 67, "status": "applied",
              "matched_skills": None, "missing_skills": None}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    out = tmp_path / "apps.csv"
    assert main(["export", "--csv", str(out)]) == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert rows[1][1] == "Acme"
    assert rows[1][5] == "" and rows[1][6] == ""


def test_stats_and_export_drop_non_string_skills(tmp_path, monkeypatch, capsys):
    # A hand-edited log with a non-string entry in a skill list (5, true)
    # used to crash stats — the tie-break sort compared the int against
    # real skill names and raised TypeError — and export died the same way
    # in "; ".join(). Only real text is a skill; the rest is dropped.
    import csv
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps([
            {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
             "score": 67, "status": "applied",
             "matched_skills": ["python"], "missing_skills": [5, "python"]},
            {"date": "2026-10-11", "company": "Globex", "role": "SDE",
             "score": 82, "status": "interview",
             "matched_skills": [True], "missing_skills": ["rust"]},
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "python: missing from 1 application(s)" in out
    assert "rust: missing from 1 application(s)" in out
    out_csv = tmp_path / "apps.csv"
    assert main(["export", "--csv", str(out_csv)]) == 0
    rows = list(csv.reader(out_csv.read_text(encoding="utf-8").splitlines()))
    # Newest first: Globex (matched [True] -> blank, missing rust),
    # then Acme (missing 5 dropped, python kept).
    assert rows[1][5] == "" and rows[1][6] == "rust"
    assert rows[2][5] == "python" and rows[2][6] == "python"


def test_init_profile_to_directory_is_friendly_error(tmp_path, capsys):
    # Pointing --path at an existing directory used to dump a raw
    # IsADirectoryError traceback; main() now catches OSError.
    from applymap.cli import main

    rc = main(["init-profile", "--path", str(tmp_path), "--force"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "Error:" in err
    assert "Traceback" not in err


def test_check_profile_warns_on_unknown_fields(tmp_path, capsys):
    import yaml

    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        yaml.safe_dump(
            {
                "name": "Test Dev",
                "headline": "Software engineering student",
                "skills": ["python"],
                "experience": ["automated deployments"],
                "target_roles": ["Backend Developer"],
                "skils": ["python"],
                "targt_roles": ["Backend Developer"],
            }
        ),
        encoding="utf-8",
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "unrecognized profile field 'skils' (did you mean 'skills'?)" in out
    assert "unrecognized profile field 'targt_roles' (did you mean 'target_roles'?)" in out


def test_track_same_filename_different_posting_is_not_a_duplicate(tmp_path, monkeypatch, capsys):
    """Issue #54: two different postings that share a filename are two
    applications, not one — the dedup check compares posting content."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, _ = _write_profile_and_posting(tmp_path)
    first_dir = tmp_path / "acme"
    second_dir = tmp_path / "other"
    first_dir.mkdir()
    second_dir.mkdir()
    first = first_dir / "posting.txt"
    first.write_text("Backend developer: Python, SQL, Kubernetes.", encoding="utf-8")
    second = second_dir / "posting.txt"
    second.write_text("Frontend developer: React, TypeScript, CSS.", encoding="utf-8")
    base = ["--profile", str(profile_path), "--company", "Acme",
            "--role", "Backend Dev"]
    assert main(["track", str(first)] + base) == 0
    capsys.readouterr()
    assert main(["track", str(second)] + base) == 0
    assert "Already tracking" not in capsys.readouterr().out
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 2
    assert entries[0]["posting_sha256"] != entries[1]["posting_sha256"]


def test_track_same_filename_same_content_is_still_a_duplicate(tmp_path, monkeypatch, capsys):
    """Same posting text under the same filename in two folders is the
    same application, even when the paths differ."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, _ = _write_profile_and_posting(tmp_path)
    first_dir = tmp_path / "acme"
    second_dir = tmp_path / "other"
    first_dir.mkdir()
    second_dir.mkdir()
    text = "Backend developer: Python, SQL, Kubernetes."
    first = first_dir / "posting.txt"
    first.write_text(text, encoding="utf-8")
    second = second_dir / "posting.txt"
    second.write_text(text, encoding="utf-8")
    base = ["--profile", str(profile_path), "--company", "Acme",
            "--role", "Backend Dev"]
    assert main(["track", str(first)] + base) == 0
    capsys.readouterr()
    assert main(["track", str(second)] + base) == 0
    assert "Already tracking" in capsys.readouterr().out
    entries = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))
    assert len(entries) == 1


def test_applications_flags_posting_changed_since_tracked(tmp_path, monkeypatch, capsys):
    """A posting edited after tracking makes the stored score stale;
    `applications` says so in text and --json output."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    assert main(["track", str(posting_path), "--profile", str(profile_path),
                 "--company", "Acme", "--role", "Backend Dev"]) == 0
    capsys.readouterr()
    posting_path.write_text(
        "Backend developer: Python, SQL, Kubernetes, and Go required.",
        encoding="utf-8",
    )
    assert main(["applications", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)
    assert entries[0]["posting_changed"] is True
    assert main(["applications"]) == 0
    assert "posting changed since tracked" in capsys.readouterr().out


def test_applications_no_flag_when_posting_unchanged(tmp_path, monkeypatch, capsys):
    """An untouched posting reports posting_changed False, and records
    without a hash (logged before hashes existed) never flag."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    assert main(["track", str(posting_path), "--profile", str(profile_path),
                 "--company", "Acme", "--role", "Backend Dev"]) == 0
    capsys.readouterr()
    assert main(["applications", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)
    assert entries[0]["posting_changed"] is False


def test_applications_no_flag_for_non_string_posting_or_hash(tmp_path, monkeypatch, capsys):
    # A hand-edited posting path that isn't text (a number in the log)
    # raised TypeError inside _read_posting and crashed applications
    # --json; a non-string stored hash compared unequal to every computed
    # hash and flagged every record as changed. Both now report False,
    # like a missing file or a missing hash.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps([
            {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
             "score": 67, "status": "applied", "posting": 12345,
             "posting_sha256": "deadbeef"},
            {"date": "2026-10-11", "company": "Globex", "role": "SDE",
             "score": 82, "status": "interview", "posting": "postings/x.txt",
             "posting_sha256": 12345},
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["applications", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)
    assert entries[0]["posting_changed"] is False
    assert entries[1]["posting_changed"] is False


def test_applications_log_is_a_directory_is_friendly_error(tmp_path, monkeypatch, capsys):
    """A directory sitting at the applications log path used to surface
    as a raw "[Errno 21] Is a directory" message."""
    from applymap import cli as cli_mod

    log_dir = tmp_path / "applications.json"
    log_dir.mkdir()
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log_dir)
    assert main(["applications"]) == 1
    err = capsys.readouterr().err
    assert "Cannot read applications log" in err
    assert "Fix or remove the file" in err


def test_applications_changed_filter_lists_only_changed(tmp_path, monkeypatch, capsys):
    """--changed narrows the list to applications whose posting was
    edited after tracking, in text and --json output."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, first = _write_profile_and_posting(tmp_path)
    second = tmp_path / "other.txt"
    second.write_text("Frontend developer: React, TypeScript, CSS.", encoding="utf-8")
    base = ["--profile", str(profile_path)]
    assert main(["track", str(first)] + base + ["--company", "Acme", "--role", "Backend Dev"]) == 0
    assert main(["track", str(second)] + base + ["--company", "Globex", "--role", "SDE"]) == 0
    capsys.readouterr()
    first.write_text(
        "Backend developer: Python, SQL, Kubernetes, and Go required.",
        encoding="utf-8",
    )
    assert main(["applications", "--changed"]) == 0
    out = capsys.readouterr().out
    assert "Acme" in out
    assert "Globex" not in out
    assert main(["applications", "--changed", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)
    assert len(entries) == 1
    assert entries[0]["company"] == "Acme"
    assert entries[0]["posting_changed"] is True


def test_applications_changed_filter_empty_message(tmp_path, monkeypatch, capsys):
    """--changed with no changed postings says so instead of listing
    everything or printing the generic empty-log message."""
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    assert main(["track", str(posting_path), "--profile", str(profile_path),
                 "--company", "Acme", "--role", "Backend Dev"]) == 0
    capsys.readouterr()
    assert main(["applications", "--changed"]) == 0
    assert "No applications with a changed posting" in capsys.readouterr().out


def test_export_includes_posting_changed(tmp_path, monkeypatch, capsys):
    """Export keeps the changed-posting flag: a CSV column and a JSON
    field, so a spreadsheet shows which stored scores may be stale."""
    import csv
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, first = _write_profile_and_posting(tmp_path)
    second = tmp_path / "other.txt"
    second.write_text("Frontend developer: React, TypeScript, CSS.", encoding="utf-8")
    base = ["--profile", str(profile_path)]
    assert main(["track", str(first)] + base + ["--company", "Acme", "--role", "Backend Dev"]) == 0
    assert main(["track", str(second)] + base + ["--company", "Globex", "--role", "SDE"]) == 0
    capsys.readouterr()
    first.write_text(
        "Backend developer: Python, SQL, Kubernetes, and Go required.",
        encoding="utf-8",
    )
    out = tmp_path / "apps.csv"
    assert main(["export", "--csv", str(out)]) == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert rows[0][-1] == "posting_changed"
    changed = {r[1]: r[-1] for r in rows[1:]}
    assert changed == {"Acme": "true", "Globex": "false"}
    out_json = tmp_path / "apps.json"
    assert main(["export", "--output", str(out_json), "--format", "json"]) == 0
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert {d["company"]: d["posting_changed"] for d in data} == {
        "Acme": True, "Globex": False,
    }


def test_followup_marks_posting_changed(tmp_path, monkeypatch, capsys):
    """A stale application whose posting was edited since tracking is
    flagged in followup: the fit score it was logged with may be stale,
    so the nudge should say so. Text and --json both carry it."""
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, first = _write_profile_and_posting(tmp_path)
    second = tmp_path / "other.txt"
    second.write_text("Frontend developer: React, TypeScript, CSS.", encoding="utf-8")
    base = ["--profile", str(profile_path), "--date", "2026-10-01"]
    assert main(["track", str(first)] + base + ["--company", "Acme", "--role", "Backend Dev"]) == 0
    assert main(["track", str(second)] + base + ["--company", "Globex", "--role", "SDE"]) == 0
    capsys.readouterr()
    first.write_text(
        "Backend developer: Python, SQL, Kubernetes, and Go required.",
        encoding="utf-8",
    )
    assert main(["followup"]) == 0
    out = capsys.readouterr().out
    acme_line = [l for l in out.splitlines() if "Acme" in l][0]
    globex_line = [l for l in out.splitlines() if "Globex" in l][0]
    assert "posting changed" in acme_line
    assert "posting changed" not in globex_line
    assert main(["followup", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {d["company"]: d["posting_changed"] for d in data} == {
        "Acme": True, "Globex": False,
    }


def test_update_status_stamps_updated_date(tmp_path, monkeypatch):
    import datetime
    import json

    log = _seed_applications_log(tmp_path, monkeypatch)
    rc = main(["update-status", "--company", "Acme", "--role", "Backend Dev",
               "--status", "interview"])
    assert rc == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    acme = [e for e in entries if e["company"] == "Acme"][0]
    assert acme["updated"] == datetime.date.today().isoformat()


def test_followup_waits_from_last_status_change(tmp_path, monkeypatch, capsys):
    import datetime
    import json
    from applymap import cli as cli_mod

    today = datetime.date.today()
    logged = (today - datetime.timedelta(days=45)).isoformat()
    moved = (today - datetime.timedelta(days=3)).isoformat()
    stale_since_move = (today - datetime.timedelta(days=35)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                # Moved to interview 3 days ago: the wait restarts there,
                # even though the application itself is 45 days old.
                {"date": logged, "updated": moved, "company": "MovedCo",
                 "role": "Dev", "score": 80, "status": "interview"},
                # Moved 35 days ago: still stale, but the wait is 35 days,
                # not 45.
                {"date": logged, "updated": stale_since_move,
                 "company": "StaleMoveCo", "role": "Dev", "score": 75,
                 "status": "interview"},
                # No updated field (logged before stamping existed): the
                # track date still decides.
                {"date": logged, "company": "OldCo", "role": "Dev",
                 "score": 70, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["followup"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "MovedCo" not in out
    assert "StaleMoveCo" in out
    assert " 35d" in out
    assert "OldCo" in out
    assert " 45d" in out


def test_stats_reports_most_missing_skills(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
                 "score": 67, "status": "applied",
                 "missing_skills": ["kubernetes", "graphql"]},
                {"date": "2026-10-12", "company": "Globex", "role": "SDE",
                 "score": 82, "status": "interview",
                 "missing_skills": ["kubernetes", "terraform"]},
                {"date": "2026-10-14", "company": "Initech", "role": "SDE",
                 "score": 55, "status": "applied",
                 "missing_skills": ["graphql", "terraform", "kubernetes"]},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["stats"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Most often missing:" in out
    # kubernetes is missing from all three; graphql and terraform from two.
    assert "kubernetes: missing from 3 application(s)" in out
    assert "graphql: missing from 2 application(s)" in out
    assert "terraform: missing from 2 application(s)" in out
    assert out.index("kubernetes") < out.index("graphql")


def test_stats_json_reports_most_missing_skills(tmp_path, monkeypatch, capsys):
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
                 "score": 67, "status": "applied",
                 "missing_skills": ["kubernetes", "graphql"]},
                {"date": "2026-10-12", "company": "Globex", "role": "SDE",
                 "score": 82, "status": "interview",
                 "missing_skills": ["kubernetes"]},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["stats", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["most_missing_skills"] == [
        {"skill": "kubernetes", "count": 2},
        {"skill": "graphql", "count": 1},
    ]


def test_stats_ignores_empty_string_missing_skills(tmp_path, monkeypatch, capsys):
    # A hand-edited missing_skills of "" used to count as one missing
    # skill named "" in the most-missing list; it is no skills at all.
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
                 "score": 67, "status": "applied", "missing_skills": ""},
                {"date": "2026-10-12", "company": "Globex", "role": "SDE",
                 "score": 82, "status": "interview",
                 "missing_skills": ["kubernetes"]},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["stats", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["most_missing_skills"] == [
        {"skill": "kubernetes", "count": 1},
    ]


def test_init_profile_template_has_no_exact_ticket_count(tmp_path):
    # The shipped template is public-facing; it should describe the
    # experience the way examples/profile.example.yaml does, without an
    # exact personal count in it.
    out = tmp_path / "profile.yaml"
    rc = main(["init-profile", "--path", str(out)])
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    assert "2,579" not in text
    assert "thousands of support tickets" in text


def test_export_string_skill_list_is_one_skill_not_characters(tmp_path, monkeypatch):
    # A hand-edited log with a bare string where a skill list belongs
    # used to shred into characters in the CSV ("p; y; t; ..."); it is
    # one skill.
    import csv
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
              "score": 67, "status": "applied",
              "matched_skills": "python", "missing_skills": "kubernetes"}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    out = tmp_path / "apps.csv"
    assert main(["export", "--csv", str(out)]) == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert rows[1][5] == "python"
    assert rows[1][6] == "kubernetes"


def test_stats_string_skill_list_counts_as_one_skill(tmp_path, monkeypatch, capsys):
    # Same bare-string shape in stats: "kubernetes" must count once as a
    # missing skill, not as ten one-letter skills.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
              "score": 67, "status": "applied",
              "missing_skills": "kubernetes"}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "kubernetes: missing from 1 application(s)" in out
    assert "k: missing from" not in out


def _write_bool_score_log(tmp_path):
    # A hand-edited log where one record's score is the JSON boolean
    # true instead of a number (issue #66).
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-11-20", "company": "Acme", "role": "Backend Dev",
                 "posting": "p.txt", "score": True,
                 "matched_skills": ["python"], "missing_skills": [],
                 "notes": "", "status": "applied"},
                {"date": "2026-11-21", "company": "Beta", "role": "SDE",
                 "posting": "p2.txt", "score": 80,
                 "matched_skills": ["python"], "missing_skills": ["go"],
                 "notes": "", "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    return log


def test_stats_ignores_boolean_scores(tmp_path, monkeypatch, capsys):
    # True is an int to isinstance(), so the boolean score used to count
    # as 1 and drag the average from 80 down to 40.
    import json

    from applymap import cli as cli_mod

    log = _write_bool_score_log(tmp_path)
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "Average fit score: 80/100" in out
    assert "Best fit: Beta — SDE (80/100)" in out
    assert main(["stats", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["average_score"] == 80
    assert data["best_fit"]["company"] == "Beta"


def test_applications_shows_boolean_score_as_na(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    log = _write_bool_score_log(tmp_path)
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["applications"]) == 0
    out = capsys.readouterr().out
    assert "True/100" not in out
    assert "n/a  Acme — Backend Dev" in out
    assert "80/100  Beta — SDE" in out


def test_export_writes_blank_cell_for_boolean_score(tmp_path, monkeypatch):
    import csv

    from applymap import cli as cli_mod

    log = _write_bool_score_log(tmp_path)
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    out = tmp_path / "apps.csv"
    assert main(["export", "--csv", str(out)]) == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    # Newest first: Beta (80) then Acme (blank, not "True").
    assert rows[1][4] == "80"
    assert rows[2][4] == ""


def test_export_json_writes_null_for_boolean_score(tmp_path, monkeypatch):
    import json

    from applymap import cli as cli_mod

    log = _write_bool_score_log(tmp_path)
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    out = tmp_path / "apps.json"
    assert main(["export", "--csv", str(out), "--format", "json"]) == 0
    records = json.loads(out.read_text(encoding="utf-8"))
    # Newest first: Beta (80) then Acme (null, not true).
    assert records[0]["score"] == 80
    assert records[1]["score"] is None


def _write_mixed_case_status_log(tmp_path):
    # A hand-edited log where statuses were typed "Applied" and
    # " INTERVIEW " instead of the lowercase values track writes.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-01", "company": "Acme", "role": "Backend Dev",
                 "posting": "p.txt", "score": 70,
                 "matched_skills": ["python"], "missing_skills": [],
                 "notes": "", "status": "Applied"},
                {"date": "2026-10-05", "company": "Beta", "role": "SDE",
                 "posting": "p2.txt", "score": 80,
                 "matched_skills": ["python"], "missing_skills": [],
                 "notes": "", "status": " INTERVIEW "},
            ]
        ),
        encoding="utf-8",
    )
    return log


def test_stats_counts_mixed_case_statuses(tmp_path, monkeypatch, capsys):
    # "Applied" used to count as its own status, separate from
    # "applied", and the funnel missed it entirely.
    from applymap import cli as cli_mod

    log = _write_mixed_case_status_log(tmp_path)
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "applied: 1" in out
    assert "interview: 1" in out
    assert "Applied" not in out
    assert "1 applied, 1 reached interview" in out


def test_followup_flags_mixed_case_applied_status(tmp_path, monkeypatch, capsys):
    # A record with status "Applied" used to be skipped by followup, so
    # a stale application never got a nudge.
    from applymap import cli as cli_mod

    log = _write_mixed_case_status_log(tmp_path)
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["followup", "--days", "0"]) == 0
    out = capsys.readouterr().out
    assert "Acme — Backend Dev" in out
    assert "Beta — SDE" in out


def test_applications_status_filter_matches_mixed_case(tmp_path, monkeypatch, capsys):
    from applymap import cli as cli_mod

    log = _write_mixed_case_status_log(tmp_path)
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["applications", "--status", "applied"]) == 0
    out = capsys.readouterr().out
    assert "Acme — Backend Dev" in out
    assert "Beta — SDE" not in out


def test_check_profile_warns_on_duplicate_skill_spellings(tmp_path, capsys):
    # "k8s" and "kubernetes" match as the same skill, so listing both
    # is dead weight in the profile.
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h",
        skills=["k8s", "kubernetes", "python"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "k8s, kubernetes all match as 'kubernetes'" in out


def test_check_profile_no_duplicate_warning_without_aliases(tmp_path, capsys):
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h",
        skills=["kubernetes", "python"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "same skill under different names" not in out


def test_check_profile_warns_on_versioned_duplicate_skills(tmp_path, capsys):
    # "python3" and "python" match as the same skill, so listing both
    # is dead weight like the "k8s"/"kubernetes" case.
    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h",
        skills=["python3", "python"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "python3, python all match as 'python'" in out


def test_track_and_status_commands_tolerate_non_string_log_fields(tmp_path, monkeypatch, capsys):
    # A hand-edited log with a non-string posting (a bare number) used to
    # crash track in Path() and update-status/untrack --posting in the
    # same place; a non-string company crashed track in .strip(). The
    # record simply matches nothing now, so the commands run.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps([
            {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
             "score": 67, "status": "applied", "posting": 12345,
             "posting_sha256": "deadbeef"},
            {"date": "2026-10-11", "company": 123, "role": "SDE",
             "score": 82, "status": "interview", "posting": "postings/x.txt",
             "posting_sha256": "deadbeef"},
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    # --posting selectors against the non-string record report no match
    # instead of crashing.
    assert main(["update-status", "--company", "Acme", "--role", "Backend Dev",
                 "--status", "interview", "--posting", "posting.txt"]) == 1
    assert "No tracked application" in capsys.readouterr().out
    assert main(["untrack", "--company", "Acme", "--role", "Backend Dev",
                 "--posting", "posting.txt"]) == 1
    assert "No tracked application" in capsys.readouterr().out
    assert main(["track", str(posting_path), "--profile", str(profile_path),
                 "--company", "Acme", "--role", "Backend Dev"]) == 0
    # The numeric posting can't be the same file, so this is a new
    # application, not a duplicate of the hand-edited record.
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert len(entries) == 3


def test_stats_tolerates_non_string_status(tmp_path, monkeypatch, capsys):
    # A hand-edited status that isn't text (a list, a mapping) used to
    # crash stats: the status is a dict key and lists/dicts are
    # unhashable. It now counts as an unknown status.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps([
            {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
             "score": 67, "status": ["applied"], "posting": "a.txt"},
            {"date": "2026-10-11", "company": "Globex", "role": "SDE",
             "score": 82, "status": {"state": "applied"}, "posting": "b.txt"},
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "(unknown): 2" in out
    assert "Average fit score: 74/100" in out
    assert main(["stats", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["by_status"] == {"(unknown)": 2}
    assert data["average_score"] == 74


def test_check_profile_reports_non_string_field_name(tmp_path, capsys):
    # A bare `123:` line in hand-edited YAML parses as an int key, which
    # used to crash check-profile inside difflib's get_close_matches.
    # It is now reported as an unrecognized field like any other typo.
    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        "name: Test Dev\n"
        "headline: Software engineering student\n"
        "123: oops\n"
        "skills: [python]\n"
        "experience: [automated deployments]\n"
        "target_roles: [Backend Developer]\n",
        encoding="utf-8",
    )
    assert main(["check-profile", "--profile", str(profile_path)]) == 1
    out = capsys.readouterr().out
    assert "unrecognized profile field '123'" in out


def test_track_strips_whitespace_from_company_role_and_notes(tmp_path, monkeypatch):
    # Padded values typed on the command line used to stay padded in the
    # log forever, printing as a blank-looking company in `applications`
    # and a trailing dash for a whitespace-only note.
    import json
    from applymap import cli as cli_mod

    monkeypatch.setattr(cli_mod, "TRACKING_PATH", tmp_path / "applications.json")
    profile_path, posting_path = _write_profile_and_posting(tmp_path)
    rc = main(["track", str(posting_path), "--profile", str(profile_path),
               "--company", "  Acme  ", "--role", "  Backend Dev ",
               "--notes", "   "])
    assert rc == 0
    record = json.loads((tmp_path / "applications.json").read_text(encoding="utf-8"))[0]
    assert record["company"] == "Acme"
    assert record["role"] == "Backend Dev"
    assert record["notes"] == ""


def test_export_writes_blank_cells_for_non_string_text_fields(tmp_path, monkeypatch):
    # A hand-edited log with a list or mapping where a text field
    # belongs used to land in the spreadsheet as the literal repr
    # ("['Acme']", "{'y': 2026}"); the cells are blank now, like a
    # missing field, and the valid columns are untouched.
    import csv
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": {"y": 2026}, "company": ["Acme"], "role": "Backend Dev",
              "score": 67, "status": "applied", "posting": {"path": "p.txt"},
              "notes": ["call", "Dana"]}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    out = tmp_path / "apps.csv"
    assert main(["export", "--csv", str(out)]) == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert rows[1][0] == ""   # date
    assert rows[1][1] == ""   # company
    assert rows[1][2] == "Backend Dev"
    assert rows[1][7] == ""   # posting
    assert rows[1][8] == ""   # notes


def test_applications_text_hides_non_string_text_fields(tmp_path, monkeypatch, capsys):
    # Export already blanks these (see the test above); the plain text
    # listing used to print the Python repr instead ("['Acme']",
    # "{'title': 'Dev'}", "['call', 'Dana']"), so a hand-edited log
    # leaked its raw shape into the report. Non-string fields read as
    # unknown now, like a missing field, and valid fields are untouched.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": {"y": 2026}, "company": ["Acme"],
              "role": {"title": "Dev"}, "score": 80, "status": "applied",
              "posting": "/tmp/no-such-posting.txt",
              "notes": ["call", "Dana"]}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["applications"]) == 0
    out = capsys.readouterr().out
    assert "{'y': 2026}" not in out
    assert "['Acme']" not in out
    assert "{'title': 'Dev'}" not in out
    assert "['call', 'Dana']" not in out
    assert "(unknown company)" in out
    assert "(unknown role)" in out


def test_followup_text_hides_non_string_company_and_role(tmp_path, monkeypatch, capsys):
    # The applications listing blanks these (see the test above); the
    # followup listing still printed the Python repr instead
    # ("['Acme']", "{'title': 'Dev'}"), so a hand-edited log leaked
    # its raw shape into the nudge list. Non-string fields read as
    # unknown now, like a missing field. The date stays a real date
    # string: only records with a parseable date are listed at all.
    import datetime
    import json

    from applymap import cli as cli_mod

    today = datetime.date.today()
    old = (today - datetime.timedelta(days=45)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": old, "company": ["Acme"],
              "role": {"title": "Dev"}, "score": 80, "status": "applied",
              "posting": "/tmp/no-such-posting.txt"}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["followup"]) == 0
    out = capsys.readouterr().out
    assert "['Acme']" not in out
    assert "{'title': 'Dev'}" not in out
    assert "(unknown company)" in out
    assert "(unknown role)" in out


def test_followup_text_blanks_non_string_date(tmp_path, monkeypatch, capsys):
    # The followup listing blanked a non-string company and role, but
    # the "(logged ...)" date still printed raw. A record whose track
    # date is a mapping still lists when its `updated` date parses, so
    # the line printed the dict repr. The date reads as unknown now,
    # like the applications listing does for a missing date.
    import datetime
    import json

    from applymap import cli as cli_mod

    today = datetime.date.today()
    old = (today - datetime.timedelta(days=45)).isoformat()
    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": {"y": 2026}, "updated": old, "company": "StaleCo",
              "role": "Dev", "score": 80, "status": "applied"}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["followup"]) == 0
    out = capsys.readouterr().out
    assert "{'y': 2026}" not in out
    assert "(logged ?)" in out


def test_pyproject_dev_extra_matches_readme():
    # The README tells contributors `pip install -e ".[dev]"`; the
    # extra has to exist, or that install silently skips pytest.
    # Plain text match, not tomllib: CI still runs Python 3.10.
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    section = re.search(
        r"\[project\.optional-dependencies\](.*?)(?:\n\[|\Z)", text, re.S
    )
    assert section is not None, "no [project.optional-dependencies] in pyproject.toml"
    assert re.search(r"^dev\s*=\s*\[.*pytest", section.group(1), re.S | re.M), (
        "no dev extra listing pytest in pyproject.toml"
    )


def test_check_profile_reads_the_file_once(tmp_path, monkeypatch, capsys):
    # check-profile used to load the profile twice (load_profile, then
    # load_raw_profile for the typo check): if the file changed between
    # the reads, the warnings could disagree with the profile scored.
    # It now reads once and normalizes from that single read.
    from applymap import profile as profile_mod

    profile_path = _write_sparse_profile(
        tmp_path, name="T", headline="h", skills=["python"],
        experience=["x"], target_roles=["Backend Dev"],
    )
    reads = []
    real_load_raw = profile_mod.load_raw_profile

    def counting_load_raw(path):
        reads.append(path)
        return real_load_raw(path)

    def load_profile_must_not_run(path):
        raise AssertionError("check-profile must not call load_profile")

    monkeypatch.setattr(profile_mod, "load_raw_profile", counting_load_raw)
    monkeypatch.setattr(profile_mod, "load_profile", load_profile_must_not_run)
    rc = main(["check-profile", "--profile", str(profile_path)])
    assert rc == 0
    assert len(reads) == 1
    assert "Profile looks good." in capsys.readouterr().out


def test_numeric_flags_reject_underscore_digits(capsys):
    # int("1_0") is 10 in Python, so --min-score 1_0 used to be
    # accepted as 10 instead of the typo it almost certainly is.
    import pytest

    for argv in (
        ["rank", "posting.txt", "--min-score", "1_0"],
        ["rank", "posting.txt", "--limit", "1_0"],
        ["followup", "--days", "3_0"],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main(argv)
        assert excinfo.value.code == 2
    assert "is not an integer" in capsys.readouterr().err


def test_unique_labels_skip_a_literal_suffixed_stem():
    # A posting actually named "a (2).txt" used to collide with the
    # "(2)" suffix given to the second a.txt, so two ranking rows
    # carried the same label.
    from applymap import cli as cli_mod

    labeled = cli_mod._unique_labels(
        [("a.txt", "x"), ("other/a.txt", "y"), ("a (2).txt", "z")]
    )
    assert [label for label, _ in labeled] == ["a", "a (2)", "a (2) (2)"]
    labeled = cli_mod._unique_labels(
        [("a (2).txt", "z"), ("a.txt", "x"), ("other/a.txt", "y")]
    )
    assert [label for label, _ in labeled] == ["a (2)", "a", "a (3)"]


def test_csv_exports_neutralize_spreadsheet_formula_cells(
    tmp_path, monkeypatch
):
    # A company/role/notes cell starting with =, +, -, or @ runs as a
    # formula when the CSV is opened in a spreadsheet (issue #94).
    # Both CSV writers prefix such cells with a single quote; plain
    # text and numbers are left alone.
    import csv
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [{"date": "2026-10-10", "company": "=2+2", "role": "+SUM(A1:A2)",
              "score": 67, "status": "applied", "posting": "-2+2",
              "notes": " @cmd", "matched_skills": ["python"],
              "missing_skills": ["kubernetes"]}]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    out = tmp_path / "apps.csv"
    assert main(["export", "--csv", str(out)]) == 0
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert rows[1][1] == "'=2+2"
    assert rows[1][2] == "'+SUM(A1:A2)"
    assert rows[1][3] == "applied"
    assert rows[1][4] == "67"
    assert rows[1][7] == "'-2+2"
    assert rows[1][8] == "' @cmd"

    rank_out = tmp_path / "rank.csv"
    cli_mod._write_rank_csv(
        str(rank_out),
        [{"label": "=2+2", "score": 50, "matched": ["python"],
          "required": ["python", "kubernetes"], "depth": 3,
          "missing": ["kubernetes"]}],
    )
    rows = list(csv.reader(rank_out.read_text(encoding="utf-8").splitlines()))
    assert rows[1][0] == "'=2+2"
    assert rows[1][5] == "python"


def test_stats_blank_and_cased_missing_skills_count_once(
    tmp_path, monkeypatch, capsys
):
    # Blank entries inside missing_skills used to count as missing
    # skills named "" / "  " (only the bare-"" shape was handled), and
    # "Python" vs "python" counted as two different skills.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-10-10", "company": "Acme", "role": "Backend Dev",
                 "score": 67, "status": "applied",
                 "missing_skills": ["Python", "", "  "]},
                {"date": "2026-10-12", "company": "Globex", "role": "SDE",
                 "score": 82, "status": "interview",
                 "missing_skills": ["python", " kubernetes "]},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["stats", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["most_missing_skills"] == [
        {"skill": "python", "count": 2},
        {"skill": "kubernetes", "count": 1},
    ]


def test_applications_unparseable_dates_sort_last(tmp_path, monkeypatch, capsys):
    # A hand-edited date that isn't a date ("unknown") used to sort
    # ahead of every real date, because the listing sorted the raw
    # strings newest-first and "unknown" beats "2026-..." as text.
    # Undated records belong at the bottom, not the top.
    import json

    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "unknown", "company": "Undated Co",
                 "role": "Backend Dev", "score": 50, "status": "applied"},
                {"date": "2026-10-10", "company": "Older Co",
                 "role": "Backend Dev", "score": 67, "status": "applied"},
                {"date": "2026-12-01", "company": "Newer Co",
                 "role": "Backend Dev", "score": 82, "status": "applied"},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    assert main(["applications", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [row["company"] for row in data] == [
        "Newer Co", "Older Co", "Undated Co",
    ]


def test_stats_most_missing_merges_alias_spellings(tmp_path, monkeypatch, capsys):
    # Most-missing folded case but not aliases, so a hand-edited log
    # with "k8s" in one record and "kubernetes" in another reported
    # two skills missing once each instead of one skill missing
    # twice — the study-next list understated exactly the skills
    # postings spell more than one way. Versioned spellings
    # ("python3") split from the bare skill the same way.
    import json
    from applymap import cli as cli_mod

    log = tmp_path / "applications.json"
    log.write_text(
        json.dumps(
            [
                {"date": "2026-12-18", "company": "Acme", "role": "SDE",
                 "score": 50, "status": "applied",
                 "missing_skills": ["k8s", "JS", "python3"]},
                {"date": "2026-12-19", "company": "Globex", "role": "SDE",
                 "score": 60, "status": "applied",
                 "missing_skills": ["kubernetes", "javascript", "python"]},
                # Both spellings in one record are still one missing
                # skill for that application, not two.
                {"date": "2026-12-20", "company": "Initech", "role": "SDE",
                 "score": 70, "status": "applied",
                 "missing_skills": ["k8s", "kubernetes", "cobol"]},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_mod, "TRACKING_PATH", log)
    rc = main(["stats", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["most_missing_skills"] == [
        {"skill": "kubernetes", "count": 3},
        {"skill": "javascript", "count": 2},
        {"skill": "python", "count": 2},
        {"skill": "cobol", "count": 1},
    ]
