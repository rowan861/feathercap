"""Persistent GTK3 window picker and recording control bar for FeatherCap."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .config import (
    APP_NAME,
    DEFAULT_FPS,
    DEFAULT_HOTKEY_CODE,
    DEFAULT_HOTKEY_NAME,
    DEFAULT_QP,
    DEFAULT_SCALE_MODE,
    OUTPUT_DIR,
)
from .input_evdev import EvdevKeyboardListener
from .recorder import HardwareRecorder
from .windows import WindowInfo, list_windows


class FeatherCapWindow(Gtk.Window):
    """Persistent window picker + live recording control window."""

    def __init__(self) -> None:
        super().__init__(title=f"{APP_NAME} — GPU Game Recorder")
        self.set_default_size(660, 480)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_resizable(True)

        self._windows: list[WindowInfo] = []
        self._recorder: Optional[HardwareRecorder] = None
        self._listener: Optional[EvdevKeyboardListener] = None
        self._finalizing = False
        self._timer_id: Optional[int] = None
        self._last_saved: Optional[Path] = None

        self._apply_css()
        self._build_ui()
        self._refresh_windows()
        self._start_evdev_listener()

        self.connect("delete-event", self._on_delete)

    def _apply_css(self) -> None:
        css = b"""
        window {
            background-color: #14161a;
            color: #e6e9ef;
        }
        .header-title {
            font-size: 16px;
            font-weight: bold;
            color: #ffffff;
        }
        .subtitle {
            font-size: 12px;
            color: #9aa4b2;
        }
        .status-bar {
            background-color: #1b1e24;
            border: 1px solid #2b303a;
            border-radius: 6px;
            padding: 8px 12px;
        }
        .status-rec {
            color: #ff4d4f;
            font-weight: bold;
        }
        list {
            background-color: #1b1e24;
            border: 1px solid #2b303a;
            border-radius: 6px;
        }
        row {
            padding: 8px 12px;
            border-bottom: 1px solid #232730;
        }
        row:selected {
            background-color: #2f5cf6;
            color: #ffffff;
        }
        button {
            background-color: #232730;
            color: #e6e9ef;
            border: 1px solid #353b48;
            border-radius: 6px;
            padding: 6px 14px;
        }
        button.record-start {
            background-color: #2f5cf6;
            border-color: #2f5cf6;
            color: #ffffff;
            font-weight: bold;
        }
        button.record-stop {
            background-color: #d93025;
            border-color: #d93025;
            color: #ffffff;
            font-weight: bold;
        }
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(14)
        root.set_margin_end(14)
        self.add(root)

        # Header
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        lbl_title = Gtk.Label(label="FeatherCap — GPU Window Recorder")
        lbl_title.set_xalign(0)
        lbl_title.get_style_context().add_class("header-title")
        lbl_sub = Gtk.Label(
            label=f"Select a window and click Start Recording (or press {DEFAULT_HOTKEY_NAME} anytime)."
        )
        lbl_sub.set_xalign(0)
        lbl_sub.get_style_context().add_class("subtitle")
        title_box.pack_start(lbl_title, False, False, 0)
        title_box.pack_start(lbl_sub, False, False, 0)
        header.pack_start(title_box, True, True, 0)

        self.btn_refresh = Gtk.Button(label="Refresh")
        self.btn_refresh.connect("clicked", lambda *_: self._refresh_windows())
        header.pack_end(self.btn_refresh, False, False, 0)
        root.pack_start(header, False, False, 0)

        # Window list
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-activated", lambda *_: self._on_toggle_clicked())
        scrolled.add(self.listbox)
        root.pack_start(scrolled, True, True, 0)

        # Options row
        opts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.chk_keyboard = Gtk.CheckButton(
            label="Show 60% keyboard in recording (hidden while playing)"
        )
        self.chk_keyboard.set_active(True)
        opts.pack_start(self.chk_keyboard, True, True, 0)

        opts.pack_start(Gtk.Label(label="Output:"), False, False, 0)
        self.combo_scale = Gtk.ComboBoxText()
        self.combo_scale.append("native", "Native")
        self.combo_scale.append("720p", "720p")
        self.combo_scale.set_active_id(DEFAULT_SCALE_MODE)
        opts.pack_start(self.combo_scale, False, False, 0)

        opts.pack_start(Gtk.Label(label="FPS:"), False, False, 0)
        self.spin_fps = Gtk.SpinButton.new_with_range(30, 120, 30)
        self.spin_fps.set_value(DEFAULT_FPS)
        opts.pack_start(self.spin_fps, False, False, 0)

        opts.pack_start(Gtk.Label(label="CQP:"), False, False, 0)
        self.spin_qp = Gtk.SpinButton.new_with_range(16, 36, 1)
        self.spin_qp.set_value(DEFAULT_QP)
        opts.pack_start(self.spin_qp, False, False, 0)
        root.pack_start(opts, False, False, 0)

        # Persistent Status + Start/Stop Bar
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        status_bar.get_style_context().add_class("status-bar")

        self.lbl_status = Gtk.Label(label="Ready — select a window to record.")
        self.lbl_status.set_xalign(0)
        self.lbl_status.set_ellipsize(3)
        status_bar.pack_start(self.lbl_status, True, True, 0)

        self.btn_open_dir = Gtk.Button(label="Open ~/Videos")
        self.btn_open_dir.connect("clicked", self._on_open_videos)
        status_bar.pack_end(self.btn_open_dir, False, False, 0)

        self.btn_toggle = Gtk.Button(label="Start Recording")
        self.btn_toggle.get_style_context().add_class("record-start")
        self.btn_toggle.connect("clicked", lambda *_: self._on_toggle_clicked())
        status_bar.pack_end(self.btn_toggle, False, False, 0)

        root.pack_start(status_bar, False, False, 0)

    def _start_evdev_listener(self) -> None:
        self._listener = EvdevKeyboardListener(
            hotkey_code=DEFAULT_HOTKEY_CODE,
            on_keys_changed=self._on_keys_changed,
            on_hotkey=lambda: GLib.idle_add(self._on_toggle_clicked),
        )
        try:
            self._listener.start()
        except PermissionError as exc:
            self.lbl_status.set_text(f"evdev permission error: {exc}")

    def _on_keys_changed(self, pressed: set[int]) -> None:
        if self._recorder and self._recorder.is_recording:
            self._recorder.record_key_state(pressed)

    def _refresh_windows(self) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        self._windows = list_windows()

        if not self._windows:
            row = Gtk.ListBoxRow()
            row.set_selectable(False)
            lbl = Gtk.Label(label="No open application windows detected. Click Refresh.")
            lbl.set_margin_top(16)
            lbl.set_margin_bottom(16)
            row.add(lbl)
            self.listbox.add(row)
        else:
            for idx, win in enumerate(self._windows):
                row = Gtk.ListBoxRow()
                row._win_index = idx  # type: ignore[attr-defined]
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                t_lbl = Gtk.Label(label=win.title)
                t_lbl.set_xalign(0)
                t_lbl.set_ellipsize(3)
                m_lbl = Gtk.Label(
                    label=f"{win.app_class}  •  PID {win.pid}  •  {win.width}x{win.height} @ ({win.x}, {win.y})"
                )
                m_lbl.set_xalign(0)
                m_lbl.get_style_context().add_class("subtitle")
                left.pack_start(t_lbl, False, False, 0)
                left.pack_start(m_lbl, False, False, 0)
                box.pack_start(left, True, True, 0)
                row.add(box)
                self.listbox.add(row)

        self.listbox.show_all()
        if self._windows:
            first = self.listbox.get_row_at_index(0)
            if first:
                self.listbox.select_row(first)

    def _selected_window(self) -> Optional[WindowInfo]:
        row = self.listbox.get_selected_row()
        if row is None or not hasattr(row, "_win_index"):
            return None
        return self._windows[row._win_index]  # type: ignore[attr-defined]

    def _set_controls_locked(self, locked: bool) -> None:
        self.listbox.set_sensitive(not locked)
        self.btn_refresh.set_sensitive(not locked)
        self.chk_keyboard.set_sensitive(not locked)
        self.combo_scale.set_sensitive(not locked)
        self.spin_fps.set_sensitive(not locked)
        self.spin_qp.set_sensitive(not locked)

    def _on_toggle_clicked(self) -> bool:
        if self._finalizing:
            return False

        if self._recorder and self._recorder.is_recording:
            self._stop_recording()
        else:
            self._start_recording()
        return False

    def _start_recording(self) -> None:
        win = self._selected_window()
        if win is None:
            self.lbl_status.set_text("Select a window first.")
            return

        self._recorder = HardwareRecorder(
            window=win,
            fps=int(self.spin_fps.get_value()),
            qp=int(self.spin_qp.get_value()),
            scale_mode=self.combo_scale.get_active_id() or DEFAULT_SCALE_MODE,
            include_keyboard=self.chk_keyboard.get_active(),
        )
        self._recorder.start()

        self._set_controls_locked(True)
        ctx = self.btn_toggle.get_style_context()
        ctx.remove_class("record-start")
        ctx.add_class("record-stop")
        self.btn_toggle.set_label("Stop Recording")
        self.lbl_status.get_style_context().add_class("status-rec")
        self._update_timer()
        self._timer_id = GLib.timeout_add(500, self._update_timer)

    def _update_timer(self) -> bool:
        if not self._recorder or not self._recorder.is_recording:
            self._timer_id = None
            return False
        secs = int(self._recorder.elapsed_seconds)
        mm, ss = divmod(secs, 60)
        audio_txt = (
            f"Isolated audio ({len(self._recorder.audio_streams)} stream)"
            if self._recorder.audio_streams
            else "Video only (no audio stream)"
        )
        self.lbl_status.set_text(f"● REC {mm:02d}:{ss:02d}  •  {audio_txt}  •  {DEFAULT_HOTKEY_NAME} to stop")
        return True

    def _stop_recording(self) -> None:
        if not self._recorder or not self._recorder.is_recording:
            return
        self._finalizing = True
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

        self.btn_toggle.set_sensitive(False)
        self.btn_toggle.set_label("Saving...")
        self.lbl_status.get_style_context().remove_class("status-rec")
        self.lbl_status.set_text(
            "Compositing 60% keyboard & saving MP4..."
            if self.chk_keyboard.get_active()
            else "Finalizing MP4..."
        )

        rec = self._recorder

        def worker() -> None:
            saved = rec.stop()
            GLib.idle_add(self._on_recording_saved, saved)

        threading.Thread(target=worker, daemon=True).start()

    def _on_recording_saved(self, saved: Optional[Path]) -> bool:
        self._finalizing = False
        self._last_saved = saved
        self._set_controls_locked(False)
        self.btn_toggle.set_sensitive(True)
        ctx = self.btn_toggle.get_style_context()
        ctx.remove_class("record-stop")
        ctx.add_class("record-start")
        self.btn_toggle.set_label("Start Recording")

        if saved and saved.exists():
            self.lbl_status.set_text(f"Saved: {saved.name}")
        else:
            self.lbl_status.set_text("Recording stopped (no output produced).")
        return False

    def _on_open_videos(self, *_args: object) -> None:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(OUTPUT_DIR)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def shutdown(self) -> None:
        """Cleanly stop any active recording and evdev listener."""
        if self._recorder and self._recorder.is_recording:
            self._recorder.stop()
        if self._listener:
            self._listener.stop()
        Gtk.main_quit()

    def _on_delete(self, *_args: object) -> bool:
        self.shutdown()
        return False
