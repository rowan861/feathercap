"""Cross-compositor window discovery and overlay positioning (KDE KWin, Hyprland, X11)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class WindowInfo:
    """Represents a capturable application window."""

    win_id: str
    title: str
    app_class: str
    pid: int
    x: int
    y: int
    width: int
    height: int
    minimized: bool = False

    @property
    def region_str(self) -> str:
        """Return WxH+X+Y geometry string."""
        return f"{max(2, self.width)}x{max(2, self.height)}+{self.x}+{self.y}"


def detect_session_backend() -> str:
    """Detect active desktop/compositor backend."""
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
        return "hyprland"
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    if "kde" in desktop or "plasma" in desktop:
        if shutil.which("qdbus6") or shutil.which("qdbus"):
            return "kwin"
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "x11":
        return "x11"
    if shutil.which("qdbus6") or shutil.which("qdbus"):
        return "kwin"
    return "x11"


def _qdbus_bin() -> str:
    return shutil.which("qdbus6") or shutil.which("qdbus") or "qdbus6"


def _list_windows_kwin() -> List[WindowInfo]:
    """Query open windows from KWin via temporary D-Bus script."""
    marker = f"FEATHERCAP_WINS_{int(time.time() * 1000)}"
    js = f"""
var out = [];
var wins = workspace.windowList();
for (var i = 0; i < wins.length; i++) {{
    var w = wins[i];
    if (w.desktopWindow || w.specialWindow) continue;
    var g = w.frameGeometry;
    if (g.width < 20 || g.height < 20) continue;
    out.push({{
        id: String(w.internalId),
        caption: String(w.caption),
        resourceClass: String(w.resourceClass),
        pid: Number(w.pid),
        x: Math.round(g.x),
        y: Math.round(g.y),
        w: Math.round(g.width),
        h: Math.round(g.height),
        minimized: Boolean(w.minimized)
    }});
}}
print("{marker}:" + JSON.stringify(out));
"""
    qdbus = _qdbus_bin()
    script_name = "feathercap_list_windows"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        script_path = f.name

    try:
        subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "unloadScript", script_name],
            capture_output=True,
        )
        subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "loadScript", script_path, script_name],
            capture_output=True,
            check=True,
        )
        subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "start"],
            capture_output=True,
            check=True,
        )
        time.sleep(0.12)
    finally:
        subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "unloadScript", script_name],
            capture_output=True,
        )
        try:
            os.unlink(script_path)
        except OSError:
            pass

    session_type = os.environ.get("XDG_SESSION_TYPE", "wayland").lower()
    unit = "plasma-kwin_x11" if session_type == "x11" else "plasma-kwin_wayland"
    res = subprocess.run(
        ["journalctl", "--user", "-u", unit, "-n", "40", "--no-pager", "-o", "cat"],
        capture_output=True,
        text=True,
    )
    raw_items = []
    for line in reversed(res.stdout.splitlines()):
        if marker in line:
            payload = line.split(f"{marker}:", 1)[1].strip()
            raw_items = json.loads(payload)
            break

    windows: List[WindowInfo] = []
    for item in raw_items:
        cls = item.get("resourceClass", "")
        if "feathercap" in cls.lower():
            continue
        windows.append(
            WindowInfo(
                win_id=item["id"],
                title=item.get("caption") or cls or "Untitled",
                app_class=cls or "unknown",
                pid=int(item.get("pid", 0)),
                x=int(item.get("x", 0)),
                y=int(item.get("y", 0)),
                width=int(item.get("w", 0)),
                height=int(item.get("h", 0)),
                minimized=bool(item.get("minimized", False)),
            )
        )
    return windows


def _list_windows_hyprland() -> List[WindowInfo]:
    """Query open windows from Hyprland."""
    res = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, check=True)
    clients = json.loads(res.stdout)
    windows: List[WindowInfo] = []
    for c in clients:
        if not c.get("mapped", True):
            continue
        at = c.get("at", [0, 0])
        size = c.get("size", [0, 0])
        cls = c.get("class", "")
        if "feathercap" in cls.lower():
            continue
        windows.append(
            WindowInfo(
                win_id=str(c.get("address", "")),
                title=c.get("title") or cls or "Untitled",
                app_class=cls or "unknown",
                pid=int(c.get("pid", 0)),
                x=int(at[0]),
                y=int(at[1]),
                width=int(size[0]),
                height=int(size[1]),
                minimized=False,
            )
        )
    return windows


def _list_windows_x11() -> List[WindowInfo]:
    """Query open windows on X11 via wmctrl."""
    if not shutil.which("wmctrl"):
        return []
    res = subprocess.run(["wmctrl", "-lpGx"], capture_output=True, text=True)
    windows: List[WindowInfo] = []
    for line in res.stdout.splitlines():
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        win_id, _desk, pid_s, x_s, y_s, w_s, h_s, wm_class, title = parts
        if "feathercap" in wm_class.lower():
            continue
        windows.append(
            WindowInfo(
                win_id=win_id,
                title=title.strip() or wm_class,
                app_class=wm_class.split(".")[0],
                pid=int(pid_s),
                x=int(x_s),
                y=int(y_s),
                width=int(w_s),
                height=int(h_s),
                minimized=False,
            )
        )
    return windows


def list_windows() -> List[WindowInfo]:
    """Return all currently open application windows for the active compositor."""
    backend = detect_session_backend()
    try:
        if backend == "hyprland":
            return _list_windows_hyprland()
        if backend == "kwin":
            return _list_windows_kwin()
        return _list_windows_x11()
    except Exception:
        return []


def position_overlay_kwin(
    overlay_title: str, x: int, y: int, width: int, height: int
) -> None:
    """Position and pin the overlay window on KDE Plasma (Wayland/X11) via KWin Scripting."""
    if detect_session_backend() != "kwin":
        return
    qdbus = _qdbus_bin()
    safe_title = json.dumps(overlay_title)
    js = f"""
var wins = workspace.windowList();
for (var i = 0; i < wins.length; i++) {{
    var w = wins[i];
    if (String(w.caption) === {safe_title}) {{
        w.keepAbove = true;
        w.skipTaskbar = true;
        w.skipPager = true;
        w.skipSwitcher = true;
        w.noBorder = true;
        w.onAllDesktops = true;
        w.frameGeometry = {{ x: {int(x)}, y: {int(y)}, width: {int(width)}, height: {int(height)} }};
        break;
    }}
}}
"""
    script_name = "feathercap_pin_overlay"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        script_path = f.name
    try:
        subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "unloadScript", script_name],
            capture_output=True,
        )
        subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "loadScript", script_path, script_name],
            capture_output=True,
        )
        subprocess.run([qdbus, "org.kde.KWin", "/Scripting", "start"], capture_output=True)
        time.sleep(0.08)
    finally:
        subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "unloadScript", script_name],
            capture_output=True,
        )
        try:
            os.unlink(script_path)
        except OSError:
            pass
