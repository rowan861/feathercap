#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD_DIR="$SCRIPT_DIR/build"
APPDIR="$BUILD_DIR/FeatherCap.AppDir"
OUT_APPIMAGE="$SCRIPT_DIR/FeatherCap-x86_64.AppImage"
APPIMAGETOOL="${APPIMAGETOOL:-}"

if [[ -z "$APPIMAGETOOL" ]]; then
    if command -v appimagetool >/dev/null 2>&1; then
        APPIMAGETOOL="$(command -v appimagetool)"
    else
        APPIMAGETOOL="/tmp/appimagetool-x86_64.AppImage"
        if [[ ! -x "$APPIMAGETOOL" ]]; then
            echo "[FeatherCap] Downloading appimagetool-x86_64.AppImage..."
            curl -fsSL -L \
                "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage" \
                -o "$APPIMAGETOOL"
            chmod +x "$APPIMAGETOOL"
        fi
    fi
fi

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib/feathercap" \
         "$APPDIR/usr/share/icons/hicolor/scalable/apps" \
         "$APPDIR/usr/share/applications"

cp -r "$SCRIPT_DIR/feathercap" "$APPDIR/usr/lib/feathercap/"
rm -rf "$APPDIR/usr/lib/feathercap/feathercap/__pycache__"

cp "$SCRIPT_DIR/assets/feathercap.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/feathercap.svg"
python3 - "$SCRIPT_DIR/assets/feathercap.svg" "$APPDIR/feathercap.png" <<'PYEOF'
import sys, gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(sys.argv[1], 256, 256, True)
pb.savev(sys.argv[2], "png", [], [])
PYEOF
cp "$APPDIR/feathercap.png" "$APPDIR/.DirIcon"

cat > "$APPDIR/feathercap.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=FeatherCap
Comment=Lightweight GPU-accelerated game recorder with 60% keyboard overlay
Exec=feathercap
Icon=feathercap
Categories=AudioVideo;Recorder;
Terminal=false
StartupNotify=true
X-AppImage-Version=1.0.0
EOF
cp "$APPDIR/feathercap.desktop" "$APPDIR/usr/share/applications/feathercap.desktop"

cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PYTHONPATH="${HERE}/usr/lib/feathercap:${PYTHONPATH:-}"
exec python3 -m feathercap "$@"
EOF
chmod +x "$APPDIR/AppRun"

echo "[FeatherCap] Building AppImage -> $OUT_APPIMAGE"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUT_APPIMAGE"
chmod +x "$OUT_APPIMAGE"

echo "[FeatherCap] Built: $OUT_APPIMAGE"
echo "[FeatherCap] Install with Shelly: shelly install appimage \"$OUT_APPIMAGE\""
