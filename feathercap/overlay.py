"""Transparent, click-through 60% ANSI mechanical keyboard overlay."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

import cairo
import gi
from evdev import ecodes

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .config import OVERLAY_TITLE
from .windows import WindowInfo, position_overlay_kwin


@dataclass(frozen=True)
class KeyCap:
    """Single keycap in the 60% ANSI layout."""

    label: str
    width_u: float
    codes: Tuple[int, ...]


# Standard 60% ANSI mechanical keyboard layout (each row = 15.0u)
ANSI_60_LAYOUT: List[List[KeyCap]] = [
    # Row 1: Esc, 1-0, -, =, Backspace (15.0u)
    [
        KeyCap("Esc", 1.0, (ecodes.KEY_ESC, ecodes.KEY_GRAVE)),
        KeyCap("1", 1.0, (ecodes.KEY_1,)),
        KeyCap("2", 1.0, (ecodes.KEY_2,)),
        KeyCap("3", 1.0, (ecodes.KEY_3,)),
        KeyCap("4", 1.0, (ecodes.KEY_4,)),
        KeyCap("5", 1.0, (ecodes.KEY_5,)),
        KeyCap("6", 1.0, (ecodes.KEY_6,)),
        KeyCap("7", 1.0, (ecodes.KEY_7,)),
        KeyCap("8", 1.0, (ecodes.KEY_8,)),
        KeyCap("9", 1.0, (ecodes.KEY_9,)),
        KeyCap("0", 1.0, (ecodes.KEY_0,)),
        KeyCap("-", 1.0, (ecodes.KEY_MINUS,)),
        KeyCap("=", 1.0, (ecodes.KEY_EQUAL,)),
        KeyCap("Bksp", 2.0, (ecodes.KEY_BACKSPACE,)),
    ],
    # Row 2: Tab, Q-P, [, ], \ (15.0u)
    [
        KeyCap("Tab", 1.5, (ecodes.KEY_TAB,)),
        KeyCap("Q", 1.0, (ecodes.KEY_Q,)),
        KeyCap("W", 1.0, (ecodes.KEY_W,)),
        KeyCap("E", 1.0, (ecodes.KEY_E,)),
        KeyCap("R", 1.0, (ecodes.KEY_R,)),
        KeyCap("T", 1.0, (ecodes.KEY_T,)),
        KeyCap("Y", 1.0, (ecodes.KEY_Y,)),
        KeyCap("U", 1.0, (ecodes.KEY_U,)),
        KeyCap("I", 1.0, (ecodes.KEY_I,)),
        KeyCap("O", 1.0, (ecodes.KEY_O,)),
        KeyCap("P", 1.0, (ecodes.KEY_P,)),
        KeyCap("[", 1.0, (ecodes.KEY_LEFTBRACE,)),
        KeyCap("]", 1.0, (ecodes.KEY_RIGHTBRACE,)),
        KeyCap("\\", 1.5, (ecodes.KEY_BACKSLASH,)),
    ],
    # Row 3: Caps, A-L, ;, ', Enter (15.0u)
    [
        KeyCap("Caps", 1.75, (ecodes.KEY_CAPSLOCK,)),
        KeyCap("A", 1.0, (ecodes.KEY_A,)),
        KeyCap("S", 1.0, (ecodes.KEY_S,)),
        KeyCap("D", 1.0, (ecodes.KEY_D,)),
        KeyCap("F", 1.0, (ecodes.KEY_F,)),
        KeyCap("G", 1.0, (ecodes.KEY_G,)),
        KeyCap("H", 1.0, (ecodes.KEY_H,)),
        KeyCap("J", 1.0, (ecodes.KEY_J,)),
        KeyCap("K", 1.0, (ecodes.KEY_K,)),
        KeyCap("L", 1.0, (ecodes.KEY_L,)),
        KeyCap(";", 1.0, (ecodes.KEY_SEMICOLON,)),
        KeyCap("'", 1.0, (ecodes.KEY_APOSTROPHE,)),
        KeyCap("Enter", 2.25, (ecodes.KEY_ENTER,)),
    ],
    # Row 4: LShift, Z-M, ,, ., /, RShift (15.0u)
    [
        KeyCap("LShift", 2.25, (ecodes.KEY_LEFTSHIFT,)),
        KeyCap("Z", 1.0, (ecodes.KEY_Z,)),
        KeyCap("X", 1.0, (ecodes.KEY_X,)),
        KeyCap("C", 1.0, (ecodes.KEY_C,)),
        KeyCap("V", 1.0, (ecodes.KEY_V,)),
        KeyCap("B", 1.0, (ecodes.KEY_B,)),
        KeyCap("N", 1.0, (ecodes.KEY_N,)),
        KeyCap("M", 1.0, (ecodes.KEY_M,)),
        KeyCap(",", 1.0, (ecodes.KEY_COMMA,)),
        KeyCap(".", 1.0, (ecodes.KEY_DOT,)),
        KeyCap("/", 1.0, (ecodes.KEY_SLASH,)),
        KeyCap("RShift", 2.75, (ecodes.KEY_RIGHTSHIFT,)),
    ],
    # Row 5: LCtrl, Win, LAlt, Space, RAlt, Fn, Menu, RCtrl (15.0u)
    [
        KeyCap("LCtrl", 1.25, (ecodes.KEY_LEFTCTRL,)),
        KeyCap("Win", 1.25, (ecodes.KEY_LEFTMETA,)),
        KeyCap("LAlt", 1.25, (ecodes.KEY_LEFTALT,)),
        KeyCap("Space", 6.25, (ecodes.KEY_SPACE,)),
        KeyCap("RAlt", 1.25, (ecodes.KEY_RIGHTALT,)),
        KeyCap("Fn", 1.25, (getattr(ecodes, "KEY_FN", -1),)),
        KeyCap("Menu", 1.25, (ecodes.KEY_COMPOSE, getattr(ecodes, "KEY_MENU", -1))),
        KeyCap("RCtrl", 1.25, (ecodes.KEY_RIGHTCTRL,)),
    ],
]


def _rounded_rect(
    ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float
) -> None:
    """Draw a rounded rectangle path."""
    r = min(r, w / 2.0, h / 2.0)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


class KeyboardOverlayWindow(Gtk.Window):
    """Transparent, click-through, always-on-top 60% ANSI keyboard overlay."""

    def __init__(self, target_window: WindowInfo) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_title(OVERLAY_TITLE)
        self.set_wmclass("feathercap-overlay", "feathercap-overlay")

        self._target = target_window
        self._pressed: Set[int] = set()
        self._is_recording = False

        # Scale overlay proportionally to target window width (compact at bottom-center)
        self._unit_px = max(24, min(38, int(target_window.width * 0.024)))
        self._gap_px = max(3, int(self._unit_px * 0.12))
        self._pad_px = 6

        self._overlay_w = int(15.0 * self._unit_px + 2 * self._pad_px)
        self._overlay_h = int(5.0 * self._unit_px + 2 * self._pad_px)
        self._overlay_x = target_window.x + (target_window.width - self._overlay_w) // 2
        self._overlay_y = target_window.y + target_window.height - self._overlay_h - 14

        self.set_default_size(self._overlay_w, self._overlay_h)
        self.set_size_request(self._overlay_w, self._overlay_h)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_app_paintable(True)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)

        self._drawing = Gtk.DrawingArea()
        self._drawing.set_app_paintable(True)
        self._drawing.connect("draw", self._on_draw)
        self.add(self._drawing)

        self.connect("realize", self._on_realize)
        self.connect("map", self._on_map)

    def _on_realize(self, *_args: object) -> None:
        # Make window 100% click-through
        empty_region = cairo.Region()
        self.input_shape_combine_region(empty_region)
        gdk_win = self.get_window()
        if gdk_win is not None:
            gdk_win.set_pass_through(True)
            gdk_win.input_shape_combine_region(empty_region, 0, 0)
        self.move(self._overlay_x, self._overlay_y)

    def _pin_to_bottom_center(self) -> bool:
        position_overlay_kwin(
            OVERLAY_TITLE,
            self._overlay_x,
            self._overlay_y,
            self._overlay_w,
            self._overlay_h,
        )
        return False

    def _on_map(self, *_args: object) -> None:
        # On KDE Plasma Wayland, wait briefly for KWin to register the xdg_toplevel,
        # then pin above and position at bottom-center of the target window.
        GLib.timeout_add(120, self._pin_to_bottom_center)
        GLib.timeout_add(400, self._pin_to_bottom_center)

    def update_pressed_keys(self, pressed: Set[int]) -> None:
        """Thread-safe update of pressed evdev keycodes."""
        GLib.idle_add(self._apply_pressed, set(pressed))

    def set_recording_state(self, recording: bool) -> None:
        """Thread-safe update of recording indicator."""
        GLib.idle_add(self._apply_recording, recording)

    def _apply_pressed(self, pressed: Set[int]) -> bool:
        self._pressed = pressed
        self._drawing.queue_draw()
        return False

    def _apply_recording(self, recording: bool) -> bool:
        self._is_recording = recording
        self._drawing.queue_draw()
        return False

    def _on_draw(self, _widget: Gtk.Widget, ctx: cairo.Context) -> bool:
        # Clear to 100% transparent background
        ctx.set_operator(cairo.OPERATOR_SOURCE)
        ctx.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)

        u = float(self._unit_px)
        gap = float(self._gap_px)
        pad = float(self._pad_px)
        radius = max(3.0, u * 0.14)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        font_size = max(8.5, u * 0.29)
        ctx.set_font_size(font_size)

        for row_idx, row in enumerate(ANSI_60_LAYOUT):
            cur_x = pad
            cur_y = pad + row_idx * u
            for key in row:
                kw = key.width_u * u - gap
                kh = u - gap
                kx = cur_x + gap * 0.5
                ky = cur_y + gap * 0.5

                is_pressed = any(c in self._pressed for c in key.codes if c >= 0)

                _rounded_rect(ctx, kx, ky, kw, kh, radius)

                # Fill: 100% transparent idle, 35% opacity white when pressed
                if is_pressed:
                    ctx.set_source_rgba(1.0, 1.0, 1.0, 0.35)
                    ctx.fill_preserve()

                # Crisp 1.5px white outline
                ctx.set_source_rgba(1.0, 1.0, 1.0, 0.90)
                ctx.set_line_width(1.5)
                ctx.stroke()

                # Centered white keycap legend
                ext = ctx.text_extents(key.label)
                tx = kx + (kw - ext.width) / 2.0 - ext.x_bearing
                ty = ky + (kh - ext.height) / 2.0 - ext.y_bearing
                ctx.set_source_rgba(1.0, 1.0, 1.0, 0.95)
                ctx.move_to(tx, ty)
                ctx.show_text(key.label)

                cur_x += key.width_u * u

        # Tiny minimal recording status dot at top-right of overlay
        dot_x = self._overlay_w - 6.0
        dot_y = 6.0
        ctx.arc(dot_x, dot_y, 3.5, 0, 2 * math.pi)
        if self._is_recording:
            ctx.set_source_rgba(1.0, 0.2, 0.2, 0.95)
        else:
            ctx.set_source_rgba(1.0, 1.0, 1.0, 0.25)
        ctx.fill()

        return False
