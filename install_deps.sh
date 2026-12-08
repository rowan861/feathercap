#!/usr/bin/env bash
set -euo pipefail

echo "[FeatherCap] Installing CachyOS / Arch Linux dependencies..."
sudo pacman -S --needed --noconfirm \
    python \
    python-gobject \
    python-cairo \
    python-evdev \
    gtk3 \
    ffmpeg \
    pipewire-pulse \
    libpulse \
    libva-intel-driver \
    intel-media-driver \
    libnotify \
    gpu-screen-recorder

echo "[FeatherCap] Ensuring user '$USER' is in input, video, and render groups..."
sudo usermod -aG input,video,render "$USER"

echo "[FeatherCap] Done! If you were newly added to the 'input' group, log out and back in."
