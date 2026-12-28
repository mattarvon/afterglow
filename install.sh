#!/bin/sh
# Adds Afterglow to the app launcher and starts its EQ at login.
# Usage: ./install.sh [bluetooth-address]   (default: the earbuds connected right now)
set -e
here=$(cd "$(dirname "$0")" && pwd)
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
[ -z "$1" ] || (cd "$here" && python3 -c 'import engine as e, sys; e.use_device(sys.argv[1]); e.atomic_write(e.DEVICE, e.EARBUDS + "\n")' "$1")
(cd "$here" && python3 -c 'import engine as e, sys
if not e.find_device(): sys.exit("Connect your Bluetooth earbuds first, then run this again.")
e.save_state(e.load_state())')
systemctl --user enable filter-chain
systemctl --user restart filter-chain
echo "Installed. Open Afterglow from the app launcher."
