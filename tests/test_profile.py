import pytest
import yaml

from applymap import profile as profile_mod


def test_normalize_lowercases_and_dedupes_skills():
    data = {"skills": ["Python", "python", " React "], "name": "Test"}
    norm = profile_mod.normalize(data)
    assert norm["skills"] == ["python", "react"]


def test_normalize_defaults():
    norm = profile_mod.normalize({})
    assert norm["skills"] == []
    assert norm["experience"] == []
    assert norm["target_roles"] == []


def test_load_profile_reads_yaml(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text(
        yaml.safe_dump({"name": "Sam", "skills": ["python"], "experience": ["built x"]}),
        encoding="utf-8",
    )
    prof = profile_mod.load_profile(path)
    assert prof["name"] == "Sam"
    assert prof["skills"] == ["python"]


def test_load_profile_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        profile_mod.load_profile(tmp_path / "nope.yaml")


def test_normalize_coerces_non_string_skills():
    norm = profile_mod.normalize({"skills": ["Python", 123, None, "   ", ""]})
    assert norm["skills"] == ["python", "123"]


def test_load_profile_malformed_yaml_raises_friendly_error(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text("name: [unclosed\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not valid YAML"):
        profile_mod.load_profile(path)


def test_load_profile_rejects_non_mapping_yaml(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text("- just\n- a\n- list\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="must be a YAML mapping"):
        profile_mod.load_profile(path)


def test_normalize_coerces_bare_string_list_fields():
    from applymap.profile import normalize

    # A bare `skills: python` in YAML parses as a string, not a list —
    # normalize must not explode it into single characters.
    p = normalize({"skills": "Python", "experience": "did things"})
    assert p["skills"] == ["python"]
    assert p["experience"] == ["did things"]


def test_normalize_treats_null_fields_as_empty():
    # A bare `experience:` key in hand-edited YAML parses as None — it must
    # not become ["None"] (which would leak "- None" into cover letters).
    p = profile_mod.normalize({"skills": None, "experience": None,
                               "target_roles": None, "name": None})
    assert p["skills"] == []
    assert p["experience"] == []
    assert p["target_roles"] == []
    # The scalars get the same treatment: a bare `name:` must not leak
    # None into the cover letter, a numeric headline must become text,
    # and a padded location must be stripped.
    p = profile_mod.normalize({"name": None, "headline": 123,
                               "location": "  Chicago  "})
    assert p["name"] == ""
    assert p["headline"] == "123"
    assert p["location"] == "Chicago"


def test_normalize_still_wraps_bare_scalar_values():
    # Regression guard: the None fix must not break scalar wrapping.
    p = profile_mod.normalize({"skills": "Python", "experience": "did things"})
    assert p["skills"] == ["python"]
    assert p["experience"] == ["did things"]


def test_normalize_dedupes_experience_and_target_roles():
    p = profile_mod.normalize({"experience": ["built x", "built x", "led y"],
                               "target_roles": ["backend", "backend"]})
    assert p["experience"] == ["built x", "led y"]
    assert p["target_roles"] == ["backend"]


def test_load_profile_rejects_duplicate_keys(tmp_path):
    # Two `skills:` blocks in hand-edited YAML used to load fine with the
    # second silently winning, so half the skills vanished with no
    # warning. A repeated key is almost always a copy-paste slip: fail
    # loudly instead.
    path = tmp_path / "profile.yaml"
    path.write_text("name: Test\nskills: [python]\nskills: [sql]\n",
                    encoding="utf-8")
    with pytest.raises(RuntimeError, match="duplicate key 'skills'"):
        profile_mod.load_profile(path)


def test_load_profile_rejects_nested_duplicate_keys(tmp_path):
    # The duplicate check applies at every mapping level, not just the
    # top one.
    path = tmp_path / "profile.yaml"
    path.write_text("name: Test\nskills: [python]\n",
                    encoding="utf-8")
    # A duplicate inside a nested mapping is the same silent-drop bug.
    path.write_text(
        "name: Test\n"
        "skills: [python]\n"
        "extra:\n"
        "  a: 1\n"
        "  a: 2\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="duplicate key 'a'"):
        profile_mod.load_profile(path)


def test_normalize_drops_non_scalar_list_entries():
    # A mapping or sequence nested in a list field (a `- {a: b}` line in
    # hand-edited YAML) used to stringify into garbage like "{'a': 'b'}"
    # that matched nothing and leaked into reports and cover letters.
    # Only real scalars belong in these lists.
    p = profile_mod.normalize({
        "skills": ["python", {"a": "b"}, ["nested"], 123],
        "experience": ["built x", {"y": 1}],
        "target_roles": [["backend"]],
    })
    assert p["skills"] == ["python", "123"]
    assert p["experience"] == ["built x"]
    assert p["target_roles"] == []


def test_unknown_fields_reports_non_string_keys_as_text():
    # A bare `123:` line in hand-edited YAML parses as an int key; the
    # field name is reported as text instead of crashing the caller.
    assert profile_mod.unknown_fields({123: "oops", "skils": []}) == [
        "123", "skils",
    ]


def test_normalize_splits_comma_separated_skills_string():
    # Issue #75: a bare `skills: python, javascript` in YAML parses as
    # one string; it used to load as a single bogus skill that never
    # matched a posting, so analyze scored 0/100.
    p = profile_mod.normalize({"skills": "python, javascript"})
    assert p["skills"] == ["python", "javascript"]
    # The same slip inside a list entry is the same bug.
    p = profile_mod.normalize({"skills": ["python, javascript", "sql"]})
    assert p["skills"] == ["python", "javascript", "sql"]
    # Empty pieces and stray spaces are dropped, not kept as "" skills.
    p = profile_mod.normalize({"skills": "python,, javascript , "})
    assert p["skills"] == ["python", "javascript"]
    # Experience entries legitimately contain commas: only skills split.
    p = profile_mod.normalize({"experience": "built x, shipped y"})
    assert p["experience"] == ["built x, shipped y"]


def test_normalize_splits_semicolon_plus_and_slash_joined_skills():
    # The same slip as the comma case with other separators: "python;
    # javascript", "python+java", and "python/java" in a hand-edited
    # profile used to load as one bogus skill each, so analyze scored
    # 0/100 against a posting asking for either skill.
    p = profile_mod.normalize(
        {"skills": ["python; javascript", "python+java", "python/java"]}
    )
    assert p["skills"] == ["python", "javascript", "java"]
    # "c++" keeps its pluses, and "ci/cd" is one skill, not two.
    p = profile_mod.normalize({"skills": ["c++", "ci/cd"]})
    assert p["skills"] == ["c++", "ci/cd"]
    # And the split skills actually match now: this scored 0 before.
    from applymap import matcher

    p = profile_mod.normalize({"skills": ["python+java"]})
    assert matcher.match(p["skills"], ["python", "java"])["score"] == 100


def test_normalize_drops_non_scalar_text_fields():
    # A list or mapping where a text field belongs (a hand-edited
    # `name:` followed by a list, or a `headline:` mapping) used to
    # stringify into "['Guillermo', 'Barreto']" / "{'x': 1}" and leak
    # into cover letters as "Candidate: ['Guillermo', 'Barreto'] — ...".
    # Only real scalars belong in these fields; the rest is no value.
    p = profile_mod.normalize({"name": ["Guillermo", "Barreto"],
                               "headline": {"x": 1},
                               "location": ["Chicago", "IL"]})
    assert p["name"] == ""
    assert p["headline"] == ""
    assert p["location"] == ""
    # Real scalars still coerce to text, as before.
    p = profile_mod.normalize({"name": 123, "headline": "  Dev  "})
    assert p["name"] == "123"
    assert p["headline"] == "Dev"


def test_normalize_drops_non_finite_and_boolean_scalars():
    # A `.nan` or `.inf` in hand-edited YAML parses as a float, and an
    # unquoted `yes` parses as True; all three used to stringify into
    # "nan" / "inf" / "True" and leak into cover letters as a name or a
    # skill that never matches. They are no value at all.
    p = profile_mod.normalize({
        "name": float("nan"), "headline": float("inf"),
        "skills": [float("nan"), "python", True],
        "experience": [float("inf")], "target_roles": [True],
        "location": float("nan"),
    })
    assert p["name"] == ""
    assert p["headline"] == ""
    assert p["skills"] == ["python"]
    assert p["experience"] == []
    assert p["target_roles"] == []
    assert p["location"] == ""
    # Real scalars still coerce, as before.
    p = profile_mod.normalize({"name": 123, "skills": [123, 3.5]})
    assert p["name"] == "123"
    assert p["skills"] == ["123", "3.5"]


def test_load_profile_drops_nan_and_boolean_values_from_yaml(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text(
        "name: .nan\nskills: [.nan, python]\nheadline: yes\n",
        encoding="utf-8",
    )
    prof = profile_mod.load_profile(path)
    assert prof["name"] == ""
    assert prof["headline"] == ""
    assert prof["skills"] == ["python"]


def test_normalize_splits_and_joined_skills():
    # Same slip as the comma case (issue #75) in plain English: a bare
    # "python and java" in a hand-edited profile used to load as one
    # bogus skill that never matched a posting, so analyze scored 0/100.
    p = profile_mod.normalize({"skills": ["python and java"]})
    assert p["skills"] == ["python", "java"]
    # Case and extra spaces don't matter; a skill containing "and"
    # without spaces around it ("android") survives whole.
    p = profile_mod.normalize({"skills": ["Python  AND  Java", "android"]})
    assert p["skills"] == ["python", "java", "android"]
    # And the split skills actually match now: this scored 0 before.
    from applymap import matcher

    p = profile_mod.normalize({"skills": ["python and java"]})
    assert matcher.match(p["skills"], ["python", "java"])["score"] == 100


def test_load_profile_rejects_non_utf8_with_friendly_error(tmp_path):
    # A profile saved in a legacy encoding used to escape as a raw
    # UnicodeDecodeError traceback; _read_posting already turns the
    # same problem into a friendly message for posting files.
    path = tmp_path / "profile.yaml"
    path.write_bytes(b"name: Ren\xe9e\nskills: [python]\n")
    with pytest.raises(RuntimeError, match="not valid UTF-8"):
        profile_mod.load_profile(path)


def test_normalize_keeps_ci_cd_whole_next_to_other_separators():
    # "ci/cd" only survived as a lone entry: combined with "and" or
    # "+" the slash split ran first and shredded it into "ci" + "cd",
    # so the profile scored as missing ci/cd. "&" and "|" lists
    # ("Python & Java") never split at all.
    p = profile_mod.normalize(
        {"skills": ["python and ci/cd", "docker + ci/cd", "go & rust", "java|kotlin"]}
    )
    assert p["skills"] == ["python", "ci/cd", "docker", "go", "rust", "java", "kotlin"]
    from applymap import matcher

    assert matcher.match(p["skills"], ["ci/cd", "python"])["score"] == 100


def test_normalize_dedupes_experience_and_roles_ignoring_case():
    # De-dupe was exact-match only, so "Built X" / "built x" and
    # "SDE" / "sde" both survived and repeated in cover letters.
    # First spelling wins, like the exact-duplicate case.
    p = profile_mod.normalize(
        {
            "experience": ["Built X", "built x", "Shipped Y"],
            "target_roles": ["SDE", "sde", "Backend"],
        }
    )
    assert p["experience"] == ["Built X", "Shipped Y"]
    assert p["target_roles"] == ["SDE", "Backend"]
