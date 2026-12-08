"""Zero-latency raw keyboard input listener using Linux evdev (/dev/input/event*)."""

from __future__ import annotations

import selectors
import threading
from typing import Callable, Dict, List, Optional, Set

import evdev
from evdev import ecodes


def find_keyboard_devices() -> List[evdev.InputDevice]:
    """Return all accessible evdev devices that look like keyboards."""
    keyboards: List[evdev.InputDevice] = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
            caps = dev.capabilities()
            if ecodes.EV_KEY not in caps:
                dev.close()
                continue
            keys = set(caps[ecodes.EV_KEY])
            # Must have standard letter keys and space to qualify as a keyboard
            if ecodes.KEY_A in keys and ecodes.KEY_SPACE in keys:
                keyboards.append(dev)
            else:
                dev.close()
        except (PermissionError, OSError):
            continue
    return keyboards


class EvdevKeyboardListener:
    """Reads raw key press/release events from all keyboards in a background thread."""

    def __init__(
        self,
        hotkey_code: int = ecodes.KEY_F9,
        on_keys_changed: Optional[Callable[[Set[int]], None]] = None,
        on_hotkey: Optional[Callable[[], None]] = None,
    ) -> None:
        self._hotkey_code = hotkey_code
        self._on_keys_changed = on_keys_changed
        self._on_hotkey = on_hotkey

        self._lock = threading.Lock()
        self._pressed: Set[int] = set()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._devices: Dict[int, evdev.InputDevice] = {}

    @property
    def pressed_keys(self) -> Set[int]:
        """Return a snapshot of currently pressed evdev keycodes."""
        with self._lock:
            return set(self._pressed)

    def start(self) -> int:
        """Start listening on all detected keyboards. Returns count of opened devices."""
        devices = find_keyboard_devices()
        if not devices:
            raise PermissionError(
                "No accessible keyboard devices found in /dev/input/event*. "
                "Ensure your user is in the 'input' group: sudo usermod -aG input $USER"
            )
        self._devices = {dev.fd: dev for dev in devices}
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="evdev-listener", daemon=True)
        self._thread.start()
        return len(self._devices)

    def stop(self) -> None:
        """Stop the background listener and close evdev file descriptors."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        for dev in self._devices.values():
            try:
                dev.close()
            except OSError:
                pass
        self._devices.clear()

    def _run_loop(self) -> None:
        sel = selectors.DefaultSelector()
        for fd, dev in self._devices.items():
            sel.register(fd, selectors.EVENT_READ, data=dev)

        try:
            while not self._stop_event.is_set():
                events = sel.select(timeout=0.1)
                for key, _ in events:
                    dev: evdev.InputDevice = key.data
                    try:
                        for ev in dev.read():
                            if ev.type != ecodes.EV_KEY:
                                continue
                            # value: 1 = press, 0 = release, 2 = repeat
                            if ev.value == 1:
                                changed = False
                                with self._lock:
                                    if ev.code not in self._pressed:
                                        self._pressed.add(ev.code)
                                        changed = True
                                if ev.code == self._hotkey_code and self._on_hotkey:
                                    self._on_hotkey()
                                if changed and self._on_keys_changed:
                                    self._on_keys_changed(self.pressed_keys)
                            elif ev.value == 0:
                                changed = False
                                with self._lock:
                                    if ev.code in self._pressed:
                                        self._pressed.discard(ev.code)
                                        changed = True
                                if changed and self._on_keys_changed:
                                    self._on_keys_changed(self.pressed_keys)
                    except (BlockingIOError, OSError):
                        continue
        finally:
            sel.close()
