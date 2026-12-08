"""60% ANSI mechanical keyboard renderer for video compositing (recording-only)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Tuple

import cairo
from evdev import ecodes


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

# Precompute all keycodes that actually appear in the 60% layout
LAYOUT_KEYCODES: FrozenSet[int] = frozenset(
    code
    for row in ANSI_60_LAYOUT
    for key in row
    for code in key.codes
    if code >= 0
)


def _rounded_rect(
    ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float
) -> None:
    r = min(r, w / 2.0, h / 2.0)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


class KeyboardFrameRenderer:
    """Renders transparent BGRA frames of the 60% ANSI keyboard with caching."""

    def __init__(self, target_video_width: int) -> None:
        self.unit_px = max(24, min(42, int(target_video_width * 0.024)))
        self.gap_px = max(3, int(self.unit_px * 0.12))
        self.pad_px = 6

        # Even dimensions for clean YUV/VA-API compositing
        w = int(15.0 * self.unit_px + 2 * self.pad_px)
        h = int(5.0 * self.unit_px + 2 * self.pad_px)
        self.width = w + (w % 2)
        self.height = h + (h % 2)

        self._surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, self.width, self.height)
        self._cache: Dict[FrozenSet[int], bytes] = {}

    def render_bgra(self, pressed: FrozenSet[int]) -> bytes:
        """Return BGRA raw frame bytes for the given pressed keycodes."""
        relevant = pressed & LAYOUT_KEYCODES
        cached = self._cache.get(relevant)
        if cached is not None:
            return cached

        ctx = cairo.Context(self._surface)
        ctx.set_operator(cairo.OPERATOR_SOURCE)
        ctx.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)

        u = float(self.unit_px)
        gap = float(self.gap_px)
        pad = float(self.pad_px)
        radius = max(3.0, u * 0.14)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(max(8.5, u * 0.29))

        for row_idx, row in enumerate(ANSI_60_LAYOUT):
            cur_x = pad
            cur_y = pad + row_idx * u
            for key in row:
                kw = key.width_u * u - gap
                kh = u - gap
                kx = cur_x + gap * 0.5
                ky = cur_y + gap * 0.5

                is_pressed = any(c in relevant for c in key.codes if c >= 0)
                _rounded_rect(ctx, kx, ky, kw, kh, radius)

                if is_pressed:
                    ctx.set_source_rgba(1.0, 1.0, 1.0, 0.35)
                    ctx.fill_preserve()

                ctx.set_source_rgba(1.0, 1.0, 1.0, 0.90)
                ctx.set_line_width(1.5)
                ctx.stroke()

                ext = ctx.text_extents(key.label)
                tx = kx + (kw - ext.width) / 2.0 - ext.x_bearing
                ty = ky + (kh - ext.height) / 2.0 - ext.y_bearing
                ctx.set_source_rgba(1.0, 1.0, 1.0, 0.95)
                ctx.move_to(tx, ty)
                ctx.show_text(key.label)

                cur_x += key.width_u * u

        self._surface.flush()
        data = bytes(self._surface.get_data())
        if len(self._cache) < 512:
            self._cache[relevant] = data
        return data
