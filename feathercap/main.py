"""Main orchestrator for FeatherCap."""

from __future__ import annotations

import signal
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from .config import DEFAULT_HOTKEY_CODE, DEFAULT_HOTKEY_NAME
from .input_evdev import EvdevKeyboardListener
from .overlay import KeyboardOverlayWindow
from .picker import pick_window
from .recorder import HardwareRecorder


def main() -> int:
    """Launch window picker, attach 60% overlay, and bind F9 hardware recording."""
    selection = pick_window()
    if selection is None:
        return 0

    win = selection.window
    print(
        f"[FeatherCap] Attached to '{win.title}' ({win.app_class}, PID {win.pid}, {win.region_str})"
    )

    overlay = KeyboardOverlayWindow(win)
    recorder = HardwareRecorder(
        window=win,
        fps=selection.fps,
        qp=selection.qp,
        scale_mode=selection.scale_mode,
    )

    def on_hotkey() -> None:
        recording = recorder.toggle()
        overlay.set_recording_state(recording)

    listener = EvdevKeyboardListener(
        hotkey_code=DEFAULT_HOTKEY_CODE,
        on_keys_changed=overlay.update_pressed_keys,
        on_hotkey=on_hotkey,
    )

    try:
        dev_count = listener.start()
        print(
            f"[FeatherCap] Listening on {dev_count} evdev keyboard(s). "
            f"Press {DEFAULT_HOTKEY_NAME} to start/stop recording. Ctrl+C in terminal to exit."
        )
    except PermissionError as exc:
        print(f"[FeatherCap] ERROR: {exc}", file=sys.stderr)
        return 1

    def shutdown(*_args: object) -> bool:
        if recorder.is_recording:
            recorder.stop()
        listener.stop()
        Gtk.main_quit()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, shutdown)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, shutdown)

    overlay.connect("destroy", lambda *_: shutdown())
    overlay.show_all()
    Gtk.main()
    return 0
