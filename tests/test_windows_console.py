"""Local checks for the Windows configuration dashboard.

The dashboard must not duplicate upstream logic, must not write keys to disk,
and must refuse config fields that upstream treats as safety-sensitive.
"""

import importlib.util
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("freefall_console", ROOT / "tools" / "freefall_console.py")
assert _spec and _spec.loader
console = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(console)


def test_keys_are_injected_into_children_not_written_to_disk(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    state = console.State()
    state.keys["OPENAI_API_KEY"] = "session-only-value"
    env = state.child_env()
    assert env["OPENAI_API_KEY"] == "session-only-value"
    assert str(SRC_PATH) in env["PYTHONPATH"]
    assert not (tmp_path / "Freefall").exists()


SRC_PATH = ROOT / "src"


def test_toml_serialization():
    assert console.toml_value(True) == "true"
    assert console.toml_value(3) == "3"
    assert console.toml_value("openrouter:x") == '"openrouter:x"'
    assert console.toml_value(["a", "b"]) == '["a", "b"]'
    assert console.toml_value({"nested": 1}) is None


def test_save_config_whitelist_and_backup(monkeypatch, tmp_path):
    target = tmp_path / "Freefall" / "config.toml"
    monkeypatch.setattr(console, "user_config_path", lambda: target)
    ok, detail = console.save_config({"provider": "openrouter:x", "fps": 6, "openai_api_key": "SECRET"})
    assert ok and detail == str(target)
    text = target.read_text(encoding="utf-8")
    assert 'provider = "openrouter:x"' in text
    assert "fps = 6" in text
    assert "SECRET" not in text

    ok, detail = console.save_config({"confirmations": False})
    assert not ok and "no editable fields" in detail

    console.save_config({"decider": "local"})
    assert target.with_suffix(".toml.bak").is_file()
    assert 'decider = "local"' in target.read_text(encoding="utf-8")


def test_save_config_rejects_wrong_types(monkeypatch, tmp_path):
    monkeypatch.setattr(console, "user_config_path", lambda: tmp_path / "config.toml")
    ok, detail = console.save_config({"max_turns": "six"})
    assert not ok and "wrong type" in detail


def test_refused_private_apps_match_upstream():
    assert "windowsterminal" in console.REFUSED_PRIVATE
    assert "applicationframehost" in console.REFUSED_PRIVATE
    assert "notepad" not in console.REFUSED_PRIVATE


def test_http_overview_and_csrf(monkeypatch, tmp_path):
    """Level 2: the local server answers and refuses unauthenticated writes."""
    monkeypatch.setattr(console, "user_config_path", lambda: tmp_path / "config.toml")
    server = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(base + "/api/overview", timeout=5) as resp:
            overview = json.loads(resp.read())
        assert overview["csrf"] and "config_path" in overview
        assert overview["picks"]["models"]

        req = urllib.request.Request(
            base + "/api/key",
            data=json.dumps({"vendor": "openai", "value": "x"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req, timeout=5)
        assert exc.value.code == 403

        req.add_header("X-CSRF-Token", overview["csrf"])
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert json.loads(resp.read())["ok"]
        assert console.STATE.keys.get("OPENAI_API_KEY") == "x"
        console.STATE.keys.pop("OPENAI_API_KEY", None)

        with urllib.request.urlopen(base + "/", timeout=5) as resp:
            assert b"Freefall Console" in resp.read()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_update_toml_preserves_tables_and_comments(tmp_path):
    original = (
        "# keep me\n"
        'provider = "openai:gpt-6-luna"\n'
        "\n[keys]\n"
        'openai = "MY_ENV"\n'
        "\n[base_urls]\n"
        'ollama = "http://localhost:11434/v1"\n'
    )
    target = tmp_path / "config.toml"
    target.write_text(original, encoding="utf-8")
    ok, _ = console.save_config({"provider": "openrouter:x"}, target)
    assert ok
    text = target.read_text(encoding="utf-8")
    assert "# keep me" in text
    assert '[keys]' in text and 'openai = "MY_ENV"' in text
    assert '[base_urls]' in text
    assert 'provider = "openrouter:x"' in text


def test_validate_editable_rejects_unsafe_and_malformed():
    cleaned, err = console.validate_editable({"confirmations": False, "provider": "openai:gpt-6-luna"})
    assert not err and "confirmations" not in cleaned
    assert "vendor:model" in console.validate_editable({"provider": "bad"})[1]
    assert "wrong type" in console.validate_editable({"max_turns": True})[1]
    assert "between" in console.validate_editable({"fps": 999})[1]
    assert not console.validate_editable({"decider": "local"})[1]


def _server(tmp_path, monkeypatch):
    monkeypatch.setattr(console, "user_config_path", lambda: tmp_path / "config.toml")
    server = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}", thread


def _req(url: str, body=None, csrf: str | None = None, extra: dict | None = None):
    headers = dict(extra or {})
    if csrf:
        headers["X-CSRF-Token"] = csrf
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def test_http_rejects_untrusted_host_and_origin(tmp_path, monkeypatch):
    server, base, thread = _server(tmp_path, monkeypatch)
    try:
        _, raw, _ = _req(base + "/api/overview")
        csrf = json.loads(raw)["csrf"]
        code, _, _ = _req(base + "/api/overview", extra={"Host": "evil.example:8767"})
        assert code == 403
        code, _, _ = _req(base + "/api/key", {"vendor": "openai", "value": "x"}, csrf,
                          {"Origin": "https://evil.example"})
        assert code == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_run_validation_and_csp(tmp_path, monkeypatch):
    server, base, thread = _server(tmp_path, monkeypatch)
    try:
        _, raw, _ = _req(base + "/api/overview")
        csrf = json.loads(raw)["csrf"]
        for payload in (
            {"text": ""},
            {"text": "x" * 2001, "mode": "dry-run"},
            {"text": "hi", "mode": "root"},
            {"text": "hi", "mode": "dry-run", "private": "WindowsTerminal.exe"},
            {"text": "hi", "mode": "dry-run", "private": "bad;cmd"},
        ):
            code, _, _ = _req(base + "/api/run", payload, csrf)
            assert code == 400
        code, raw, headers = _req(base + "/console/app.js")
        assert code == 200 and b"renderModels" in raw
        assert "script-src 'self'" in headers.get("Content-Security-Policy", "")
        code, raw, _ = _req(base + "/api/diagnostics")
        assert code == 200 and "audit" in json.loads(raw)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
