"""Default configuration and constants for FeatherCap."""

from pathlib import Path
import evdev

APP_NAME = "FeatherCap"
OVERLAY_TITLE = "FeatherCap 60% Overlay"
OVERLAY_RESOURCE_CLASS = "feathercap-overlay"

# Output directory for final MP4 recordings
OUTPUT_DIR = Path.home() / "Videos"

# Video encoding defaults (Intel UHD Comet Lake-U / VA-API)
DEFAULT_FPS = 60
DEFAULT_QP = 24
DEFAULT_VAAPI_DEVICE = "/dev/dri/renderD128"
DEFAULT_SCALE_MODE = "native"  # "native" or "720p"

# Audio encoding defaults
AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_BITRATE = "160k"

# Global hotkey (evdev keycode)
DEFAULT_HOTKEY_NAME = "F9"
DEFAULT_HOTKEY_CODE = evdev.ecodes.KEY_F9
