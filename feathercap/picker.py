"""Persistent GTK3 window picker, recorder, and YouTube Live streamer UI."""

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
    DEFAULT_STREAM_BITRATE_KBPS,
    OUTPUT_DIR,
    load_user_config,
    save_user_config,
)
from .input_evdev import EvdevKeyboardListener
from .recorder import HardwareRecorder
from .streamer import YouTubeStreamer
from .windows import WindowInfo, list_windows


class FeatherCapWindow(Gtk.Window):
    """Persistent window picker + recording / YouTube Live control window."""

    def __init__(self) -> None:
        super().__init__(title=f"{APP_NAME} — GPU Game Recorder & Streamer")
        self.set_default_size(680, 520)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_resizable(True)

        self._cfg = load_user_config()
        self._windows: list[WindowInfo] = []
        self._recorder: Optional[HardwareRecorder] = None
        self._streamer: Optional[YouTubeStreamer] = None
        self._listener: Optional[EvdevKeyboardListener] = None
        self._finalizing = False
        self._timer_id: Optional[int] = None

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
        .status-bar, .yt-box {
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
        entry {
            background-color: #14161a;
            color: #e6e9ef;
            border: 1px solid #353b48;
            border-radius: 6px;
            padding: 4px 8px;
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
        lbl_title = Gtk.Label(label="FeatherCap — GPU Window Recorder & YouTube Live")
        lbl_title.set_xalign(0)
        lbl_title.get_style_context().add_class("header-title")
        lbl_sub = Gtk.Label(
            label=f"Select a window, choose Record MP4 or YouTube Live, or press {DEFAULT_HOTKEY_NAME} anytime."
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

        # Mode & video options row
        opts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        opts.pack_start(Gtk.Label(label="Mode:"), False, False, 0)
        self.combo_mode = Gtk.ComboBoxText()
        self.combo_mode.append("record", "Record MP4")
        self.combo_mode.append("youtube", "YouTube Live")
        self.combo_mode.set_active_id("record")
        self.combo_mode.connect("changed", self._on_mode_changed)
        opts.pack_start(self.combo_mode, False, False, 0)

        self.chk_keyboard = Gtk.CheckButton(
            label="60% keyboard in recording"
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

        self.lbl_qp = Gtk.Label(label="CQP:")
        self.spin_qp = Gtk.SpinButton.new_with_range(16, 36, 1)
        self.spin_qp.set_value(DEFAULT_QP)
        opts.pack_start(self.lbl_qp, False, False, 0)
        opts.pack_start(self.spin_qp, False, False, 0)
        root.pack_start(opts, False, False, 0)

        # YouTube Live settings box (shown when Mode == youtube)
        self.yt_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.yt_box.get_style_context().add_class("yt-box")
        self.yt_box.set_no_show_all(True)

        self.yt_box.pack_start(Gtk.Label(label="YT Stream Key:"), False, False, 0)
        self.entry_key = Gtk.Entry()
        self.entry_key.set_visibility(False)
        self.entry_key.set_placeholder_text("Paste YouTube Live stream key...")
        self.entry_key.set_text(str(self._cfg.get("youtube_stream_key", "")))
        self.yt_box.pack_start(self.entry_key, True, True, 0)

        self.btn_show_key = Gtk.ToggleButton(label="Show")
        self.btn_show_key.connect(
            "toggled", lambda btn: self.entry_key.set_visibility(btn.get_active())
        )
        self.yt_box.pack_start(self.btn_show_key, False, False, 0)

        self.yt_box.pack_start(Gtk.Label(label="Bitrate:"), False, False, 0)
        self.combo_bitrate = Gtk.ComboBoxText()
        for kbps in (2500, 4500, 6000, 9000):
            self.combo_bitrate.append(str(kbps), f"{kbps} kbps")
        saved_br = str(self._cfg.get("youtube_bitrate_kbps", DEFAULT_STREAM_BITRATE_KBPS))
        if not self.combo_bitrate.set_active_id(saved_br):
            self.combo_bitrate.set_active_id(str(DEFAULT_STREAM_BITRATE_KBPS))
        self.yt_box.pack_start(self.combo_bitrate, False, False, 0)
        root.pack_start(self.yt_box, False, False, 0)

        # Persistent Status + Start/Stop Bar
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        status_bar.get_style_context().add_class("status-bar")

        self.lbl_status = Gtk.Label(label="Ready — select a window to record or stream.")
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

    def _on_mode_changed(self, *_args: object) -> None:
        is_yt = self.combo_mode.get_active_id() == "youtube"
        if is_yt:
            self.yt_box.show()
            for child in self.yt_box.get_children():
                child.show()
            self.chk_keyboard.hide()
            self.lbl_qp.hide()
            self.spin_qp.hide()
            self.btn_toggle.set_label("Go Live (YouTube)")
        else:
            self.yt_box.hide()
            self.chk_keyboard.show()
            self.lbl_qp.show()
            self.spin_qp.show()
            self.btn_toggle.set_label("Start Recording")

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
        self.combo_mode.set_sensitive(not locked)
        self.chk_keyboard.set_sensitive(not locked)
        self.combo_scale.set_sensitive(not locked)
        self.spin_fps.set_sensitive(not locked)
        self.spin_qp.set_sensitive(not locked)
        self.entry_key.set_sensitive(not locked)
        self.combo_bitrate.set_sensitive(not locked)

    def _on_toggle_clicked(self) -> bool:
        if self._finalizing:
            return False

        if self._recorder and self._recorder.is_recording:
            self._stop_recording()
        elif self._streamer and self._streamer.is_streaming:
            self._stop_stream()
        elif self.combo_mode.get_active_id() == "youtube":
            self._start_stream()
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

    def _start_stream(self) -> None:
        win = self._selected_window()
        if win is None:
            self.lbl_status.set_text("Select a window first.")
            return

        key = self.entry_key.get_text().strip()
        if not key:
            self.lbl_status.set_text("Enter your YouTube Live stream key first.")
            return

        bitrate = int(self.combo_bitrate.get_active_id() or DEFAULT_STREAM_BITRATE_KBPS)
        self._cfg["youtube_stream_key"] = key
        self._cfg["youtube_bitrate_kbps"] = bitrate
        save_user_config(self._cfg)

        self._streamer = YouTubeStreamer(
            window=win,
            stream_key=key,
            fps=int(self.spin_fps.get_value()),
            bitrate_kbps=bitrate,
            scale_mode=self.combo_scale.get_active_id() or DEFAULT_SCALE_MODE,
        )
        self._streamer.start()

        self._set_controls_locked(True)
        ctx = self.btn_toggle.get_style_context()
        ctx.remove_class("record-start")
        ctx.add_class("record-stop")
        self.btn_toggle.set_label("Stop Stream")
        self.lbl_status.get_style_context().add_class("status-rec")
        self._update_timer()
        self._timer_id = GLib.timeout_add(500, self._update_timer)

    def _update_timer(self) -> bool:
        if self._recorder and self._recorder.is_recording:
            secs = int(self._recorder.elapsed_seconds)
            mm, ss = divmod(secs, 60)
            audio_txt = (
                f"Isolated audio ({len(self._recorder.audio_streams)} stream)"
                if self._recorder.audio_streams
                else "Video only (no audio stream)"
            )
            self.lbl_status.set_text(
                f"● REC {mm:02d}:{ss:02d}  •  {audio_txt}  •  {DEFAULT_HOTKEY_NAME} to stop"
            )
            return True

        if self._streamer and self._streamer.is_streaming:
            secs = int(self._streamer.elapsed_seconds)
            mm, ss = divmod(secs, 60)
            audio_txt = (
                f"Isolated audio ({len(self._streamer.audio_streams)} stream)"
                if self._streamer.audio_streams
                else "Silent audio track"
            )
            self.lbl_status.set_text(
                f"● LIVE {mm:02d}:{ss:02d}  •  {self._streamer.bitrate_kbps} kbps  •  {audio_txt}  •  {DEFAULT_HOTKEY_NAME} to stop"
            )
            return True

        # Handle unexpected stream disconnect
        if self._streamer is not None and not self._streamer.is_streaming:
            err = self._streamer.last_error
            self._streamer = None
            self._reset_ui_after_stop(
                f"Stream ended{f': {err}' if err else '.'}"
            )
        self._timer_id = None
        return False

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

    def _stop_stream(self) -> None:
        if not self._streamer:
            return
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        self._streamer.stop()
        err = self._streamer.last_error
        self._streamer = None
        self._reset_ui_after_stop(
            f"Stream stopped.{f' ({err})' if err else ''}"
        )

    def _reset_ui_after_stop(self, status_text: str) -> None:
        self._set_controls_locked(False)
        self.btn_toggle.set_sensitive(True)
        ctx = self.btn_toggle.get_style_context()
        ctx.remove_class("record-stop")
        ctx.add_class("record-start")
        is_yt = self.combo_mode.get_active_id() == "youtube"
        self.btn_toggle.set_label("Go Live (YouTube)" if is_yt else "Start Recording")
        self.lbl_status.get_style_context().remove_class("status-rec")
        self.lbl_status.set_text(status_text)

    def _on_recording_saved(self, saved: Optional[Path]) -> bool:
        self._finalizing = False
        msg = (
            f"Saved: {saved.name}"
            if saved and saved.exists()
            else "Recording stopped (no output produced)."
        )
        self._reset_ui_after_stop(msg)
        return False

    def _on_open_videos(self, *_args: object) -> None:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(OUTPUT_DIR)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def shutdown(self) -> None:
        """Cleanly stop any active recording/stream and evdev listener."""
        if self._recorder and self._recorder.is_recording:
            self._recorder.stop()
        if self._streamer and self._streamer.is_streaming:
            self._streamer.stop()
        if self._listener:
            self._listener.stop()
        Gtk.main_quit()

    def _on_delete(self, *_args: object) -> bool:
        self.shutdown()
        return False
