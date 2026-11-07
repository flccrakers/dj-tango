#!/usr/bin/env bash
# Build dist/TangoMilongaManager-<version>-<arch>.dmg (run on macOS, from any dir).
#
# Env vars (all optional):
#   PYTHON           interpreter (default .venv/bin/python)
#   TARGET_ARCH      arm64 | x86_64 | universal2 (default: native; universal2 needs universal wheels)
#   SIGN_IDENTITY    "Developer ID Application: Name (TEAMID)"; default is ad-hoc signing ("-")
#   NOTARY_PROFILE   keychain profile created with `xcrun notarytool store-credentials`;
#                    when set (and SIGN_IDENTITY is real), the dmg is notarized and stapled
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
VERSION="$("$PY" -c 'import re;print(re.search(r"version\s*=\s*\"([^\"]+)\"",open("pyproject.toml").read()).group(1))')"
ARCH="${TARGET_ARCH:-$(uname -m)}"
IDENTITY="${SIGN_IDENTITY:--}"
APP=dist/TangoMilongaManager.app
DMG="dist/TangoMilongaManager-${VERSION}-${ARCH}.dmg"

# 1. .icns from the 1024 px master (sips + iconutil ship with macOS)
ICONSET=build/dj-tango.iconset
rm -rf "$ICONSET"; mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s packaging/assets/dj-tango-1024.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) packaging/assets/dj-tango-1024.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o packaging/assets/dj-tango.icns

# 2. .app bundle
TARGET_ARCH="${TARGET_ARCH:-}" "$PY" -m PyInstaller packaging/dj_tango.spec --clean --noconfirm

# 3. sign (inside-out, hardened runtime)
if [ "$IDENTITY" = "-" ]; then
  codesign --deep --force --sign - "$APP"
else
  codesign --deep --force --timestamp --options runtime \
    --entitlements packaging/macos/entitlements.plist --sign "$IDENTITY" "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"
fi

# 4. dmg with /Applications shortcut
STAGE=build/dmg; rm -rf "$STAGE" "$DMG"; mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "Tango Milonga Manager" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
[ "$IDENTITY" != "-" ] && codesign --force --timestamp --sign "$IDENTITY" "$DMG"

# 5. notarize + staple
if [ -n "${NOTARY_PROFILE:-}" ] && [ "$IDENTITY" != "-" ]; then
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi

shasum -a 256 "$DMG" > "$DMG.sha256"
echo "Built $DMG"
