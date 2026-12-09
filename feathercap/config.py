"""Default configuration, paths, and user settings persistence for FeatherCap."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

import evdev

APP_NAME = "FeatherCap"
APP_VERSION = "1.1.0"
OVERLAY_TITLE = "FeatherCap 60% Overlay"
OVERLAY_RESOURCE_CLASS = "feathercap-overlay"

# Output directory for final MP4 recordings
OUTPUT_DIR = Path.home() / "Videos"
CONFIG_DIR = Path.home() / ".config" / "feathercap"
CONFIG_FILE = CONFIG_DIR / "config.json"

# Video encoding defaults (Intel UHD Comet Lake-U / VA-API)
DEFAULT_FPS = 60
DEFAULT_QP = 24
DEFAULT_VAAPI_DEVICE = "/dev/dri/renderD128"
DEFAULT_SCALE_MODE = "native"  # "native" or "720p"

# Audio encoding defaults
AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_BITRATE = "160k"

# YouTube Live defaults
YOUTUBE_RTMP_URL = "rtmp://a.rtmp.youtube.com/live2"
DEFAULT_STREAM_BITRATE_KBPS = 4500

# Global hotkey (evdev keycode)
DEFAULT_HOTKEY_NAME = "F9"
DEFAULT_HOTKEY_CODE = evdev.ecodes.KEY_F9


def load_user_config() -> Dict[str, Any]:
    """Load persisted user settings from ~/.config/feathercap/config.json."""
    if not CONFIG_FILE.exists():
        return {}
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_user_config(data: Dict[str, Any]) -> None:
    """Save user settings with 0600 permissions (protects stream key)."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(CONFIG_FILE, 0o600)
    except OSError:
        pass
