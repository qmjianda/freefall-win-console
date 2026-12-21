"""Windows users get a conventional %APPDATA% config location.

The upstream loader still reads its historical ~/.config path and the
(untrusted) CWD file; the Windows path is simply added with the highest
priority, so a config written by the Windows console takes effect.
"""

import os
import sys
from pathlib import Path

import pytest

from freefall import config


@pytest.mark.skipif(sys.platform != "win32", reason="Windows config convention")
def test_windows_config_path_is_first_and_keeps_fallbacks():
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    assert config.CONFIG_PATHS[0] == Path(appdata) / "Freefall" / "config.toml"
    assert Path.home() / ".config" / "freefall" / "config.toml" in config.CONFIG_PATHS
    assert config.CONFIG_PATHS[-1] == config.CWD_CONFIG


@pytest.mark.skipif(sys.platform != "win32", reason="Windows config convention")
def test_windows_config_is_loaded(tmp_path, monkeypatch):
    user_file = tmp_path / "user.toml"  # named .toml so explicit-path checks stay valid
    user_file.write_text("fps = 7\n", encoding="utf-8")
    legacy = tmp_path / "legacy.toml"
    legacy.write_text("fps = 2\n", encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_PATHS", [user_file, legacy])
    assert config.load_config().fps == 7.0


def test_default_paths_are_unchanged_off_windows():
    if sys.platform != "win32":
        assert config.CONFIG_PATHS == [
            Path.home() / ".config" / "freefall" / "config.toml",
            config.CWD_CONFIG,
        ]
