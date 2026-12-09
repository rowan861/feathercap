"""Zero-lag Intel VA-API YouTube Live RTMP streamer with isolated window audio."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import List, Optional

from .audio import find_window_sink_inputs
from .config import (
    AUDIO_CHANNELS,
    AUDIO_SAMPLE_RATE,
    DEFAULT_STREAM_BITRATE_KBPS,
    DEFAULT_VAAPI_DEVICE,
    YOUTUBE_RTMP_URL,
)
from .windows import WindowInfo


def _notify(summary: str, body: str = "") -> None:
    if shutil.which("notify-send"):
        subprocess.Popen(
            ["notify-send", "-a", "FeatherCap", summary, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


class YouTubeStreamer:
    """Streams a selected window + isolated PipeWire audio to YouTube Live via VA-API."""

    def __init__(
        self,
        window: WindowInfo,
        stream_key: str,
        fps: int = 60,
        bitrate_kbps: int = DEFAULT_STREAM_BITRATE_KBPS,
        scale_mode: str = "native",
    ) -> None:
        self.window = window
        self.stream_key = stream_key.strip()
        self.fps = fps
        self.bitrate_kbps = bitrate_kbps
        self.scale_mode = scale_mode

        self._is_streaming = False
        self._start_mono = 0.0
        self._temp_dir: Optional[tempfile.TemporaryDirectory[str]] = None
        self._video_proc: Optional[subprocess.Popen[bytes]] = None
        self._parec_proc: Optional[subprocess.Popen[bytes]] = None
        self._mux_proc: Optional[subprocess.Popen[bytes]] = None
        self.audio_streams: List[int] = []
        self.last_error: str = ""

    @property
    def is_streaming(self) -> bool:
        if self._is_streaming and self._mux_proc is not None and self._mux_proc.poll() is not None:
            self._is_streaming = False
        return self._is_streaming

    @property
    def elapsed_seconds(self) -> float:
        if not self._is_streaming:
            return 0.0
        return max(0.0, time.monotonic() - self._start_mono)

    def start(self) -> None:
        """Start hardware VA-API FLV stream + isolated window audio to YouTube RTMP."""
        if self._is_streaming:
            return
        if not self.stream_key:
            raise ValueError("YouTube Stream Key cannot be empty.")

        self.last_error = ""
        rtmp_url = f"{YOUTUBE_RTMP_URL}/{self.stream_key}"
        streams = find_window_sink_inputs(self.window.pid, self.window.app_class)
        self.audio_streams = streams

        if shutil.which("gpu-screen-recorder"):
            self._temp_dir = tempfile.TemporaryDirectory(prefix="feathercap_yt_")
            fifo_path = Path(self._temp_dir.name) / "video.flv"
            os.mkfifo(fifo_path)

            mux_cmd = [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-thread_queue_size",
                "512",
                "-f",
                "flv",
                "-i",
                str(fifo_path),
            ]

            pass_fds = ()
            audio_r_fd: Optional[int] = None
            if streams:
                r_fd, w_fd = os.pipe()
                audio_r_fd = r_fd
                parec_cmd = [
                    "parec",
                    f"--monitor-stream={streams[0]}",
                    f"--rate={AUDIO_SAMPLE_RATE}",
                    f"--channels={AUDIO_CHANNELS}",
                    "--format=s16le",
                    "--latency-msec=20",
                ]
                self._parec_proc = subprocess.Popen(
                    parec_cmd,
                    stdout=w_fd,
                    stderr=subprocess.DEVNULL,
                )
                os.close(w_fd)
                mux_cmd.extend(
                    [
                        "-thread_queue_size",
                        "512",
                        "-f",
                        "s16le",
                        "-ar",
                        str(AUDIO_SAMPLE_RATE),
                        "-ac",
                        str(AUDIO_CHANNELS),
                        "-i",
                        f"/dev/fd/{r_fd}",
                    ]
                )
                pass_fds = (r_fd,)
            else:
                mux_cmd.extend(
                    [
                        "-f",
                        "lavfi",
                        "-i",
                        f"anullsrc=r={AUDIO_SAMPLE_RATE}:cl=stereo",
                    ]
                )

            mux_cmd.extend(
                [
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-shortest",
                    "-f",
                    "flv",
                    rtmp_url,
                ]
            )

            self._mux_proc = subprocess.Popen(
                mux_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                pass_fds=pass_fds,
            )
            if audio_r_fd is not None:
                os.close(audio_r_fd)

            gsr_cmd = [
                "gpu-screen-recorder",
                "-w",
                self.window.region_str,
                "-f",
                str(self.fps),
                "-k",
                "h264",
                "-bm",
                "cbr",
                "-q",
                str(self.bitrate_kbps),
                "-keyint",
                "2",
                "-encoder",
                "gpu",
                "-df",
                "no",
                "-fm",
                "cfr",
                "-cursor",
                "yes",
                "-ffmpeg-video-opts",
                "bf=0",
                "-c",
                "flv",
                "-o",
                str(fifo_path),
            ]
            self._video_proc = subprocess.Popen(
                gsr_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            if self._video_proc.stderr is not None:
                gsr_err = self._video_proc.stderr

                def _drain() -> None:
                    try:
                        for _ in iter(gsr_err.readline, b""):
                            pass
                    except OSError:
                        pass

                threading.Thread(target=_drain, daemon=True).start()
        else:
            display = os.environ.get("DISPLAY", ":0")
            w = self.window.width - (self.window.width % 2)
            h = self.window.height - (self.window.height % 2)
            vf = "format=nv12,hwupload"
            if self.scale_mode == "720p":
                vf += ",scale_vaapi=w=1280:h=720"

            mux_cmd = [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-vaapi_device",
                DEFAULT_VAAPI_DEVICE,
                "-f",
                "x11grab",
                "-framerate",
                str(self.fps),
                "-video_size",
                f"{w}x{h}",
                "-i",
                f"{display}+{self.window.x},{self.window.y}",
            ]
            if streams:
                mux_cmd.extend(["-f", "pulse", "-i", f"monitor-stream={streams[0]}"])
            else:
                mux_cmd.extend(["-f", "lavfi", "-i", f"anullsrc=r={AUDIO_SAMPLE_RATE}:cl=stereo"])

            mux_cmd.extend(
                [
                    "-vf",
                    vf,
                    "-c:v",
                    "h264_vaapi",
                    "-b:v",
                    f"{self.bitrate_kbps}k",
                    "-maxrate",
                    f"{self.bitrate_kbps}k",
                    "-bufsize",
                    f"{self.bitrate_kbps * 2}k",
                    "-g",
                    str(self.fps * 2),
                    "-bf",
                    "0",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-f",
                    "flv",
                    rtmp_url,
                ]
            )
            self._mux_proc = subprocess.Popen(
                mux_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )

        self._start_mono = time.monotonic()
        self._is_streaming = True

        if self._mux_proc.stderr is not None:
            mux_err = self._mux_proc.stderr

            def _watch_err() -> None:
                try:
                    msg = mux_err.read().decode("utf-8", errors="ignore").strip()
                    if msg:
                        self.last_error = msg.splitlines()[-1]
                except OSError:
                    pass

            threading.Thread(target=_watch_err, daemon=True).start()

        audio_msg = (
            f"Isolated audio stream(s): {self.audio_streams}"
            if self.audio_streams
            else "No active audio stream (silent audio track)"
        )
        print(f"[FeatherCap] YouTube Live STARTED ({self.bitrate_kbps} kbps)")
        print(f"[FeatherCap] {audio_msg}")
        _notify("YouTube Live Started", f"{self.window.title}\n{audio_msg}")

    def stop(self) -> None:
        """Cleanly stop streaming."""
        if not self._is_streaming and self._mux_proc is None:
            return
        self._is_streaming = False

        for proc in (self._video_proc, self._parec_proc, self._mux_proc):
            if proc is not None and proc.poll() is None:
                proc.send_signal(signal.SIGINT)
        for proc in (self._video_proc, self._parec_proc, self._mux_proc):
            if proc is not None:
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()

        self._video_proc = None
        self._parec_proc = None
        self._mux_proc = None

        if self._temp_dir is not None:
            self._temp_dir.cleanup()
            self._temp_dir = None

        print("[FeatherCap] YouTube Live STOPPED")
        _notify("YouTube Live Stopped", self.window.title)
