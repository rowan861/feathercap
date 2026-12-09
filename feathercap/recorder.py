"""Zero-lag Intel VA-API hardware video recorder and recording-only overlay compositor."""

from __future__ import annotations

import math
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import FrozenSet, List, Optional, Set, Tuple

from .audio import IsolatedAudioCapture
from .config import DEFAULT_VAAPI_DEVICE, OUTPUT_DIR
from .overlay import KeyboardFrameRenderer
from .windows import WindowInfo


def _qp_to_gsr_preset(qp: int) -> str:
    """Map numeric QP to gpu-screen-recorder quality preset."""
    if qp <= 19:
        return "ultra"
    if qp <= 23:
        return "very_high"
    if qp <= 27:
        return "high"
    return "medium"


def _notify(summary: str, body: str = "") -> None:
    """Send a non-blocking desktop notification if notify-send is installed."""
    if shutil.which("notify-send"):
        subprocess.Popen(
            ["notify-send", "-a", "FeatherCap", summary, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _probe_duration(media_path: Path) -> float:
    """Return media duration in seconds via ffprobe."""
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return max(0.0, float(res.stdout.strip()))
    except ValueError:
        return 0.0


def _probe_video_info(video_path: Path) -> Tuple[int, int, float]:
    """Return (width, height, duration_sec) for a recorded MP4."""
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        capture_output=True,
        text=True,
    )
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    w = int(lines[0]) if len(lines) > 0 and lines[0].isdigit() else 1920
    h = int(lines[1]) if len(lines) > 1 and lines[1].isdigit() else 1080
    try:
        dur = float(lines[2]) if len(lines) > 2 else 1.0
    except ValueError:
        dur = 1.0
    return w, h, max(0.1, dur)


class HardwareRecorder:
    """Manages GPU-accelerated VA-API video capture, isolated audio, and overlay compositing."""

    def __init__(
        self,
        window: WindowInfo,
        fps: int = 60,
        qp: int = 24,
        scale_mode: str = "native",
        include_keyboard: bool = True,
        output_dir: Path = OUTPUT_DIR,
    ) -> None:
        self.window = window
        self.fps = fps
        self.qp = qp
        self.scale_mode = scale_mode
        self.include_keyboard = include_keyboard
        self.output_dir = output_dir

        self._is_recording = False
        self._start_mono = 0.0
        self._lock = threading.Lock()
        self._key_timeline: List[Tuple[float, FrozenSet[int]]] = []
        self._temp_dir: Optional[tempfile.TemporaryDirectory[str]] = None
        self._video_proc: Optional[subprocess.Popen[bytes]] = None
        self._audio_capture: Optional[IsolatedAudioCapture] = None
        self._video_tmp: Optional[Path] = None
        self._audio_tmp: Optional[Path] = None
        self._final_path: Optional[Path] = None
        self.audio_streams: List[int] = []

    @property
    def is_recording(self) -> bool:
        return self._is_recording

    @property
    def elapsed_seconds(self) -> float:
        if not self._is_recording:
            return 0.0
        return max(0.0, time.monotonic() - self._start_mono)

    def record_key_state(self, pressed: Set[int]) -> None:
        """Record timestamped key state for post-capture overlay compositing."""
        if not self._is_recording:
            return
        t = max(0.0, time.monotonic() - self._start_mono)
        snap = frozenset(pressed)
        with self._lock:
            self._key_timeline.append((t, snap))

    def start(self) -> None:
        """Start hardware video encoding and isolated window audio capture."""
        if self._is_recording:
            return

        self.output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self._final_path = self.output_dir / f"feathercap_{ts}.mp4"

        self._temp_dir = tempfile.TemporaryDirectory(prefix="feathercap_")
        tmp_path = Path(self._temp_dir.name)
        self._video_tmp = tmp_path / "video.mp4"
        self._audio_tmp = tmp_path / "audio.m4a"

        # 1. Start zero-lag VA-API video capture first so KMS/VA-API init doesn't offset audio
        use_gsr = bool(shutil.which("gpu-screen-recorder"))
        if use_gsr:
            cmd = [
                "gpu-screen-recorder",
                "-w",
                self.window.region_str,
                "-f",
                str(self.fps),
                "-k",
                "h264",
                "-bm",
                "qp",
                "-q",
                _qp_to_gsr_preset(self.qp),
                "-encoder",
                "gpu",
                "-df",
                "yes",
                "-cursor",
                "yes",
                "-ffmpeg-video-opts",
                "bf=0",
                "-o",
                str(self._video_tmp),
            ]
        else:
            display = os.environ.get("DISPLAY", ":0")
            w = self.window.width - (self.window.width % 2)
            h = self.window.height - (self.window.height % 2)
            vf = "format=nv12,hwupload"
            if self.scale_mode == "720p":
                vf += ",scale_vaapi=w=1280:h=720"
            cmd = [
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
                "-vf",
                vf,
                "-c:v",
                "h264_vaapi",
                "-rc_mode",
                "CQP",
                "-qp",
                str(self.qp),
                "-bf",
                "0",
                str(self._video_tmp),
            ]

        self._video_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        # Wait briefly for gpu-screen-recorder KMS server handshake while draining stderr
        if use_gsr and self._video_proc.stderr is not None:
            ready = threading.Event()
            stderr_pipe = self._video_proc.stderr

            def _drain_gsr_stderr() -> None:
                try:
                    for raw_line in iter(stderr_pipe.readline, b""):
                        line = raw_line.decode("utf-8", errors="ignore")
                        if "using socketpair" in line or "update fps" in line:
                            ready.set()
                except OSError:
                    pass

            threading.Thread(target=_drain_gsr_stderr, daemon=True).start()
            ready.wait(timeout=1.5)

        # 2. Start per-window isolated audio capture + key timeline synced to video start
        with self._lock:
            self._key_timeline = [(0.0, frozenset())]
        self._start_mono = time.monotonic()

        self._audio_capture = IsolatedAudioCapture(
            pid=self.window.pid,
            app_class=self.window.app_class,
            output_m4a=self._audio_tmp,
        )
        audio_ok = self._audio_capture.start()
        self.audio_streams = list(self._audio_capture.active_streams)
        self._is_recording = True

        audio_msg = (
            f"Isolated audio stream(s): {self.audio_streams}"
            if audio_ok
            else "No active audio stream for PID yet (video only)"
        )
        print(f"[FeatherCap] Recording STARTED -> {self._final_path}")
        print(f"[FeatherCap] {audio_msg}")
        _notify("Recording Started", f"{self.window.title}\n{audio_msg}")

    def stop(self) -> Optional[Path]:
        """Stop recording, composite 60% keyboard (if enabled), and mux isolated audio."""
        if not self._is_recording:
            return None

        self._is_recording = False

        if self._video_proc is not None:
            if self._video_proc.poll() is None:
                self._video_proc.send_signal(signal.SIGINT)
            try:
                self._video_proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._video_proc.kill()
            self._video_proc = None

        if self._audio_capture is not None:
            self._audio_capture.stop()
            self._audio_capture = None

        saved_path: Optional[Path] = None
        if self._video_tmp and self._video_tmp.exists() and self._final_path:
            has_audio = (
                self._audio_tmp is not None
                and self._audio_tmp.exists()
                and self._audio_tmp.stat().st_size > 1024
            )
            if self.include_keyboard:
                saved_path = self._composite_keyboard_vaapi(has_audio)
            if saved_path is None:
                saved_path = self._mux_direct(has_audio)

        if self._temp_dir is not None:
            self._temp_dir.cleanup()
            self._temp_dir = None

        if saved_path:
            print(f"[FeatherCap] Saved recording -> {saved_path}")
            _notify("Recording Saved", str(saved_path))
        return saved_path

    def _audio_input_args(self, video_dur: float) -> List[str]:
        """Return ffmpeg input args for audio aligned to video duration."""
        assert self._audio_tmp is not None
        audio_dur = _probe_duration(self._audio_tmp)
        diff = audio_dur - video_dur
        if diff > 0.05:
            return ["-ss", f"{diff:.3f}", "-i", str(self._audio_tmp)]
        if diff < -0.05:
            return ["-itsoffset", f"{-diff:.3f}", "-i", str(self._audio_tmp)]
        return ["-i", str(self._audio_tmp)]

    def _mux_direct(self, has_audio: bool) -> Optional[Path]:
        assert self._video_tmp is not None and self._final_path is not None
        if has_audio and self._audio_tmp is not None:
            video_dur = _probe_duration(self._video_tmp)
            mux_cmd = [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(self._video_tmp),
                *self._audio_input_args(video_dur),
                "-c",
                "copy",
                "-shortest",
                "-movflags",
                "+faststart",
                str(self._final_path),
            ]
            res = subprocess.run(mux_cmd, capture_output=True)
            if res.returncode == 0 and self._final_path.exists():
                return self._final_path
        shutil.move(str(self._video_tmp), str(self._final_path))
        return self._final_path

    def _composite_keyboard_vaapi(self, has_audio: bool) -> Optional[Path]:
        """Composite the 60% ANSI keyboard overlay at bottom-center using VA-API."""
        assert self._video_tmp is not None and self._final_path is not None
        vid_w, _vid_h, dur = _probe_video_info(self._video_tmp)
        renderer = KeyboardFrameRenderer(vid_w)

        with self._lock:
            timeline = list(self._key_timeline)

        total_frames = max(1, int(math.ceil(dur * self.fps)) + 2)
        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-vaapi_device",
            DEFAULT_VAAPI_DEVICE,
            "-i",
            str(self._video_tmp),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgra",
            "-s",
            f"{renderer.width}x{renderer.height}",
            "-r",
            str(self.fps),
            "-i",
            "pipe:0",
        ]
        if has_audio and self._audio_tmp is not None:
            cmd.extend(self._audio_input_args(dur))

        cmd.extend(
            [
                "-filter_complex",
                "[0:v][1:v]overlay=(W-w)/2:H-h-14:shortest=1,format=nv12,hwupload",
                "-c:v",
                "h264_vaapi",
                "-rc_mode",
                "CQP",
                "-qp",
                str(self.qp),
                "-bf",
                "0",
            ]
        )
        if has_audio:
            cmd.extend(["-map", "2:a", "-c:a", "copy", "-shortest"])

        cmd.extend(["-movflags", "+faststart", str(self._final_path)])

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None

        tl_idx = 0
        tl_len = len(timeline)
        current_keys: FrozenSet[int] = frozenset()
        try:
            for frame_idx in range(total_frames):
                t = frame_idx / float(self.fps)
                while tl_idx < tl_len and timeline[tl_idx][0] <= t:
                    current_keys = timeline[tl_idx][1]
                    tl_idx += 1
                proc.stdin.write(renderer.render_bgra(current_keys))
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

        proc.wait()
        if proc.returncode == 0 and self._final_path.exists():
            return self._final_path
        return None
