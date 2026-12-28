#!/bin/bash
# Builds dist/Afterglow-<chip>.dmg on a Mac.
set -euo pipefail
cd "$(dirname "$0")/.."; arch=$(uname -m); version=$(python3 -c "import engine; print(engine.VERSION)")
[ "$arch" = arm64 ] && chip=AppleSilicon || chip=Intel
clang++ -std=c++17 -O2 -Wall -fobjc-arc -target "$arch-apple-macos14.2" mac/tap.mm -o afterglow-tap \
  -framework CoreAudio -framework AudioToolbox -framework Foundation
python3 mac/make_icon.py; iconutil -c icns afterglow.iconset -o afterglow.icns
pyinstaller --noconfirm --clean --windowed --name Afterglow --icon afterglow.icns --osx-bundle-identifier io.github.mattarvon.afterglow \
  --add-data afterglow.svg:. --add-data check.svg:. --add-binary afterglow-tap:. --hidden-import sound_mac --collect-data certifi afterglow.py
plist=dist/Afterglow.app/Contents/Info.plist
put() { plutil -replace "$1" -string "$2" "$plist"; }
put NSAudioCaptureUsageDescription "Afterglow needs to hear your music to apply the EQ. Nothing is recorded or saved."
put NSAppleEventsUsageDescription "Afterglow shows and controls what Spotify or Apple Music is playing."
put CFBundleShortVersionString "$version"; put CFBundleVersion "$version"; put LSMinimumSystemVersion 14.2
codesign --force --deep -s - dist/Afterglow.app; codesign --verify --deep --strict dist/Afterglow.app
rm -rf dist/dmg; mkdir dist/dmg; cp -R dist/Afterglow.app dist/dmg/; ln -s /Applications dist/dmg/Applications
hdiutil create -quiet -ov -volname Afterglow -srcfolder dist/dmg -format UDZO "dist/Afterglow-$chip.dmg"
ls -la dist/*.dmg
