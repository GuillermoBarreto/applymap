import json
from unittest import mock

from applymap import llm


class _FakeResponse:
    def __init__(self, body):
        self._body = body

    def read(self):
        return json.dumps(self._body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _api_body(text):
    return {"choices": [{"message": {"content": text}}]}


def test_is_configured_false_without_key(monkeypatch):
    monkeypatch.delenv("APPLYMAP_API_KEY", raising=False)
    assert llm.is_configured() is False


def test_chat_requires_key(monkeypatch):
    monkeypatch.delenv("APPLYMAP_API_KEY", raising=False)
    try:
        llm.chat("system", "user")
    except RuntimeError as exc:
        assert "APPLYMAP_API_KEY" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_config_strips_model_whitespace(monkeypatch):
    # A pasted APPLYMAP_MODEL with surrounding whitespace used to reach
    # the API verbatim and 404 as an unknown model; the key and base URL
    # are already stripped (issue #46).
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setenv("APPLYMAP_MODEL", "  gpt-4o-mini  ")
    assert llm._config()["model"] == "gpt-4o-mini"
    monkeypatch.setenv("APPLYMAP_MODEL", "   ")
    assert llm._config()["model"] == "gpt-4o-mini"


def test_config_blank_base_url_falls_back_to_default(monkeypatch):
    # A whitespace-only APPLYMAP_API_BASE used to slip through as "" and
    # send requests to the relative URL "/chat/completions"; the model
    # already fell back to its default on a blank value, the base URL
    # did not.
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setenv("APPLYMAP_API_BASE", "   ")
    assert llm._config()["base_url"] == "https://api.openai.com/v1"
    monkeypatch.delenv("APPLYMAP_API_BASE")
    assert llm._config()["base_url"] == "https://api.openai.com/v1"


def test_chat_returns_assistant_text(monkeypatch):
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setenv("APPLYMAP_API_BASE", "https://example.invalid/v1")
    with mock.patch(
        "urllib.request.urlopen", return_value=_FakeResponse(_api_body("hello there"))
    ) as fake:
        result = llm.chat("be helpful", "hi")
    assert result == "hello there"
    sent_req = fake.call_args[0][0]
    assert sent_req.full_url == "https://example.invalid/v1/chat/completions"
    assert sent_req.headers["Authorization"] == f"Bearer {llm._config()['api_key']}"
    assert llm._config()["api_key"] == "test-key"


def test_chat_rejects_malformed_response(monkeypatch):
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    with mock.patch(
        "urllib.request.urlopen", return_value=_FakeResponse({"nope": True})
    ):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "Unexpected API response" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_draft_cover_letter_never_invents(monkeypatch):
    """The prompt sent to the model must forbid inventing experience."""
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    captured = {}

    def fake_chat(system, user, **kwargs):
        captured["system"] = system
        captured["user"] = user
        return "letter"

    monkeypatch.setattr(llm, "chat", fake_chat)
    profile = {"name": "Sam", "headline": "student", "skills": ["python"], "experience": []}
    llm.draft_cover_letter(profile, "python job", "Acme", "Dev")
    assert "Never invent" in captured["system"]
    # The profile's real skill must reach the model so the letter is grounded.
    assert "python" in captured["user"]


def test_chat_network_failure_raises_runtime_error(monkeypatch):
    import urllib.error

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    with mock.patch(
        "urllib.request.urlopen",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "API request failed" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_chat_http_error_raises_runtime_error(monkeypatch):
    import io
    import urllib.error

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    err = urllib.error.HTTPError(
        url="https://example.invalid/v1/chat/completions",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=io.BytesIO(b"{}"),
    )
    with mock.patch("urllib.request.urlopen", side_effect=err):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "401" in str(exc)
            assert "APPLYMAP_API_KEY" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_chat_timeout_raises_runtime_error(monkeypatch):
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    with mock.patch(
        "urllib.request.urlopen",
        side_effect=TimeoutError("timed out"),
    ):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "API request failed" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_chat_non_json_response_raises_runtime_error(monkeypatch):
    """A 200 with an HTML body used to dump a JSONDecodeError traceback (issue #26)."""
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")

    class _RawResponse:
        def read(self):
            return b"<html>not an api response</html>"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with mock.patch(
        "urllib.request.urlopen", return_value=_RawResponse()
    ):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "not valid JSON" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_chat_null_content_raises_runtime_error(monkeypatch):
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    with mock.patch(
        "urllib.request.urlopen",
        return_value=_FakeResponse({"choices": [{"message": {"content": None}}]}),
    ):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "Unexpected API response" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_chat_non_string_content_raises_runtime_error(monkeypatch):
    # A list (or other non-string) content used to crash on .strip() with
    # an AttributeError instead of the "Unexpected API response" error.
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    with mock.patch(
        "urllib.request.urlopen",
        return_value=_FakeResponse({"choices": [{"message": {"content": ["not", "a", "string"]}}]}),
    ):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "Unexpected API response" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_config_strips_whitespace_from_key_and_base(monkeypatch):
    # A pasted key or base URL with surrounding spaces used to be sent
    # verbatim (issue #46): the request URL came out malformed.
    monkeypatch.setenv("APPLYMAP_API_KEY", "  test-key  ")
    monkeypatch.setenv("APPLYMAP_API_BASE", "  https://example.invalid/v1/  ")
    with mock.patch(
        "urllib.request.urlopen", return_value=_FakeResponse(_api_body("hi"))
    ) as fake:
        llm.chat("be helpful", "hi")
    sent_req = fake.call_args[0][0]
    assert sent_req.full_url == "https://example.invalid/v1/chat/completions"
    assert sent_req.headers["Authorization"] == f"Bearer {llm._config()['api_key']}"
    assert llm._config()["api_key"] == "test-key"


def test_whitespace_only_key_counts_as_missing(monkeypatch):
    monkeypatch.setenv("APPLYMAP_API_KEY", "   ")
    assert llm.is_configured() is False


def test_chat_non_utf8_response_raises_friendly_error(monkeypatch):
    """A 200 with a non-UTF-8 body must not escape as a raw traceback (#48)."""
    import pytest

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")

    class _RawResponse:
        def read(self):
            return b"\xff\xfe not utf-8"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with mock.patch("urllib.request.urlopen", return_value=_RawResponse()):
        with pytest.raises(RuntimeError, match="not valid UTF-8"):
            llm.chat("system", "user")


def test_chat_http_error_includes_server_detail(monkeypatch):
    """The 401 message should carry what the server actually said, so a
    bad key and an exhausted quota don't look identical."""
    import io
    import urllib.error

    import pytest

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    err = urllib.error.HTTPError(
        url="https://example.invalid/v1/chat/completions",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=io.BytesIO(b'{"error": {"message": "Incorrect API key provided"}}'),
    )
    with mock.patch("urllib.request.urlopen", side_effect=err):
        with pytest.raises(RuntimeError) as excinfo:
            llm.chat("system", "user")
    assert "Incorrect API key provided" in str(excinfo.value)
    assert "401" in str(excinfo.value)


def test_chat_http_error_body_read_is_capped(monkeypatch):
    # A misconfigured endpoint can answer an error with a huge body; only
    # the first bytes are read, and the raised message stays short.
    import io
    import urllib.error

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    body = b'{"error": "x"}' + b"y" * 100000
    err = urllib.error.HTTPError(
        url="https://example.invalid/v1/chat/completions",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=io.BytesIO(body),
    )
    with mock.patch("urllib.request.urlopen", side_effect=err):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert len(str(exc)) < 1000
            assert "401" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")
    assert err.fp.tell() <= 512


def test_chat_malformed_response_error_is_capped(monkeypatch):
    # A misconfigured endpoint can answer with a huge body; the error
    # should name the shape problem, not dump the whole payload.
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    with mock.patch(
        "urllib.request.urlopen", return_value=_FakeResponse({"nope": "y" * 5000})
    ):
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "Unexpected API response" in str(exc)
            assert len(str(exc)) < 600
        else:
            raise AssertionError("expected RuntimeError")


def _http_error(code, msg, retry_after=None):
    import io
    import urllib.error

    hdrs = {"Retry-After": retry_after} if retry_after is not None else {}
    return urllib.error.HTTPError(
        url="https://example.invalid/v1/chat/completions",
        code=code,
        msg=msg,
        hdrs=hdrs,
        fp=io.BytesIO(b"{}"),
    )


def test_chat_retries_once_on_429_then_succeeds(monkeypatch):
    """A momentary rate limit should not waste the command (issue #57)."""
    import time

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setattr(time, "sleep", lambda s: None)
    err = _http_error(429, "Too Many Requests", retry_after="0")
    with mock.patch(
        "urllib.request.urlopen",
        side_effect=[err, _FakeResponse(_api_body("after retry"))],
    ) as fake:
        assert llm.chat("be helpful", "hi") == "after retry"
    assert fake.call_count == 2


def test_chat_retries_once_on_503_then_succeeds(monkeypatch):
    import time

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setattr(time, "sleep", lambda s: None)
    err = _http_error(503, "Service Unavailable", retry_after="0")
    with mock.patch(
        "urllib.request.urlopen",
        side_effect=[err, _FakeResponse(_api_body("back up"))],
    ) as fake:
        assert llm.chat("be helpful", "hi") == "back up"
    assert fake.call_count == 2


def test_retry_delay_rejects_nan_retry_after():
    # Issue #71: float("nan") parses fine but survives min/max
    # unchanged, and time.sleep(nan) raises ValueError — so a
    # "Retry-After: nan" header used to crash the retry instead of
    # waiting the 1s fallback.
    err = _http_error(429, "Too Many Requests", retry_after="nan")
    assert llm._retry_delay_seconds(err) == 1.0
    assert llm._retry_delay_seconds(_http_error(
        429, "Too Many Requests", retry_after="inf")) == 1.0
    assert llm._retry_delay_seconds(_http_error(
        429, "Too Many Requests", retry_after="2.5")) == 2.5


def test_retry_delay_honors_http_date_retry_after():
    # Retry-After may be an HTTP-date instead of delay-seconds (RFC
    # 7231): a date header used to fall through to the 1s fallback,
    # retrying minutes before the server asked us to.
    import time
    from email.utils import formatdate

    soon = formatdate(time.time() + 5, usegmt=True)
    delay = llm._retry_delay_seconds(_http_error(
        429, "Too Many Requests", retry_after=soon))
    assert 4.0 <= delay <= 5.0
    far = formatdate(time.time() + 3600, usegmt=True)
    assert llm._retry_delay_seconds(_http_error(
        429, "Too Many Requests", retry_after=far)) == 10.0
    past = formatdate(time.time() - 60, usegmt=True)
    assert llm._retry_delay_seconds(_http_error(
        429, "Too Many Requests", retry_after=past)) == 0.0
    assert llm._retry_delay_seconds(_http_error(
        429, "Too Many Requests", retry_after="not a date")) == 1.0


def test_chat_retries_with_nan_retry_after(monkeypatch):
    """A NaN Retry-After falls back to the 1s wait; the retry still runs."""
    import time

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    sleeps = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))
    err = _http_error(429, "Too Many Requests", retry_after="nan")
    with mock.patch(
        "urllib.request.urlopen",
        side_effect=[err, _FakeResponse(_api_body("after retry"))],
    ) as fake:
        assert llm.chat("be helpful", "hi") == "after retry"
    assert fake.call_count == 2
    assert sleeps == [1.0]


def test_chat_still_fails_after_second_429(monkeypatch):
    """Only one retry: a persistent rate limit still surfaces as an error."""
    import time

    import pytest

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setattr(time, "sleep", lambda s: None)
    errs = [
        _http_error(429, "Too Many Requests", retry_after="0"),
        _http_error(429, "Too Many Requests", retry_after="0"),
    ]
    with mock.patch("urllib.request.urlopen", side_effect=errs) as fake:
        with pytest.raises(RuntimeError, match="429"):
            llm.chat("be helpful", "hi")
    assert fake.call_count == 2


def test_chat_does_not_retry_401(monkeypatch):
    """A bad key never gets better on retry — fail immediately (issue #57)."""
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    err = _http_error(401, "Unauthorized")
    with mock.patch("urllib.request.urlopen", side_effect=err) as fake:
        try:
            llm.chat("system", "user")
        except RuntimeError as exc:
            assert "401" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")
    assert fake.call_count == 1


def test_chat_rejects_max_tokens_below_one_before_key_check(monkeypatch):
    """A 0 or negative max_tokens used to sail through to the API, which
    rejects it with a confusing provider error. Fail fast instead — and
    before the key check, so no key is needed to learn the argument is bad."""
    import pytest

    monkeypatch.delenv("APPLYMAP_API_KEY", raising=False)
    with pytest.raises(ValueError, match="max_tokens"):
        llm.chat("system", "user", max_tokens=0)
    with pytest.raises(ValueError, match="max_tokens"):
        llm.chat("system", "user", max_tokens=-5)


def test_chat_sends_max_tokens(monkeypatch):
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    with mock.patch(
        "urllib.request.urlopen", return_value=_FakeResponse(_api_body("ok"))
    ) as fake:
        assert llm.chat("be helpful", "hi", max_tokens=1) == "ok"
    sent = json.loads(fake.call_args[0][0].data.decode("utf-8"))
    assert sent["max_tokens"] == 1


def test_draft_cover_letter_truncates_posting_at_word_boundary(monkeypatch):
    """A posting whose 4000-char mark falls mid-word used to reach the
    model cut in half ("...senior develop"); the prompt now ends at the
    last whole word."""
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    captured = {}

    def fake_chat(system, user, **kwargs):
        captured["user"] = user
        return "letter"

    monkeypatch.setattr(llm, "chat", fake_chat)
    profile = {"name": "Sam", "headline": "student", "skills": ["python"], "experience": []}
    # 571 runs of "python " are 3997 chars; "developer" starts at 3997,
    # so the 4000-char mark lands inside it and the cut must fall back
    # to the space before it.
    posting = "python " * 571 + "developer and more"
    assert len(posting) > 4000
    llm.draft_cover_letter(profile, posting, "Acme", "Dev")
    sent_posting = captured["user"].split("Job posting for Dev at Acme:\n", 1)[1]
    assert sent_posting.endswith("python")
    assert "develop" not in sent_posting
    assert len(sent_posting) < 4000
    # A short posting still reaches the model whole.
    llm.draft_cover_letter(profile, "python job", "Acme", "Dev")
    assert captured["user"].endswith("python job")


def test_draft_cover_letter_truncation_falls_back_to_hard_cut(monkeypatch):
    """One 5000-char word has no boundary to cut at: the hard cut stands."""
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    captured = {}

    def fake_chat(system, user, **kwargs):
        captured["user"] = user
        return "letter"

    monkeypatch.setattr(llm, "chat", fake_chat)
    profile = {"name": "Sam", "headline": "student", "skills": ["python"], "experience": []}
    llm.draft_cover_letter(profile, "x" * 5000, "Acme", "Dev")
    sent_posting = captured["user"].split("Job posting for Dev at Acme:\n", 1)[1]
    assert sent_posting == "x" * 4000


def test_chat_rejects_base_url_without_http_scheme(monkeypatch):
    # APPLYMAP_API_BASE=api.openai.com/v1 (no scheme, an easy paste slip)
    # used to escape as a raw ValueError: unknown url type. A file://
    # base was worse: urlopen happily tried to open a local path with
    # the API key in the headers. Both are config errors, so say so.
    import pytest

    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    for bad in ("api.openai.com/v1", "file:///tmp", "https:///v1"):
        monkeypatch.setenv("APPLYMAP_API_BASE", bad)
        with mock.patch("urllib.request.urlopen") as fake:
            with pytest.raises(RuntimeError, match="APPLYMAP_API_BASE"):
                llm.chat("system", "user")
        fake.assert_not_called()


def test_chat_base_url_query_string_stays_after_the_path(monkeypatch):
    # A base pasted with a query string (Azure-style ?api-version=...)
    # used to get the path glued on after it, sending the request to
    # /v1?api-version=1/chat/completions. The path belongs before the
    # query; a fragment is not sent to a server at all.
    monkeypatch.setenv("APPLYMAP_API_KEY", "test-key")
    monkeypatch.setenv(
        "APPLYMAP_API_BASE", "https://example.com/v1?api-version=2024-01#notes"
    )
    with mock.patch("urllib.request.urlopen") as fake:
        fake.return_value.__enter__.return_value = _FakeResponse(_api_body("hi"))
        assert llm.chat("system", "user") == "hi"
    request = fake.call_args[0][0]
    assert request.full_url == (
        "https://example.com/v1/chat/completions?api-version=2024-01"
    )


def test_chat_rejects_non_integer_max_tokens_before_key_check(monkeypatch):
    # Only "< 1" was checked: True and 1.5 sailed into the payload,
    # and a string or None died on the comparison with a raw TypeError
    # instead of the friendly ValueError 0/negative gets.
    import pytest

    monkeypatch.delenv("APPLYMAP_API_KEY", raising=False)
    for bad in (True, 1.5, "800", None):
        with pytest.raises(ValueError, match="max_tokens"):
            llm.chat("system", "user", max_tokens=bad)
