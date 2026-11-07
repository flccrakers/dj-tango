#!/usr/bin/env bash
# Build dist/tango-milonga-manager_<version>_<arch>.deb (run on Linux, from any dir).
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
VERSION="$("$PY" -c 'import re;print(re.search(r"version\s*=\s*\"([^\"]+)\"",open("pyproject.toml").read()).group(1))')"
ARCH="$(dpkg --print-architecture)"
PKG=tango-milonga-manager
STAGE="build/deb/${PKG}_${VERSION}_${ARCH}"

"$PY" -m PyInstaller packaging/dj_tango.spec --clean --noconfirm

rm -rf "build/deb"
mkdir -p "$STAGE/DEBIAN" "$STAGE/opt/$PKG" "$STAGE/usr/bin" \
         "$STAGE/usr/share/applications" "$STAGE/usr/share/icons/hicolor/512x512/apps"
cp -r dist/TangoMilongaManager/. "$STAGE/opt/$PKG/"
ln -s "/opt/$PKG/TangoMilongaManager" "$STAGE/usr/bin/$PKG"
cp packaging/linux/$PKG.desktop "$STAGE/usr/share/applications/"
cp packaging/assets/dj-tango.png "$STAGE/usr/share/icons/hicolor/512x512/apps/$PKG.png"

SIZE=$(du -sk "$STAGE" | cut -f1)
cat > "$STAGE/DEBIAN/control" <<CTL
Package: $PKG
Version: $VERSION
Section: sound
Priority: optional
Architecture: $ARCH
Installed-Size: $SIZE
Maintainer: dj-tango <noreply@example.com>
Depends: libc6, libgl1, libxkbcommon-x11-0, libxcb-cursor0, libpulse0
Description: Tango Milonga Manager
 Desktop application to prepare and play tango milongas.
CTL
cat > "$STAGE/DEBIAN/postinst" <<'S'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null && update-desktop-database -q || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
exit 0
S
chmod 755 "$STAGE/DEBIAN/postinst"

OUT="dist/${PKG}_${VERSION}_${ARCH}.deb"
dpkg-deb --root-owner-group --build "$STAGE" "$OUT"
sha256sum "$OUT" > "$OUT.sha256"
echo "Built $OUT"
