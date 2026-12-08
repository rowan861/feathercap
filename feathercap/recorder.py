"""Zero-lag Intel VA-API hardware video recorder and MP4 muxer."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional

from .audio import IsolatedAudioCapture
from .config import DEFAULT_VAAPI_DEVICE, OUTPUT_DIR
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


class HardwareRecorder:
    """Manages GPU-accelerated VA-API video capture + isolated window audio."""

    def __init__(
        self,
        window: WindowInfo,
        fps: int = 60,
        qp: int = 24,
        scale_mode: str = "native",
        output_dir: Path = OUTPUT_DIR,
    ) -> None:
        self.window = window
        self.fps = fps
        self.qp = qp
        self.scale_mode = scale_mode
        self.output_dir = output_dir

        self._is_recording = False
        self._temp_dir: Optional[tempfile.TemporaryDirectory[str]] = None
        self._video_proc: Optional[subprocess.Popen[bytes]] = None
        self._audio_capture: Optional[IsolatedAudioCapture] = None
        self._video_tmp: Optional[Path] = None
        self._audio_tmp: Optional[Path] = None
        self._final_path: Optional[Path] = None

    @property
    def is_recording(self) -> bool:
        return self._is_recording

    def toggle(self) -> bool:
        """Toggle recording state. Returns new recording state."""
        if self._is_recording:
            self.stop()
            return False
        self.start()
        return True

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

        # 1. Start per-window isolated audio capture
        self._audio_capture = IsolatedAudioCapture(
            pid=self.window.pid,
            app_class=self.window.app_class,
            output_m4a=self._audio_tmp,
        )
        audio_ok = self._audio_capture.start()

        # 2. Start zero-lag VA-API video capture
        if shutil.which("gpu-screen-recorder"):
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
            # Fallback: ffmpeg x11grab + h264_vaapi on /dev/dri/renderD128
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
        self._is_recording = True

        audio_msg = (
            f"Isolated audio stream(s): {self._audio_capture.active_streams}"
            if audio_ok
            else "No active audio stream for PID yet (video only)"
        )
        print(f"[FeatherCap] Recording STARTED -> {self._final_path}")
        print(f"[FeatherCap] {audio_msg}")
        _notify("Recording Started", f"{self.window.title}\n{audio_msg}")

    def stop(self) -> Optional[Path]:
        """Stop recording, finalize MP4, and mux isolated audio."""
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
            if has_audio:
                mux_cmd = [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(self._video_tmp),
                    "-i",
                    str(self._audio_tmp),
                    "-c",
                    "copy",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(self._final_path),
                ]
                res = subprocess.run(mux_cmd, capture_output=True)
                if res.returncode == 0 and self._final_path.exists():
                    saved_path = self._final_path
                else:
                    shutil.move(str(self._video_tmp), str(self._final_path))
                    saved_path = self._final_path
            else:
                shutil.move(str(self._video_tmp), str(self._final_path))
                saved_path = self._final_path

        if self._temp_dir is not None:
            self._temp_dir.cleanup()
            self._temp_dir = None

        if saved_path:
            print(f"[FeatherCap] Saved recording -> {saved_path}")
            _notify("Recording Saved", str(saved_path))
        return saved_path
