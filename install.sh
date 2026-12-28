#!/bin/sh
# Adds Afterglow to the app launcher and starts its EQ at login.
# Usage: ./install.sh [bluetooth-address]   (default: the earbuds connected right now)
set -e
here=$(cd "$(dirname "$0")" && pwd)

# Check for everything the app needs before changing anything
missing=""
[ "$(uname -s)" = Linux ] || { echo "Afterglow needs Linux with PipeWire. It can't run on $(uname -s)."; exit 1; }
for c in python3 pactl parec pw-cli busctl systemctl; do command -v "$c" >/dev/null || missing="$missing $c"; done
python3 -c 'from PyQt6 import QtWidgets, QtNetwork, QtSvg' 2>/dev/null || missing="$missing PyQt6"
systemctl --user cat filter-chain.service >/dev/null 2>&1 || missing="$missing filter-chain.service"
if [ -n "$missing" ]; then
  echo "Missing:$missing"
  echo "Arch / CachyOS:  sudo pacman -S --needed python-pyqt6 qt6-svg pipewire pipewire-audio pipewire-pulse wireplumber libpulse"
  echo "Then run this again."
  exit 1
fi
wp=$(wireplumber --version 2>/dev/null | sed -n 's/.*libwireplumber \([0-9]*\.[0-9]*\).*/\1/p' | tail -1)
case "$wp" in 0.[0-4]) echo "WirePlumber 0.5 or newer is needed (found $wp)."; exit 1;; esac
busctl --user list --no-legend 2>/dev/null | grep -q plasma-browser-integration ||
  echo "Note: for artist names and artwork from Spotify in a browser, install the Plasma Integration browser extension and keep the browser open."

[ -z "$1" ] || (cd "$here" && python3 -c 'import sound_linux as s, sys; s.use_device(sys.argv[1]); s.atomic_write(s.DEVICE, s.EARBUDS + "\n")' "$1")
(cd "$here" && python3 -c 'import engine as e, sound_linux as s, sys
if not s.find_device(): sys.exit("Connect your Bluetooth earbuds first, then run this again.")
st = e.load_state(); e.save_state(st); s.persist(st["values"], st["enabled"])')

apps="$HOME/.local/share/applications"
mkdir -p "$apps"
cat > "$apps/afterglow.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Afterglow
Comment=Music controls and earbud EQ
Exec=python3 "$here/afterglow.py"
Icon=$here/afterglow.svg
Categories=AudioVideo;Audio;
StartupWMClass=afterglow
EOF

systemctl --user enable filter-chain
systemctl --user restart filter-chain
echo "Installed. Open Afterglow from the app launcher."
