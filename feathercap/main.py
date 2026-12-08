"""Main orchestrator for FeatherCap."""

from __future__ import annotations

import signal

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from .picker import FeatherCapWindow


def main() -> int:
    """Launch the persistent FeatherCap window picker and recording controller."""
    win = FeatherCapWindow()

    def on_sig(*_args: object) -> bool:
        win.shutdown()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, on_sig)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, on_sig)

    win.show_all()
    Gtk.main()
    return 0
