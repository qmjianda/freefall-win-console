"""Standard-library smoke test for the Windows console.

Runs without pytest and without any third-party dependency, so it can be
checked on a clean Windows machine (the console's own requirement).

    PYTHONPATH=src python tools/smoke_test.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from freefall import config  # noqa: E402

spec = importlib.util.spec_from_file_location("freefall_console", ROOT / "tools" / "freefall_console.py")
assert spec and spec.loader
console = importlib.util.module_from_spec(spec)
spec.loader.exec_module(console)

passed: list[str] = []


def check(name: str, condition: bool) -> None:
    if not condition:
        raise AssertionError(name)
    passed.append(name)
    print(f"PASS  {name}")


def get(url: str) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=45) as resp:
        return resp.status, resp.read()


def post(url: str, body: dict, csrf: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if csrf:
        headers["X-CSRF-Token"] = csrf
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return {"http_error": exc.code}


def request_raw(url: str, body: dict | None = None, csrf: str | None = None,
                extra_headers: dict | None = None, json_body: bool = True) -> tuple[int, Any, dict]:
    headers = {}
    if csrf:
        headers["X-CSRF-Token"] = csrf
    if body is not None:
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method="POST" if body is not None else "GET",
    )
    def decode(raw: bytes) -> Any:
        if not json_body:
            return raw.decode("utf-8", "replace")
        return json.loads(raw.decode("utf-8", "replace") or "{}")

    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.status, decode(resp.read()), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, decode(exc.read()), dict(exc.headers)


def main() -> int:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        check(
            "Windows config path is first",
            config.CONFIG_PATHS[0] == Path(appdata) / "Freefall" / "config.toml",
        )
    check("legacy config path kept", Path.home() / ".config" / "freefall" / "config.toml" in config.CONFIG_PATHS)
    check("CWD config stays last", config.CONFIG_PATHS[-1] == config.CWD_CONFIG)

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "Freefall" / "config.toml"
        console.user_config_path = lambda: target  # type: ignore[assignment]
        ok, detail = console.save_config(
            {"provider": "openrouter:anthropic/claude-haiku-5.5", "fps": 6, "openai_api_key": "SECRET"}
        )
        body = target.read_text(encoding="utf-8")
        check("config written to temp path", ok and detail == str(target))
        check(
            "whitelisted fields written",
            'provider = "openrouter:anthropic/claude-haiku-5.5"' in body and "fps = 6" in body,
        )
        check("key never written to config", "SECRET" not in body)
        ok2, _ = console.save_config({"confirmations": False})
        check("safety field refused", not ok2)
        console.save_config({"decider": "local"})
        check("previous config backed up", target.with_suffix(".toml.bak").is_file())

        console.user_config_path = lambda: Path(tmp) / "fresh.toml"  # type: ignore[assignment]
        server = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            status, raw = get(base + "/api/overview")
            overview = json.loads(raw)
            check("overview responds", status == 200 and bool(overview.get("csrf")))
            check("built-in model picks visible", bool(overview["picks"]["models"]))
            status, page = get(base + "/")
            check("dashboard served", status == 200 and b"Freefall Console" in page)

            denied = post(base + "/api/key", {"vendor": "openai", "value": "x"})
            check("write without CSRF refused", denied.get("http_error") == 403)
            accepted = post(base + "/api/key", {"vendor": "openai", "value": "x"}, overview["csrf"])
            check("key accepted into memory", accepted.get("ok") is True)
            check("key injected into child env", console.STATE.child_env().get("OPENAI_API_KEY") == "x")
            console.STATE.keys.pop("OPENAI_API_KEY", None)

            status, raw = get(base + "/api/models?vendor=openrouter")
            models = json.loads(raw)
            check(
                "model endpoint degrades offline",
                status == 200 and bool(models.get("models")) and bool(models.get("source")),
            )
            status, raw = get(base + "/api/apps")
            check("app list endpoint responds", status == 200 and "apps" in json.loads(raw))

            # Config fidelity: tables and comments must survive an edit.
            rich = (
                "# user comment\n"
                'provider = "openai:gpt-6-luna"\n'
                'fps = 4.0\n'
                "\n[keys]\n"
                'openai = "MY_OPENAI_KEY"\n'
                "\n[base_urls]\n"
                'ollama = "http://localhost:11434/v1"\n'
            )
            rich_path = Path(tmp) / "rich.toml"
            rich_path.write_text(rich, encoding="utf-8")
            console.save_config({"provider": "openrouter:x", "fps": 6}, rich_path)
            after = rich_path.read_text(encoding="utf-8")
            check("TOML tables preserved", '[keys]' in after and 'openai = "MY_OPENAI_KEY"' in after
                  and '[base_urls]' in after)
            check("comments preserved", "# user comment" in after)
            check("edited value updated", 'provider = "openrouter:x"' in after and "fps = 6" in after)

            cleaned, err = console.validate_editable({"confirmations": False, "provider": "openai:gpt-6-luna"})
            check("safety fields rejected by validator", not err and "confirmations" not in cleaned)
            _, err = console.validate_editable({"provider": "no-colon"})
            check("model spec format validated", "vendor:model" in err)
            _, err = console.validate_editable({"max_turns": True})
            check("bool not accepted as int", "wrong type" in err)
            _, err = console.validate_editable({"fps": 999})
            check("numeric bounds enforced", "between" in err)

            code, data, _ = request_raw(base + "/api/overview", extra_headers={"Host": "evil.example:8767"})
            check("untrusted Host refused", code == 403 and "error" in data)
            code, data, _ = request_raw(
                base + "/api/key", {"vendor": "openai", "value": "x"}, overview["csrf"],
                {"Origin": "https://evil.example"},
            )
            check("cross-origin write refused", code == 403 and "error" in data)
            code, script, headers = request_raw(base + "/console/app.js", json_body=False)
            csp = headers.get("Content-Security-Policy", "")
            check(
                "external JS served with CSP",
                code == 200 and "script-src 'self'" in csp and "renderModels" in script,
            )

            for bad in (
                {"text": "", "mode": "dry-run"},
                {"text": "x" * 2001, "mode": "dry-run"},
                {"text": "hi", "mode": "root"},
                {"text": "hi", "mode": "dry-run", "private": "WindowsTerminal.exe"},
                {"text": "hi", "mode": "dry-run", "private": "bad;rm -rf"},
            ):
                code, data, _ = request_raw(base + "/api/run", bad, overview["csrf"])
                check(f"bad run payload rejected ({list(bad.keys())})", code == 400 and "error" in data)

            code, data, _ = request_raw(base + "/api/diagnostics")
            check("diagnostics responds with audit", code == 200 and isinstance(data.get("audit"), list)
                  and "deps" in data and "runs" in data)
            code, data, _ = request_raw(base + "/api/key", {"vendor": "openai", "value": ""}, overview["csrf"])
            check("empty key rejected", code == 400 and "error" in data)

            # Beginner 3-step wizard endpoints
            code, qs, _ = request_raw(base + "/api/quickstart")
            check("quickstart plans listed", code == 200 and len(qs.get("plans", [])) >= 6
                  and any(p.get("badge") == "推荐" for p in qs["plans"]))
            code, applied, _ = request_raw(
                base + "/api/quickstart/apply",
                {"plan": "demo", "start_brain": False},
                overview["csrf"],
            )
            demo_cfg = (Path(tmp) / "fresh.toml").read_text(encoding="utf-8")
            check("demo plan applies", code == 200 and applied.get("ok") and "fake:demo" in demo_cfg)
            code, applied, _ = request_raw(
                base + "/api/quickstart/apply",
                {"plan": "openrouter", "key": "sk-session-only", "start_brain": False},
                overview["csrf"],
            )
            check("recommended plan applies", code == 200 and applied.get("ok") and applied.get("key_in_memory"))
            check("wizard key stays in memory", console.STATE.keys.get("OPENROUTER_API_KEY") == "sk-session-only"
                  and "sk-session-only" not in (Path(tmp) / "fresh.toml").read_text(encoding="utf-8"))
            console.STATE.keys.pop("OPENROUTER_API_KEY", None)
            code, _, _ = request_raw(base + "/api/quickstart/apply", {"plan": "unknown"}, overview["csrf"])
            check("unknown plan rejected", code == 400)

            # Redesigned UI + custom endpoint / subscription support
            code, page, _ = request_raw(base + "/", json_body=False)
            check("new design tokens and custom fields served",
                  code == 200 and "--primary:" in page and "wizardBaseUrl" in page
                  and "wizardModel" in page and "view-health" in page)
            check("key env fallback includes custom vendors",
                  all(v in console._key_envs() for v in ("deepseek", "openai-compatible", "openai")))

            table_path = Path(tmp) / "tables.toml"
            table_path.write_text(rich, encoding="utf-8")
            ok_tbl, _ = console.save_base_urls(
                {"openai": "https://opencode.ai/zen/v1", "ollama": None}, table_path
            )
            tbl = table_path.read_text(encoding="utf-8")
            check("base_urls table update preserves comments and other tables",
                  ok_tbl and "# user comment" in tbl and "[keys]" in tbl
                  and 'openai = "MY_OPENAI_KEY"' in tbl
                  and 'openai = "https://opencode.ai/zen/v1"' in tbl and "ollama =" not in tbl)

            code, qs, _ = request_raw(base + "/api/quickstart")
            plan_ids = {p["id"] for p in qs.get("plans", [])}
            check("DeepSeek, OpenCode and custom plans offered",
                  code == 200 and {"deepseek", "opencode", "custom"} <= plan_ids
                  and "defaults" in qs.get("base_urls", {}))

            code, sess, _ = request_raw(
                base + "/api/session/setup",
                {"vendor": "deepseek", "key": "sk-deepseek-demo", "base_url": "https://api.deepseek.com/v1"},
                overview["csrf"],
            )
            check("session setup keeps key and endpoint in memory only",
                  code == 200 and console.STATE.keys.get("DEEPSEEK_API_KEY") == "sk-deepseek-demo"
                  and console.STATE.child_env().get("FREEFALL_DEEPSEEK_BASE_URL") == "https://api.deepseek.com/v1")

            code, bad_url, _ = request_raw(
                base + "/api/session/setup",
                {"vendor": "openai-compatible", "base_url": "http://evil.example/v1"},
                overview["csrf"],
            )
            check("cleartext remote endpoint rejected", code == 400 and "https" in bad_url.get("error", ""))
            code, bad_url, _ = request_raw(
                base + "/api/base-url",
                {"vendor": "openai-compatible", "url": "https://user:pass@example.com/v1"},
                overview["csrf"],
            )
            check("credentials in URL rejected", code == 400 and "账号" in bad_url.get("error", ""))
            code, bad_url, _ = request_raw(
                base + "/api/quickstart/apply",
                {"plan": "custom", "base_url": "https://gateway.example.com/v1", "model": ""},
                overview["csrf"],
            )
            check("custom plan requires model ID", code == 400 and "模型 ID" in bad_url.get("error", ""))

            code, applied, _ = request_raw(
                base + "/api/quickstart/apply",
                {"plan": "custom", "key": "sk-custom-only", "base_url": "https://gateway.example.com/v1",
                 "model": "my-vision-model", "start_brain": False},
                overview["csrf"],
            )
            cfg_txt = (Path(tmp) / "fresh.toml").read_text(encoding="utf-8")
            custom_cfg = __import__("tomllib").loads(cfg_txt)
            check("custom plan applies URL and model",
                  code == 200 and applied.get("provider") == "openai-compatible:my-vision-model"
                  and custom_cfg.get("base_urls", {}).get("openai-compatible") == "https://gateway.example.com/v1")
            check("custom key never written to config",
                  console.STATE.keys.get("OPENAI_COMPATIBLE_API_KEY") == "sk-custom-only"
                  and "sk-custom-only" not in cfg_txt)

            code, applied, _ = request_raw(
                base + "/api/quickstart/apply",
                {"plan": "opencode", "key": "sk-opencode", "base_url": "https://opencode.ai/zen/v1",
                 "model": "gpt-5.5", "start_brain": False},
                overview["csrf"],
            )
            cfg_txt = (Path(tmp) / "fresh.toml").read_text(encoding="utf-8")
            check("OpenCode plan applies Zen endpoint",
                  code == 200 and applied.get("provider") == "openai:gpt-5.5"
                  and 'openai = "https://opencode.ai/zen/v1"' in cfg_txt)

            code, reset, _ = request_raw(
                base + "/api/base-url", {"vendor": "openai", "reset": True}, overview["csrf"]
            )
            check("endpoint reset restores upstream default",
                  code == 200 and reset.get("effective") == "https://api.openai.com/v1"
                  and 'openai = "https://opencode.ai/zen/v1"'
                  not in (Path(tmp) / "fresh.toml").read_text(encoding="utf-8"))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    print(f"\n{len(passed)} checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
