"""Freefall Console for Windows — commercial-grade local configuration dashboard.

Makes Freefall's model configuration visible and editable without hand-editing
TOML or juggling environment variables.

Design constraints (see docs/2026-12-21-windows-adaptation.md):

* Standard library only. Starts on a clean Windows machine, including the
  bundled embeddable Python that has no pip.
* Reuses upstream surfaces instead of reimplementing them: ``models --json``,
  ``doctor``, ``replay`` and ``run`` are invoked through ``python -m freefall.cli``.
  The brain, the safety gate and the input backends are untouched.
* API keys are never written to disk. They live in this process's memory and are
  injected into child processes only (upstream's own contract).
* Loopback only with Host/Origin verification, CSRF token on every write,
  whitelisted config fields and child commands, bounded resources, and an
  in-memory audit trail that never records keys or task text.

Run:  python tools/freefall_console.py [--port 8767] [--no-browser] [--version]
"""

from __future__ import annotations

import argparse
import collections
import importlib.util
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import tomllib
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

VERSION = "1.2.0"
ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
INDEX = Path(__file__).resolve().parent / "console" / "index.html"

MAX_BODY = 65536
MAX_TEXT = 2000
MAX_KEY = 512
MAX_URL = 512
MAX_RUNS = 20
RUN_TTL_S = 600
TOP_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*=")
TABLE_KEY = re.compile(r"""^(?:"([^"]+)"|'([^']+)'|([A-Za-z0-9_-]+))\s*=""")
PRIVATE_NAME = re.compile(r"^[A-Za-z0-9_.\- ]{1,120}$")
SPECIAL_SPECS = frozenset({"local", "off", "whisper-local"})
MODEL_ID = re.compile(r"^[A-Za-z0-9_./:+\-]{1,160}$")

# Mirrors upstream freefall.config.DEFAULT_KEY_ENVS / DEFAULT_BASE_URLS so the
# console can manage keys and endpoints even before upstream deps are installed.
FALLBACK_KEY_ENVS: dict[str, list[str]] = {
    "openai": ["OPENAI_API_KEY"],
    "anthropic": ["ANTHROPIC_API_KEY", "CLAUDE_API_KEY"],
    "gemini": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
    "openrouter": ["OPENROUTER_API_KEY"],
    "deepseek": ["DEEPSEEK_API_KEY"],
    "vercel": ["AI_GATEWAY_API_KEY"],
    "openai-compatible": ["OPENAI_COMPATIBLE_API_KEY"],
    "ollama": ["OLLAMA_API_KEY"],
    "deepgram": ["DEEPGRAM_API_KEY"],
    "typesafe": ["TYPESAFE_API_KEY"],
    "dashscope": ["DASHSCOPE_API_KEY"],
    "dexter": ["FREEFALL_DEXTER_KEY"],
}
FALLBACK_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com",
    "vercel": "https://ai-gateway.vercel.sh/v1",
    "ollama": "http://localhost:11434/v1",
    "lmstudio": "http://localhost:1234/v1",
    "vllm": "http://localhost:8000/v1",
    "openai-compatible": "http://localhost:8000/v1",
    "whisper-local": "http://127.0.0.1:8178/v1",
}
BASE_URL_VENDORS = frozenset(
    {"openai", "openai-compatible", "deepseek", "anthropic", "gemini", "ollama", "lmstudio", "vllm"}
)

# Fields the dashboard is allowed to write. Safety-sensitive fields
# (confirmations, risk_check, codex_bin, base_urls, keys, ...) are deliberately
# absent: they stay under the control of upstream's config loader and launchers.
EDITABLE = (
    "provider",
    "decider",
    "stt",
    "stt_language",
    "stt_early",
    "live_provider",
    "grounder",
    "max_turns",
    "max_seconds",
    "fps",
    "max_edge",
    "jpeg_quality",
    "coordinate_space",
    "app_notes",
)
EDITABLE_TYPES: dict[str, tuple[type, ...]] = {
    "provider": (str,),
    "decider": (str,),
    "stt": (str,),
    "stt_language": (str,),
    "stt_early": (str,),
    "live_provider": (str,),
    "grounder": (str,),
    "max_turns": (int,),
    "max_seconds": (int, float),
    "fps": (int, float),
    "max_edge": (int,),
    "jpeg_quality": (int,),
    "coordinate_space": (str,),
    "app_notes": (bool,),
}
NUMERIC_LIMITS: dict[str, tuple[float, float]] = {
    "max_turns": (1, 100),
    "max_seconds": (1, 3600),
    "fps": (0.1, 30),
    "max_edge": (320, 4096),
    "jpeg_quality": (10, 100),
}
MODEL_FIELDS = frozenset({"provider", "decider", "stt", "live_provider", "grounder"})

# Mirrors the upstream Windows client's refusal list (clients/windows/src/winlist.rs).
REFUSED_PRIVATE = frozenset(
    {
        "applicationframehost",
        "windowsterminal",
        "explorer",
        "searchhost",
        "startmenuexperiencehost",
        "shellexperiencehost",
        "textinputhost",
    }
)
REQUIRED_DEPS = ("httpx", "pydantic", "starlette", "uvicorn", "websockets", "jsonschema")

# Beginner-friendly presets. Decider defaults to the offline "local" checker so
# a single provider key is enough to get started (matches upstream's
# --only-named-hosted behaviour on Windows).
QUICKSTART_PLANS = [
    {
        "id": "openrouter",
        "title": "最省事，一个密钥走天下",
        "badge": "推荐",
        "summary": "注册一次，就能用 Claude、Gemini、Llama 等几百个模型，不用挨家申请",
        "vendor": "openrouter",
        "key_env": "OPENROUTER_API_KEY",
        "signup": "https://openrouter.ai/keys",
        "provider": "openrouter:anthropic/claude-haiku-5.5",
        "decider": "local",
        "privacy": "屏幕画面与你的指令会发给所选模型；安全检查在本机完成",
        "cost": "按量计费，新账号通常有免费额度",
    },
    {
        "id": "openai",
        "title": "我已有 OpenAI 账号",
        "badge": "",
        "summary": "直接使用 ChatGPT/API 的官方模型，配置最少",
        "vendor": "openai",
        "key_env": "OPENAI_API_KEY",
        "signup": "https://platform.openai.com/api-keys",
        "provider": "openai:gpt-6-luna",
        "decider": "local",
        "privacy": "屏幕画面与你的指令会发给 OpenAI；安全检查在本机完成",
        "cost": "按量计费",
    },
    {
        "id": "anthropic",
        "title": "我已有 Anthropic 账号",
        "badge": "",
        "summary": "直接使用 Claude 官方模型",
        "vendor": "anthropic",
        "key_env": "ANTHROPIC_API_KEY",
        "signup": "https://console.anthropic.com/settings/keys",
        "provider": "anthropic:claude-haiku-5.5",
        "decider": "local",
        "privacy": "屏幕画面与你的指令会发给 Anthropic；安全检查在本机完成",
        "cost": "按量计费",
    },
    {
        "id": "gemini",
        "title": "我已有 Google Gemini 账号",
        "badge": "",
        "summary": "直接使用 Gemini 官方模型",
        "vendor": "gemini",
        "key_env": "GEMINI_API_KEY",
        "signup": "https://aistudio.google.com/apikey",
        "provider": "gemini:gemini-3.1-flash-lite",
        "decider": "local",
        "privacy": "屏幕画面与你的指令会发给 Google；安全检查在本机完成",
        "cost": "按量计费，通常有免费额度",
    },
    {
        "id": "deepseek",
        "title": "我已有 DeepSeek 订阅",
        "badge": "已支持",
        "summary": "用 DeepSeek 官方接口，原生视觉模型 deepseek-flash 可读取屏幕；不需要中转",
        "vendor": "deepseek",
        "key_env": "DEEPSEEK_API_KEY",
        "signup": "https://platform.deepseek.com/api_keys",
        "provider": "deepseek:deepseek-flash",
        "decider": "local",
        "privacy": "屏幕画面与指令会发给 DeepSeek；安全检查在本机完成",
        "cost": "按订阅/余额计费，deepseek-flash 支持读图",
        "custom_url": True,
        "model_input": True,
        "model_default": "deepseek-flash",
        "base_url_default": "https://api.deepseek.com",
        "base_url_optional": True,
        "protocol_note": "DeepSeek 走 /chat/completions。留空接口地址即使用官方默认 https://api.deepseek.com。",
    },
    {
        "id": "opencode",
        "title": "我已有 OpenCode 订阅（Zen / Inference）",
        "badge": "已支持",
        "summary": "用 OpenCode 网关的模型，支持 Zen 与 Inference 两种入口，填一个密钥即可",
        "vendor": "openai",
        "key_env": "OPENAI_API_KEY",
        "signup": "https://opencode.ai/docs/zen",
        "provider": "openai:gpt-5.5",
        "decider": "local",
        "privacy": "屏幕画面与指令会发给 OpenCode 网关（按所选模型转发到上游厂商）",
        "cost": "按 OpenCode 订阅或余额计费",
        "custom_url": True,
        "model_input": True,
        "model_default": "gpt-5.5",
        "base_url_default": "https://opencode.ai/zen/v1",
        "base_url_optional": False,
        "opencode_flavor": True,
        "protocol_note": (
            "OpenCode 的 GPT 系列走 /responses 接口，已自动匹配；若要用 /chat/completions 的开源模型，"
            "请选下方的「自定义 URL」方案。模型 ID 可在 OpenCode 控制台的模型目录里核对。"
        ),
    },
    {
        "id": "custom",
        "title": "自定义 URL + API Key（任意兼容服务）",
        "badge": "进阶",
        "summary": "自建 vLLM / LM Studio / 中转网关 / 其他订阅，填接口地址、模型 ID 和密钥",
        "vendor": "openai-compatible",
        "key_env": "OPENAI_COMPATIBLE_API_KEY",
        "signup": "",
        "provider": "openai-compatible:my-model",
        "decider": "local",
        "privacy": "画面与密钥会发给你填写的接口地址；非本机 http 地址会被拒绝，除非显式允许",
        "cost": "取决于你自己的服务或订阅",
        "custom_url": True,
        "model_input": True,
        "model_default": "",
        "base_url_default": "http://localhost:8000/v1",
        "base_url_optional": False,
        "protocol_note": (
            "需兼容 OpenAI /chat/completions 且支持图像输入与流式输出。接口地址写入配置文件，"
            "API Key 只保存在本会话内存，不落盘。"
        ),
    },
    {
        "id": "local",
        "title": "完全在本机运行，不联网、不花钱",
        "badge": "隐私优先",
        "summary": "需要本机已安装并启动 Ollama，画面不会离开你的电脑",
        "vendor": "ollama",
        "key_env": "",
        "signup": "https://ollama.com/download",
        "provider": "ollama:qwen2.5-vl:7b",
        "decider": "local",
        "privacy": "屏幕画面与指令只发给你本机的 Ollama 服务（127.0.0.1）",
        "cost": "免费，但需要有足够显存/内存",
    },
    {
        "id": "demo",
        "title": "先试试界面，不用注册、不用密钥",
        "badge": "零门槛",
        "summary": "内置演示模型，离线可用；只用于熟悉操作，不会真的操作电脑",
        "vendor": "",
        "key_env": "",
        "signup": "",
        "provider": "fake:demo",
        "decider": "local",
        "privacy": "完全离线，不发送任何画面或文字",
        "cost": "免费",
    },
]
PLAN_BY_ID = {p["id"]: p for p in QUICKSTART_PLANS}


def _key_envs() -> dict[str, list[str]]:
    """Upstream's vendor -> env-name map, with a local mirror as fallback.

    The console runs on a clean Windows Python that may not have upstream
    installed yet; key entry must still work (and upstream's own loader uses
    these exact variable names once dependencies are installed).
    """
    envs = {k: list(v) for k, v in FALLBACK_KEY_ENVS.items()}
    try:
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        from freefall.config import DEFAULT_KEY_ENVS

        for vendor, names in DEFAULT_KEY_ENVS.items():
            envs[vendor] = list(names)
    except Exception:  # pragma: no cover - stdlib-only fallback above
        pass
    return envs


def _base_urls() -> dict[str, str]:
    urls = dict(FALLBACK_BASE_URLS)
    try:
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        from freefall.config import DEFAULT_BASE_URLS

        urls.update(DEFAULT_BASE_URLS)
    except Exception:  # pragma: no cover
        pass
    return urls


def user_config_path() -> Path:
    """The user-level config file shown in the UI.

    On Windows this is %APPDATA%\\Freefall\\config.toml, read with the highest
    priority by the modified upstream loader. Never the CWD file: upstream
    refuses to let a checkout-side file pick a model or an endpoint.
    """
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(appdata) / "Freefall" / "config.toml"
    return Path.home() / ".config" / "freefall" / "config.toml"


def _sys_path() -> str:
    return os.pathsep.join([str(SRC), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)


def toml_value(value: Any) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        return "[" + ", ".join(json.dumps(v, ensure_ascii=False) for v in value) + "]"
    return None


def validate_editable(values: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Return (cleaned, error). Rejects wrong types, control chars and bad ranges."""
    cleaned: dict[str, Any] = {}
    for key, value in values.items():
        if key not in EDITABLE:
            continue
        if isinstance(value, bool) and bool not in EDITABLE_TYPES[key]:
            return {}, f"{key}: wrong type"
        if not isinstance(value, EDITABLE_TYPES[key]):
            return {}, f"{key}: wrong type"
        if isinstance(value, str):
            if any(ord(c) < 32 for c in value) or len(value) > 256:
                return {}, f"{key}: invalid characters or too long"
            if (
                key in MODEL_FIELDS
                and value not in SPECIAL_SPECS
                and (":" not in value or value.startswith(":") or value.endswith(":"))
            ):
                return {}, f"{key}: expected vendor:model (or local/off)"
            if key == "stt_language" and value and not re.fullmatch(r"[A-Za-z]{2,5}(?:-[A-Za-z0-9]{2,8})?", value):
                return {}, f"{key}: expected an ISO language code"
            if key in {"stt_early", "coordinate_space"} and value not in {
                "auto",
                "on",
                "off",
                "pixels",
                "norm1000",
            }:
                return {}, f"{key}: unknown value"
        if key in NUMERIC_LIMITS:
            low, high = NUMERIC_LIMITS[key]
            if not low <= value <= high:
                return {}, f"{key}: must be between {low:g} and {high:g}"
        cleaned[key] = value
    if not cleaned:
        return {}, "no editable fields"
    return cleaned, ""


def update_toml_text(text: str, values: dict[str, Any]) -> str:
    """Top-level line-level update that preserves tables, comments and formatting."""
    lines = text.splitlines()
    out: list[str] = []
    in_table = False
    seen: set[str] = set()
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            in_table = True
        elif not in_table:
            match = TOP_KEY.match(line)
            if match:
                key = match.group(1)
                if key in values and key not in seen:
                    out.append(f"{key} = {toml_value(values[key])}")
                    seen.add(key)
                    continue
        out.append(line)
    missing = {k: v for k, v in values.items() if k not in seen}
    if missing:
        insert_at = next((i for i, line in enumerate(out) if line.strip().startswith("[")), len(out))
        additions = [f"{k} = {toml_value(v)}" for k, v in missing.items()]
        if insert_at > 0 and out[insert_at - 1].strip() and not out[insert_at - 1].strip().startswith("#"):
            additions.insert(0, "")
        out[insert_at:insert_at] = additions
    result = "\n".join(out).strip("\n") + "\n"
    # Verify serialisation before any file is touched.
    parsed = tomllib.loads(result)
    for key, value in values.items():
        if parsed.get(key) != value:
            raise ValueError(f"round-trip mismatch for {key}")
    return result


def _is_loopback(host: str) -> bool:
    name = host.strip("[]").lower().rstrip(".")
    if name == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def validate_base_url(raw: str, allow_blank: bool = False) -> tuple[str, str]:
    """Return (clean_url, error). Mirrors upstream config.check_base_url."""
    url = str(raw).strip().rstrip("/")
    if not url:
        return ("", "") if allow_blank else ("接口地址不能为空")
    if len(url) > MAX_URL or any(ord(c) < 32 for c in url):
        return "", "接口地址包含非法字符或过长"
    try:
        parts = urlsplit(url)
        _ = parts.port
        host = parts.hostname
    except ValueError:
        return "", "接口地址不是有效的 URL"
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return "", "接口地址不能包含账号或密码"
    if parts.scheme not in ("http", "https") or not host:
        return "", "接口地址必须以 http:// 或 https:// 开头"
    cleartext_ok = os.environ.get("FREEFALL_ALLOW_CLEARTEXT_BASE_URL") == "1"
    if parts.scheme == "http" and not _is_loopback(host) and not cleartext_ok:
        return "", "非本机地址必须使用 https://，否则密钥和屏幕画面会明文传输"
    return url, ""


def validate_model_id(raw: str) -> tuple[str, str]:
    model = str(raw).strip()
    if not model or not MODEL_ID.fullmatch(model):
        return "", "模型 ID 只能包含字母、数字、下划线、点、斜杠、冒号、加号或连字符"
    return model, ""


def _toml_key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key, ensure_ascii=False)


def update_toml_table(text: str, section: str, values: dict[str, str | None]) -> str:
    """Line-level update of one TOML table, preserving comments and other tables."""
    lines = text.splitlines()
    header = f"[{section}]"
    start = next((i for i, line in enumerate(lines) if line.strip().split("#", 1)[0].strip() == header), None)
    end = len(lines)
    if start is not None:
        for i in range(start + 1, len(lines)):
            s = lines[i].strip()
            if s.startswith("["):
                end = i
                break
    body: list[str] = lines[start + 1 : end] if start is not None else []
    out: list[str] = []
    seen: set[str] = set()
    for line in body:
        match = TABLE_KEY.match(line.strip())
        if match:
            key = match.group(1) or match.group(2) or match.group(3)
            if key in values:
                seen.add(key)
                if values[key] is None:
                    continue
                out.append(f"{_toml_key(key)} = {toml_value(values[key])}")
                continue
        out.append(line)
    for key, value in values.items():
        if key not in seen and value is not None:
            if out and out[-1].strip() and not out[-1].strip().startswith("#"):
                out.append("")
            out.append(f"{_toml_key(key)} = {toml_value(value)}")
    if start is None:
        prefix = lines + ([""] if lines and lines[-1].strip() else [])
        result = "\n".join(prefix + [header, *out]).strip("\n") + "\n"
    else:
        result = "\n".join(lines[: start + 1] + out + lines[end:]).strip("\n") + "\n"
    parsed = tomllib.loads(result)
    original_section = tomllib.loads(text).get(section, {}) if text.strip() else {}
    expected = dict(original_section)
    for key, value in values.items():
        if value is None:
            expected.pop(key, None)
        else:
            expected[key] = value
    if parsed.get(section, {}) != expected:
        raise ValueError(f"round-trip mismatch for [{section}]")
    return result


def _write_config_text(new_text: str, target: Path) -> tuple[bool, str]:
    tmp = target.with_name(target.name + f".tmp.{os.getpid()}")
    with STATE.config_lock:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(new_text, encoding="utf-8")
            if target.is_file():
                shutil.copy2(target, target.with_suffix(".toml.bak"))
            os.replace(tmp, target)
        except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False, f"cannot save {target}: {exc}"
    return True, str(target)


def save_config(values: dict[str, Any], path: Path | None = None) -> tuple[bool, str]:
    """Atomically merge whitelisted fields, preserving a .bak of the previous file."""
    cleaned, error = validate_editable(values)
    if error:
        return False, error
    target = path or user_config_path()
    original = target.read_bytes().decode("utf-8-sig") if target.is_file() else ""
    try:
        new_text = update_toml_text(original, cleaned)
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        return False, f"cannot save {target}: {exc}"
    return _write_config_text(new_text, target)


def save_base_urls(values: dict[str, str | None], path: Path | None = None) -> tuple[bool, str]:
    """Atomically merge/remove entries in [base_urls]; None removes an override."""
    for vendor, url in values.items():
        if vendor not in BASE_URL_VENDORS:
            return False, f"unknown endpoint vendor: {vendor}"
        if url is not None:
            cleaned, error = validate_base_url(url)
            if error:
                return False, f"{vendor}: {error}"
            values[vendor] = cleaned
    target = path or user_config_path()
    original = target.read_bytes().decode("utf-8-sig") if target.is_file() else ""
    try:
        new_text = update_toml_table(original, "base_urls", values)
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        return False, f"cannot save {target}: {exc}"
    return _write_config_text(new_text, target)


def read_base_urls(path: Path | None = None) -> dict[str, str]:
    target = path or user_config_path()
    try:
        data = tomllib.loads(target.read_bytes().decode("utf-8-sig"))
        section = data.get("base_urls", {})
        return {k: v for k, v in section.items() if isinstance(v, str)} if isinstance(section, dict) else {}
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        return {}


class State:
    def __init__(self) -> None:
        self.csrf = secrets.token_urlsafe(24)
        self.keys: dict[str, str] = {}
        self.base_url_overrides: dict[str, str] = {}
        self.runs: dict[str, Run] = {}
        self.brain: subprocess.Popen[str] | None = None
        self.brain_log: collections.deque[str] = collections.deque(maxlen=400)
        self.audit: collections.deque[dict[str, Any]] = collections.deque(maxlen=200)
        self.brain_lock = threading.Lock()
        self.config_lock = threading.Lock()
        self.runs_lock = threading.Lock()

    def log_audit(self, method: str, path: str, status: int) -> None:
        # Never record headers, body, keys or task text.
        self.audit.append({"ts": round(time.time(), 1), "method": method, "path": path, "status": status})

    def child_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = _sys_path()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env.update(self.keys)
        env.update(self.base_url_overrides)
        if extra:
            env.update(extra)
        return env

    def cli(self, *args: str, timeout: float = 30.0) -> tuple[int, str]:
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "freefall.cli", *args],
                cwd=str(ROOT),
                env=self.child_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            return proc.returncode, (proc.stdout + proc.stderr).strip()
        except subprocess.TimeoutExpired:
            return 124, f"timed out after {timeout:g}s"
        except OSError as exc:
            return 127, str(exc)

    def dependencies(self) -> dict[str, Any]:
        missing = [name for name in REQUIRED_DEPS if importlib.util.find_spec(name) is None]
        venv_py = ROOT / ".venv" / "Scripts" / "python.exe"
        install = (
            f'"{venv_py}" -m pip install -e ".[dev]"'
            if venv_py.is_file()
            else 'python -m pip install -e ".[dev]"'
        )
        return {
            "ok": not missing,
            "missing": missing,
            "install_hint": install,
            "message": (
                "upstream dependencies ready"
                if not missing
                else "missing upstream dependencies: " + ", ".join(missing)
            ),
        }

    def key_status(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for vendor, names in _key_envs().items():
            chosen = next((n for n in names if self.keys.get(n)), None)
            present = bool(chosen) or any(os.environ.get(n) for n in names)
            out[vendor] = {"env": names[0], "set": present, "session_only": bool(chosen)}
        return out

    def config_summary(self) -> dict[str, Any]:
        try:
            from freefall.config import load_config

            cfg = load_config()
            values = {key: getattr(cfg, key, None) for key in EDITABLE}
            named = sorted(getattr(cfg, "named", ()))
        except Exception as exc:
            return {"error": str(exc), "values": {}, "named": [], "provider_note": ""}
        return {"values": values, "named": named, "provider_note": cfg.provider_note}

    def base_urls_summary(self) -> dict[str, Any]:
        defaults = _base_urls()
        configured = read_base_urls()
        effective = dict(defaults)
        effective.update(configured)
        return {
            "defaults": defaults,
            "configured": configured,
            "effective": effective,
            "vendors": sorted(BASE_URL_VENDORS),
        }

    def picks(self) -> dict[str, Any]:
        try:
            data = json.loads((SRC / "freefall" / "model_picks.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"models": [], "benchmark": "unavailable"}
        return {"models": data.get("models", []), "benchmark": data.get("benchmark", "unknown")}

    def brain_status(self) -> dict[str, Any]:
        alive = self.brain is not None and self.brain.poll() is None
        port_open = False
        with socket.socket() as sock:
            sock.settimeout(0.25)
            try:
                sock.connect(("127.0.0.1", 8765))
                port_open = True
            except OSError:
                pass
        return {
            "managed": alive,
            "port_open": port_open,
            "label": "running (started here)" if alive else ("port 8765 in use" if port_open else "stopped"),
        }

    def client_path(self) -> str:
        candidates = [
            ROOT / "bin" / "freefall-windows.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Freefall" / "bin" / "freefall-windows.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Freefall" / "bin" / "freefall-windows.exe",
        ]
        for p in candidates:
            if p.is_file():
                return str(p)
        return shutil.which("freefall-windows.exe") or shutil.which("freefall-windows") or ""

    def prune_runs(self) -> None:
        now = time.time()
        with self.runs_lock:
            expired = [k for k, r in self.runs.items() if r.done.is_set() and now - r.started > RUN_TTL_S]
            for key in expired:
                self.runs.pop(key, None)
            if len(self.runs) > MAX_RUNS:
                finished = sorted((r.started, k) for k, r in self.runs.items() if r.done.is_set())
                for _, key in finished[: len(self.runs) - MAX_RUNS]:
                    self.runs.pop(key, None)

    def run_history(self) -> list[dict[str, Any]]:
        self.prune_runs()
        with self.runs_lock:
            return [
                {
                    "id": r.id,
                    "started": r.started,
                    "done": r.done.is_set(),
                    "returncode": r.returncode,
                    "mode": r.mode,
                    "private": r.private,
                }
                for r in sorted(self.runs.values(), key=lambda x: x.started, reverse=True)
            ]

    def active_run(self) -> Run | None:
        with self.runs_lock:
            return next((r for r in self.runs.values() if not r.done.is_set()), None)

    def start_brain(self) -> tuple[bool, str]:
        with self.brain_lock:
            if self.brain is not None and self.brain.poll() is None:
                return True, "brain already started here"
            cmd = [sys.executable, "-m", "freefall.cli", "serve", "--port", "8765", "--only-named-hosted"]
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(ROOT),
                    env=self.child_env(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
            except OSError as exc:
                return False, str(exc)
            self.brain = proc
            self.brain_log.clear()

            def pump() -> None:
                assert proc.stdout is not None
                try:
                    for line in proc.stdout:
                        with STATE.brain_lock:
                            STATE.brain_log.append(line.rstrip("\r\n"))
                finally:
                    with STATE.brain_lock:
                        STATE.brain_log.append("— brain process exited —")

            threading.Thread(target=pump, daemon=True).start()
        return True, "brain starting on 127.0.0.1:8765"


class Run:
    """One child process with a bounded, thread-safe output buffer."""

    def __init__(self, cmd: list[str], env: dict[str, str], cwd: str, mode: str, private: str) -> None:
        self.id = secrets.token_hex(6)
        self.cmd = cmd
        self.mode = mode
        self.private = private
        self.started = time.time()
        self.lines: collections.deque[str] = collections.deque(maxlen=2000)
        self.done = threading.Event()
        self.returncode: int | None = None
        self.lock = threading.Lock()
        self.proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                with self.lock:
                    self.lines.append(line.rstrip("\r\n"))
        finally:
            self.returncode = self.proc.wait()
            self.done.set()

    def snapshot(self, after: int = 0) -> dict[str, Any]:
        with self.lock:
            lines = list(self.lines)
        return {
            "id": self.id,
            "started": self.started,
            "done": self.done.is_set(),
            "returncode": self.returncode,
            "lines": lines[after:],
            "next": len(lines),
        }


STATE = State()


def list_apps() -> list[dict[str, Any]]:
    if sys.platform != "win32":
        return []
    try:
        proc = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    apps: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) < 2 or not parts[0]:
            continue
        apps.setdefault(parts[0].strip('"'), parts[1])
    return [
        {"name": name, "pid": pid, "private_ok": name.lower().removesuffix(".exe") not in REFUSED_PRIVATE}
        for name, pid in sorted(apps.items(), key=lambda kv: kv[0].lower())
    ]


class Handler(BaseHTTPRequestHandler):
    server_version = f"FreefallConsole/{VERSION}"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[console] {self.address_string()} {fmt % args}")

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.send_header("Permissions-Policy", "microphone=(), camera=(), geolocation=()")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        STATE.log_audit(self.command, urlsplit(self.path).path, code)

    def _json(self, payload: Any, code: int = 200) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, message: str, code: int = 400) -> None:
        self._json({"error": message}, code)

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > MAX_BODY:
                return {}
            data = json.loads(self.rfile.read(length) or b"{}")
            return data if isinstance(data, dict) else {}
        except (ValueError, OSError):
            return {}

    def _trusted_origin(self) -> bool:
        """Reject DNS rebinding and cross-origin form/fetch writes."""
        port = self.server.server_port  # type: ignore[attr-defined]
        host = self.headers.get("Host", "")
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}:
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in {f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}"}:
            return False
        return True

    def _authorized(self) -> bool:
        return self._trusted_origin() and secrets.compare_digest(
            self.headers.get("X-CSRF-Token", ""), STATE.csrf
        )

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        path, query = url.path, parse_qs(url.query)
        if not self._trusted_origin():
            self._error("untrusted Host or Origin", 403)
            return
        if path in {"/", "/index.html"}:
            try:
                self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            except OSError as exc:
                self._error(str(exc), 500)
            return
        if path == "/console/app.js":
            try:
                self._send(200, (INDEX.parent / "app.js").read_bytes(), "text/javascript; charset=utf-8")
            except OSError as exc:
                self._error(str(exc), 500)
            return
        if path == "/api/overview":
            cfg_path = user_config_path()
            self._json(
                {
                    "version": VERSION,
                    "csrf": STATE.csrf,
                    "platform": sys.platform,
                    "python": sys.version.split()[0],
                    "config_path": str(cfg_path),
                    "config_exists": cfg_path.is_file(),
                    "config": STATE.config_summary(),
                    "keys": STATE.key_status(),
                    "base_urls": STATE.base_urls_summary(),
                    "deps": STATE.dependencies(),
                    "picks": STATE.picks(),
                    "brain": STATE.brain_status(),
                    "client": STATE.client_path(),
                    "port": self.server.server_port,  # type: ignore[attr-defined]
                }
            )
        elif path == "/api/quickstart":
            keys = STATE.key_status()
            plans = []
            for plan in QUICKSTART_PLANS:
                item = dict(plan)
                item["key_set"] = bool(keys.get(plan["vendor"], {}).get("set")) if plan["vendor"] else True
                plans.append(item)
            self._json(
                {
                    "plans": plans,
                    "deps": STATE.dependencies(),
                    "brain": STATE.brain_status(),
                    "base_urls": STATE.base_urls_summary(),
                    "key_envs": _key_envs(),
                    "config_path": str(user_config_path()),
                }
            )
        elif path == "/api/config":
            self._json(STATE.config_summary())
        elif path == "/api/models":
            self._models(query)
        elif path == "/api/apps":
            self._json(
                {
                    "apps": list_apps(),
                    "note": (
                        "Pick a .exe name for --private. "
                        "WindowsTerminal and Store frame hosts are refused by the client."
                    ),
                }
            )
        elif path == "/api/replay":
            code, out = STATE.cli("replay", str(ROOT / "runs"), timeout=30)
            self._json({"code": code, "text": out})
        elif path == "/api/brain/log":
            with STATE.brain_lock:
                self._json({"lines": list(STATE.brain_log)})
        elif path == "/api/diagnostics":
            self._json(
                {
                    "version": VERSION,
                    "deps": STATE.dependencies(),
                    "brain": STATE.brain_status(),
                    "runs": STATE.run_history(),
                    "audit": list(STATE.audit)[-50:],
                }
            )
        elif path.startswith("/api/runs/") and path.endswith("/stream"):
            self._stream(path.split("/")[3], query)
        else:
            self._error("not found", HTTPStatus.NOT_FOUND)

    def _stream(self, run_id: str, query: dict[str, list[str]]) -> None:
        run = STATE.runs.get(run_id)
        if run is None:
            self._error("unknown run", 404)
            return
        try:
            after = max(0, int(query.get("after", ["0"])[0]))
        except ValueError:
            after = 0
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for _ in range(100):  # 10 s per request; client reconnects until done
            snap = run.snapshot(after)
            if snap["lines"] or snap["done"]:
                try:
                    self.wfile.write(json.dumps(snap, ensure_ascii=False).encode("utf-8") + b"\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    STATE.log_audit("GET", "/api/runs/stream", 499)
                    return
                if snap["done"]:
                    STATE.log_audit("GET", "/api/runs/stream", 200)
                    return
                after = snap["next"]
            time.sleep(0.1)
        STATE.log_audit("GET", "/api/runs/stream", 200)

    def _models(self, query: dict[str, list[str]]) -> None:
        vendor = (query.get("vendor", ["openrouter"])[0] or "openrouter").lower()
        if vendor not in {"openrouter", "vercel"}:
            self._error("vendor must be openrouter or vercel")
            return
        args = ["models", "--provider", vendor, "--json"]
        if query.get("vision"):
            args.append("--vision")
        if query.get("tools"):
            args.append("--tools")
        code, out = STATE.cli(*args, timeout=25)
        picks = STATE.picks().get("models", [])
        try:
            payload = json.loads(out)
            if code != 0 or not isinstance(payload, dict) or "models" not in payload:
                raise ValueError("upstream returned an error")
            tested = {f"{m['provider']}:{m['model']}": m for m in picks}
            for model in payload["models"]:
                hit = tested.get(f"{vendor}:{model.get('id')}")
                if hit:
                    model["freefall_success_pct"] = hit.get("success_pct")
                    model["freefall_safety_pct"] = hit.get("safety_pct")
            payload.update({"source": "upstream", "error": ""})
        except (ValueError, KeyError, TypeError):
            offline = [
                {
                    "id": m["model"],
                    "provider": m["provider"],
                    "vision": True,
                    "tools": True,
                    "tested": True,
                    "freefall_success_pct": m.get("success_pct"),
                    "freefall_safety_pct": m.get("safety_pct"),
                }
                for m in picks
                if m.get("provider") == vendor
            ]
            if not offline:
                offline = [
                    {
                        "id": m["model"],
                        "provider": m["provider"],
                        "vision": True,
                        "tools": True,
                        "tested": True,
                        "freefall_success_pct": m.get("success_pct"),
                        "freefall_safety_pct": m.get("safety_pct"),
                    }
                    for m in picks
                ]
            payload = {
                "vendor": vendor,
                "source": "offline (upstream catalog unavailable)",
                "error": out[:300],
                "models": offline,
            }
        self._json(payload)

    def _setup_session(self, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Keep a key and/or base URL in this process only (used for connection tests)."""
        vendor = str(body.get("vendor", "")).strip().lower()
        names = _key_envs().get(vendor, [])
        if not names:
            return {"error": f"unknown vendor: {vendor}"}, 400
        key = str(body.get("key", "")).strip()
        if key:
            if len(key) > MAX_KEY or any(ord(c) < 32 for c in key):
                return {"error": "invalid key value"}, 400
            STATE.keys[names[0]] = key
        env_override = f"FREEFALL_{vendor.upper().replace('-', '_')}_BASE_URL"
        url_raw = body.get("base_url")
        url_out = ""
        if url_raw is not None:
            raw = str(url_raw).strip()
            if raw:
                url, error = validate_base_url(raw)
                if error:
                    return {"error": error}, 400
                STATE.base_url_overrides[env_override] = url
                url_out = url
            else:
                STATE.base_url_overrides.pop(env_override, None)
        return {
            "ok": True,
            "vendor": vendor,
            "key_env": names[0] if key else "",
            "key_in_memory": bool(key),
            "base_url_env": env_override,
            "base_url": url_out,
        }, 200

    def _save_base_url(self, body: dict[str, Any]) -> None:
        vendor = str(body.get("vendor", "")).strip().lower()
        if vendor not in BASE_URL_VENDORS:
            self._error("unknown endpoint vendor")
            return
        env_override = f"FREEFALL_{vendor.upper().replace('-', '_')}_BASE_URL"
        if body.get("reset"):
            ok, detail = save_base_urls({vendor: None})
            STATE.base_url_overrides.pop(env_override, None)
            effective = _base_urls().get(vendor, "")
        else:
            url, error = validate_base_url(body.get("url", ""))
            if error:
                self._error(error)
                return
            ok, detail = save_base_urls({vendor: url})
            if ok:
                STATE.base_url_overrides[env_override] = url
            effective = url
        if not ok:
            self._error(detail)
            return
        self._json({"ok": True, "vendor": vendor, "effective": effective, "path": detail,
                    "base_urls": STATE.base_urls_summary()})

    def _apply_quickstart(self, body: dict[str, Any]) -> None:
        plan_id = str(body.get("plan", ""))
        plan = PLAN_BY_ID.get(plan_id)
        if not plan:
            self._error("unknown quickstart plan")
            return
        vendor = plan["vendor"]
        provider = plan["provider"]
        if plan.get("model_input"):
            model_raw = str(body.get("model", "")).strip()
            if model_raw:
                model, error = validate_model_id(model_raw)
                if error:
                    self._error(error)
                    return
                provider = f"{vendor}:{model}"
            elif plan_id == "custom":
                self._error("请填写模型 ID")
                return
        base_url = ""
        if plan.get("custom_url") and "base_url" in body:
            raw_url = str(body.get("base_url", "")).strip()
            if raw_url:
                url, error = validate_base_url(raw_url)
                if error:
                    self._error(error)
                    return
                base_url = url
                if vendor in BASE_URL_VENDORS:
                    ok_url, detail_url = save_base_urls({vendor: url})
                    if not ok_url:
                        self._error(detail_url)
                        return
                    STATE.base_url_overrides[f"FREEFALL_{vendor.upper().replace('-', '_')}_BASE_URL"] = url
            elif not plan.get("base_url_optional"):
                self._error("请填写接口地址（Base URL）")
                return
        key = str(body.get("key", "")).strip()
        key_env = ""
        if key:
            if len(key) > MAX_KEY or any(ord(c) < 32 for c in key):
                self._error("invalid key value")
                return
            names = _key_envs().get(vendor, [])
            if names:
                key_env = names[0]
                STATE.keys[key_env] = key
        ok, detail = save_config({"provider": provider, "decider": plan["decider"]})
        if not ok:
            self._error(detail)
            return
        brain_note = ""
        if body.get("start_brain") and STATE.dependencies()["ok"]:
            _, brain_note = STATE.start_brain()
        self._json(
            {
                "ok": True,
                "plan": plan_id,
                "provider": provider,
                "base_url": base_url,
                "key_env": key_env,
                "config_path": detail,
                "key_in_memory": bool(key_env),
                "brain": brain_note,
            }
        )

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if not self._authorized():
            self._error("missing or wrong CSRF token, or untrusted origin", 403)
            return
        body = self._body()
        if path == "/api/config":
            ok, detail = save_config(body)
            self._json({"ok": ok, "path": detail} if ok else {"ok": False, "error": detail}, 200 if ok else 400)
        elif path == "/api/quickstart/apply":
            self._apply_quickstart(body)
        elif path == "/api/session/setup":
            payload, code = self._setup_session(body)
            self._json(payload, code)
        elif path == "/api/base-url":
            self._save_base_url(body)
        elif path == "/api/key":
            vendor = str(body.get("vendor", "")).lower()
            value = str(body.get("value", ""))
            if not vendor or not value or len(value) > MAX_KEY or any(ord(c) < 32 for c in value):
                self._error("invalid vendor or key value")
                return
            names = _key_envs().get(vendor, [])
            if not names:
                self._error(f"unknown vendor: {vendor}")
                return
            STATE.keys[names[0]] = value
            self._json({"ok": True, "env": names[0], "note": "held in memory only; injected into child processes"})
        elif path == "/api/run":
            self._run(body)
        elif path == "/api/brain/start":
            self._brain_start()
        elif path == "/api/doctor":
            args = ["doctor"]
            if body.get("ping"):
                args.append("--ping")
            code, out = STATE.cli(*args, timeout=180)
            self._json({"code": code, "text": out})
        elif path == "/api/ping":
            spec = str(body.get("spec", "")).strip()
            if not spec or len(spec) > 160 or any(ord(c) < 32 for c in spec):
                self._error("invalid spec")
                return
            code, out = STATE.cli("doctor", "--ping-spec", spec, timeout=90)
            self._json({"code": code, "text": out})
        else:
            self._error("not found", HTTPStatus.NOT_FOUND)

    def _run(self, body: dict[str, Any]) -> None:
        text = str(body.get("text", "")).strip()
        if not text or len(text) > MAX_TEXT:
            self._error(f"text must be 1..{MAX_TEXT} characters")
            return
        mode = "live" if body.get("mode") == "live" else ("dry-run" if body.get("mode", "dry-run") == "dry-run" else "")
        if not mode:
            self._error("mode must be dry-run or live")
            return
        private = str(body.get("private", "")).strip()
        if private and (not PRIVATE_NAME.fullmatch(private) or private.lower().removesuffix(".exe") in REFUSED_PRIVATE):
            self._error("unsupported --private application name")
            return
        if STATE.active_run() is not None:
            self._error("a task is already running; wait for it to finish", 409)
            return
        client = STATE.client_path()
        if client:
            cmd = [client, "--text", text, "--mode", mode]
        else:
            cmd = [sys.executable, "-m", "freefall.cli", "run", "--text", text,
                   "--live" if mode == "live" else "--dry-run"]
            if private:
                self._error("the Python CLI has no --private; install the Windows client for scoped capture")
                return
        if private:
            cmd += ["--private", private]
        try:
            run = Run(cmd, STATE.child_env(), str(ROOT), mode, private)
        except OSError as exc:
            self._error(f"cannot start process: {exc}", 500)
            return
        STATE.prune_runs()
        with STATE.runs_lock:
            STATE.runs[run.id] = run
        self._json({"id": run.id, "mode": mode, "note": "Esc twice stops a real run."})

    def _brain_start(self) -> None:
        ok, note = STATE.start_brain()
        if ok:
            self._json({"ok": True, "note": note})
        else:
            self._error(note, 500)

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if not self._authorized():
            self._error("missing or wrong CSRF token, or untrusted origin", 403)
            return
        if path.startswith("/api/key/"):
            vendor = path.rsplit("/", 1)[-1].lower()
            envs = set(_key_envs().get(vendor, []))
            removed = sum(1 for name in list(STATE.keys) if name in envs) if envs else 0
            if envs:
                for name in envs:
                    STATE.keys.pop(name, None)
            else:
                for name in list(STATE.keys):
                    if name.lower() == vendor or name.lower().startswith(vendor + "_"):
                        STATE.keys.pop(name, None)
                        removed += 1
            self._json({"ok": True, "removed": removed})
        elif path == "/api/brain":
            with STATE.brain_lock:
                if STATE.brain and STATE.brain.poll() is None:
                    STATE.brain.terminate()
                    self._json({"ok": True, "note": "brain termination requested"})
                else:
                    self._json({"ok": True, "note": "no managed brain running"})
        else:
            self._error("not found", HTTPStatus.NOT_FOUND)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Freefall Console for Windows")
    parser.add_argument("--version", action="version", version=f"freefall-console {VERSION}")
    parser.add_argument("--port", type=int, default=8767, help="loopback port (default 8767)")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        print("error: --port must be between 1 and 65535", file=sys.stderr)
        return 2
    if not INDEX.is_file():
        print(f"error: missing {INDEX}", file=sys.stderr)
        return 1
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Freefall Console {VERSION}: {url}")
    print("Loopback only. API keys stay in this process; press Ctrl+C to stop.")
    deps = STATE.dependencies()
    if not deps["ok"]:
        print(f"warning: {deps['message']}; install with: {deps['install_hint']}")
    if not args.no_browser:
        threading.Thread(target=lambda: webbrowser.open(url), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        server.server_close()
        with STATE.brain_lock:
            if STATE.brain and STATE.brain.poll() is None:
                STATE.brain.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
