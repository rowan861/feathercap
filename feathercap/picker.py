"""Minimal, instant GTK3 window-picker dialog for FeatherCap."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from .config import APP_NAME, DEFAULT_FPS, DEFAULT_QP, DEFAULT_SCALE_MODE
from .windows import WindowInfo, list_windows


@dataclass
class PickerResult:
    """User selection returned by the window picker."""

    window: WindowInfo
    scale_mode: str  # "native" or "720p"
    fps: int
    qp: int


class WindowPickerDialog(Gtk.Window):
    """Lightweight dark-themed window picker."""

    def __init__(self) -> None:
        super().__init__(title=f"{APP_NAME} — Select Game Window")
        self.set_default_size(640, 420)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_resizable(True)

        self.result: Optional[PickerResult] = None
        self._windows: list[WindowInfo] = []

        self._apply_css()
        self._build_ui()
        self._refresh_windows()

        self.connect("destroy", self._on_destroy)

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
        button.suggested-action {
            background-color: #2f5cf6;
            border-color: #2f5cf6;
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

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        lbl_title = Gtk.Label(label="Select Window to Capture")
        lbl_title.set_xalign(0)
        lbl_title.get_style_context().add_class("header-title")
        lbl_sub = Gtk.Label(
            label="Click a game window, then press F9 anytime to start/stop recording."
        )
        lbl_sub.set_xalign(0)
        lbl_sub.get_style_context().add_class("subtitle")
        title_box.pack_start(lbl_title, False, False, 0)
        title_box.pack_start(lbl_sub, False, False, 0)
        header.pack_start(title_box, True, True, 0)

        btn_refresh = Gtk.Button(label="Refresh")
        btn_refresh.connect("clicked", lambda *_: self._refresh_windows())
        header.pack_end(btn_refresh, False, False, 0)
        root.pack_start(header, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-activated", self._on_row_activated)
        scrolled.add(self.listbox)
        root.pack_start(scrolled, True, True, 0)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)

        lbl_res = Gtk.Label(label="Output:")
        self.combo_scale = Gtk.ComboBoxText()
        self.combo_scale.append("native", "Native Window")
        self.combo_scale.append("720p", "720p (1280x720)")
        self.combo_scale.set_active_id(DEFAULT_SCALE_MODE)

        lbl_fps = Gtk.Label(label="FPS:")
        self.spin_fps = Gtk.SpinButton.new_with_range(30, 120, 30)
        self.spin_fps.set_value(DEFAULT_FPS)

        lbl_qp = Gtk.Label(label="CQP:")
        self.spin_qp = Gtk.SpinButton.new_with_range(16, 36, 1)
        self.spin_qp.set_value(DEFAULT_QP)

        controls.pack_start(lbl_res, False, False, 0)
        controls.pack_start(self.combo_scale, False, False, 0)
        controls.pack_start(lbl_fps, False, False, 0)
        controls.pack_start(self.spin_fps, False, False, 0)
        controls.pack_start(lbl_qp, False, False, 0)
        controls.pack_start(self.spin_qp, False, False, 0)

        btn_select = Gtk.Button(label="Attach & Launch Overlay")
        btn_select.get_style_context().add_class("suggested-action")
        btn_select.connect("clicked", self._on_select_clicked)
        controls.pack_end(btn_select, False, False, 0)

        root.pack_start(controls, False, False, 0)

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
                t_lbl.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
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

    def _commit_selection(self, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is None or not hasattr(row, "_win_index"):
            return
        win = self._windows[row._win_index]  # type: ignore[attr-defined]
        self.result = PickerResult(
            window=win,
            scale_mode=self.combo_scale.get_active_id() or DEFAULT_SCALE_MODE,
            fps=int(self.spin_fps.get_value()),
            qp=int(self.spin_qp.get_value()),
        )
        self.close()

    def _on_row_activated(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        self._commit_selection(row)

    def _on_select_clicked(self, _btn: Gtk.Button) -> None:
        self._commit_selection(self.listbox.get_selected_row())

    def _on_destroy(self, *_args: object) -> None:
        Gtk.main_quit()


def pick_window() -> Optional[PickerResult]:
    """Display the window picker dialog and return the user's selection."""
    dlg = WindowPickerDialog()
    dlg.show_all()
    Gtk.main()
    return dlg.result
