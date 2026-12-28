#!/bin/sh
# Build dist/flare-mi-manager (PyInstaller onedir) and an AppImage around it.
# Requires: uv (or /tmp/opencode/uv-bin/uv), sh, curl (only if appimagetool
# needs downloading). Output: build/flare-mi-manager-x86_64.AppImage
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

UV=$(command -v uv || true)
if [ -z "$UV" ]; then
    UV="$ROOT/../opencode/uv-bin/uv"
fi
export PATH="$(dirname "$UV"):$PATH"

"$UV" sync
"$UV" run pyinstaller packaging/flare-mi-manager.spec --noconfirm --clean

rm -rf build/AppDir
mkdir -p build/AppDir/usr/bin build/AppDir/usr/share/applications \
         build/AppDir/usr/share/icons/hicolor/256x256/apps

cp -r dist/flare-mi-manager build/AppDir/flare-mi-manager
ln -s ../../flare-mi-manager/flare-mi-manager build/AppDir/usr/bin/flare-mi-manager
cp packaging/flare-mi-manager.desktop build/AppDir/usr/share/applications/
cp packaging/flare-mi-manager.desktop build/AppDir/
cp assets/flare-mi-manager.png build/AppDir/flare-mi-manager.png
cp assets/flare-mi-manager.png build/AppDir/usr/share/icons/hicolor/256x256/apps/

cat > build/AppDir/AppRun <<'EOF'
#!/bin/sh
if [ "$#" -eq 0 ]; then
    set -- gui
fi
exec "$APPDIR/flare-mi-manager/flare-mi-manager" "$@"
EOF
chmod +x build/AppDir/AppRun

mkdir -p build/tools
TOOL=build/tools/appimagetool-x86_64.AppImage
if [ ! -x "$TOOL" ]; then
    curl -fL -o "$TOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
    chmod +x "$TOOL"
fi

ARCH=x86_64 "$TOOL" build/AppDir build/flare-mi-manager-x86_64.AppImage
echo "Built: build/flare-mi-manager-x86_64.AppImage"
