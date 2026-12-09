# FeatherCap

A lightweight, near-zero-overhead GPU-accelerated game recorder for **Arch / CachyOS Linux** (KDE Plasma Wayland, Hyprland, and X11), built for low-end Intel integrated graphics (e.g., **Intel UHD Comet Lake-U**) with a real-time **transparent 60% ANSI keyboard overlay**.

## Features

- **Instant Window Picker**: Launches a minimal dark-themed window picker (using KWin Scripting on KDE Plasma Wayland/X11, `hyprctl` on Hyprland, or `wmctrl` on X11) to select the exact game window and capture strictly its bounds.
- **Per-Window Isolated Audio**: Walks `/proc` to match the selected window's PID tree (including Wine/Proton child processes) and captures **only** its PipeWire/PulseAudio stream via `pactl` + `parec --monitor-stream` — muting Discord, browsers, and desktop notifications from your recording.
- **Zero-Lag Intel VA-API Encoding**: Uses `gpu-screen-recorder` (KMS/DRM zero-copy + `h264_vaapi` on `/dev/dri/renderD128` with CQP rate control, 60 FPS, and 0 B-frames) or `ffmpeg` `h264_vaapi` fallback so CPU usage stays under 5%.
- **YouTube Live Streaming**: Switch Mode to **YouTube Live**, paste your YouTube stream key (saved securely with `0600` permissions in `~/.config/feathercap/config.json`), pick a CBR bitrate (`2500`–`9000` kbps), and stream directly via VA-API FLV + isolated per-window audio (`-c:v copy`).
- **Transparent 60% Mechanical Keyboard Overlay**:
  - Anchored to the bottom-center of the selected game window.
  - Click-through, borderless, always-on-top GTK3 + Cairo RGBA overlay.
  - Standard 61-key 60% ANSI layout with 1.5px crisp white outlines, white legends, and 100% transparent key interiors.
  - Zero-latency raw input via `/dev/input/event*` (`evdev`) — lights up pressed keys with 35% white fill even while the game has exclusive focus.
- **Global Hotkey (`F9`)**: Press `F9` anywhere to start/stop recording cleanly. Final MP4s are muxed with `+faststart` and saved to `~/Videos/feathercap_YYYY-MM-DD_HH-MM-SS.mp4`.

## Installation (CachyOS / Arch Linux)

### 1. Install Dependencies

Using `pacman`:

```bash
sudo pacman -S --needed \
  python python-gobject python-cairo python-evdev gtk3 \
  ffmpeg pipewire-pulse libpulse intel-media-driver libva-intel-driver \
  libnotify gpu-screen-recorder
```

Or if `gpu-screen-recorder` is on AUR for your Arch setup, use `paru`:

```bash
paru -S --needed \
  python python-gobject python-cairo python-evdev gtk3 \
  ffmpeg pipewire-pulse libpulse intel-media-driver libva-intel-driver \
  libnotify gpu-screen-recorder
```

*(Optional for X11 fallback window listing: `sudo pacman -S wmctrl`)*

Or simply run the included script:

```bash
./install_deps.sh
```

### 2. Configure Permissions (`evdev` & VA-API)

Reading `/dev/input/event*` without `sudo` requires membership in the `input` group, and VA-API hardware encoding uses `video` and `render`:

```bash
sudo usermod -aG input,video,render "$USER"
```

**Important:** Log out and log back in (or reboot) for group changes to take effect. Verify with:

```bash
groups
ls -l /dev/dri/renderD128
```

## Usage

### Option A: Build & Install AppImage via Shelly (CachyOS)

```bash
cd feathercap
chmod +x build_appimage.sh
./build_appimage.sh
shelly install appimage ./FeatherCap-x86_64.AppImage
```

Launch from your KDE Plasma Application Launcher (**FeatherCap**) or via CLI:

```bash
shelly run FeatherCap-x86_64
```

### Option B: Run Directly from Source

```bash
cd feathercap
chmod +x feathercap.py
./feathercap.py
```

1. **Select your game window** (e.g., *Super Animal Royale*) from the picker dialog and click **Attach & Launch Overlay**.
2. The transparent 60% keyboard overlay appears at the bottom-center of the game window.
3. Press **`F9`** at any time to start recording. A small red dot appears on the top-right of the overlay (and a desktop notification fires).
4. Press **`F9`** again to stop recording. Your MP4 is saved to `~/Videos/`.
5. Press `Ctrl+C` in the terminal to close FeatherCap.

## Architecture

- `feathercap/windows.py` — Cross-compositor window discovery (KDE KWin D-Bus Scripting, Hyprland, X11) and overlay pinning.
- `feathercap/picker.py` — Instant GTK3 window-picker dialog.
- `feathercap/input_evdev.py` — Multi-keyboard `/dev/input/event*` reader and `F9` hotkey handler.
- `feathercap/overlay.py` — Click-through Cairo RGBA 60% ANSI keyboard overlay.
- `feathercap/audio.py` — `/proc` PID-tree resolver + `pactl`/`parec --monitor-stream` isolated audio recorder.
- `feathercap/recorder.py` — Hardware VA-API video recorder (`gpu-screen-recorder` / `ffmpeg`) and zero-copy MP4 muxer.

## License

MIT — see [LICENSE](LICENSE).
