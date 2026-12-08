"""Per-window isolated audio capture using PipeWire / PulseAudio (pactl + parec)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Set

from .config import AUDIO_BITRATE, AUDIO_CHANNELS, AUDIO_SAMPLE_RATE


def get_pid_tree(root_pid: int) -> Set[int]:
    """Return root_pid and all its descendant PIDs by scanning /proc."""
    if root_pid <= 0:
        return set()

    children_map: Dict[int, List[int]] = {}
    try:
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="ignore") as f:
                    data = f.read()
                rparen = data.rfind(")")
                if rparen == -1:
                    continue
                fields = data[rparen + 2 :].split()
                ppid = int(fields[1])
                children_map.setdefault(ppid, []).append(pid)
            except (OSError, ValueError, IndexError):
                continue
    except OSError:
        return {root_pid}

    tree: Set[int] = set()
    stack = [root_pid]
    while stack:
        cur = stack.pop()
        if cur in tree:
            continue
        tree.add(cur)
        stack.extend(children_map.get(cur, []))
    return tree


def find_window_sink_inputs(pid: int, app_class: str = "") -> List[int]:
    """Find PulseAudio/PipeWire sink-input indices belonging to the target window."""
    pid_tree = get_pid_tree(pid)
    res = subprocess.run(
        ["pactl", "-f", "json", "list", "sink-inputs"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []

    try:
        inputs = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []

    matched: List[int] = []
    app_lower = app_class.lower().strip()

    for item in inputs:
        idx = item.get("index")
        if idx is None:
            continue
        props = item.get("properties", {})
        stream_pid_str = props.get("application.process.id")
        if stream_pid_str and str(stream_pid_str).isdigit():
            if int(stream_pid_str) in pid_tree:
                matched.append(int(idx))
                continue

        # Fallback for Wine/Proton/Flatpak where process tree may be reparented
        if app_lower:
            app_name = str(props.get("application.name", "")).lower()
            binary = str(props.get("application.process.binary", "")).lower()
            if app_lower in app_name or app_lower in binary:
                matched.append(int(idx))

    return matched


class IsolatedAudioCapture:
    """Records ONLY the PipeWire/PulseAudio sink-input(s) of the selected window."""

    def __init__(self, pid: int, app_class: str, output_m4a: Path) -> None:
        self._pid = pid
        self._app_class = app_class
        self._output_m4a = output_m4a
        self._parec_procs: List[subprocess.Popen[bytes]] = []
        self._ffmpeg_proc: Optional[subprocess.Popen[bytes]] = None
        self.active_streams: List[int] = []

    def start(self) -> bool:
        """Start isolated audio capture. Returns True if a matching stream was found."""
        streams = find_window_sink_inputs(self._pid, self._app_class)
        if not streams:
            return False

        self.active_streams = streams
        # Use the primary sink-input (or first matching stream) for zero-overhead capture
        idx = streams[0]
        parec_cmd = [
            "parec",
            f"--monitor-stream={idx}",
            f"--rate={AUDIO_SAMPLE_RATE}",
            f"--channels={AUDIO_CHANNELS}",
            "--format=s16le",
            "--latency-msec=20",
        ]
        ffmpeg_cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            str(AUDIO_CHANNELS),
            "-i",
            "pipe:0",
            "-c:a",
            "aac",
            "-b:a",
            AUDIO_BITRATE,
            str(self._output_m4a),
        ]

        parec = subprocess.Popen(
            parec_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        ffmpeg = subprocess.Popen(
            ffmpeg_cmd,
            stdin=parec.stdout,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if parec.stdout:
            parec.stdout.close()

        self._parec_procs.append(parec)
        self._ffmpeg_proc = ffmpeg
        return True

    def stop(self) -> None:
        """Cleanly terminate parec and finalize AAC audio file."""
        for p in self._parec_procs:
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
        for p in self._parec_procs:
            try:
                p.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                p.kill()
        self._parec_procs.clear()

        if self._ffmpeg_proc is not None:
            try:
                self._ffmpeg_proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self._ffmpeg_proc.kill()
            self._ffmpeg_proc = None
