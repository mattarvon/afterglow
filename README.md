# Afterglow

Music controls and a live EQ for Linux, Windows and Mac. It controls whatever is already playing (Spotify, YouTube and
most players) and shapes the sound on its way to your ears.

- 12 presets, each with a reason behind it. Default: Rock.
- Suggests an EQ for every artist by blending settings for their genres, and applies it automatically.
- **Keep** locks in a setting for one artist or a whole genre. **Back to auto** undoes that.
- **Tune to each song** measures a song's balance as it plays and corrects it by up to 3 dB. Songs are remembered.
- Explains in a sentence what each control does and why it's set that way.
- Draggable 10-band curve, plus bass, treble and stereo width. Save your own presets.
- Live spectrum behind the curve shows the music as you hear it, EQ included. Turn it off from the tray icon.
- Lowers the level automatically to make room for boosts, so the EQ doesn't cause clipping.
- Warns when an app drops the earbuds to call quality, with a one-click fix.

## Install on Windows

1. Install [Equalizer APO](https://sourceforge.net/projects/equalizerapo/). When it lists your sound outputs, tick the
   ones you listen on, and restart Windows when it asks.
2. Download `AfterglowSetup.exe` from this repo's **Releases** page and run it. Windows may warn that it doesn't
   recognise the app, because it isn't signed: choose **More info**, then **Run anyway**.

Works with any output, not just Bluetooth. If you already had Equalizer APO settings, they're kept: the app tells you
they're also active and offers to use only its own (saving yours as `config.before-afterglow.txt`).
If something's wrong, look at `%LOCALAPPDATA%\Afterglow\data\log.txt`.

From version 0.4 the app keeps itself up to date: it downloads new versions in the background, checks each file against
GitHub's record of it, and installs when you click **Update** or next open the app. Your settings are kept. To stop
this, untick **Update automatically** in the tray icon's menu.

## Install on a Mac

Needs macOS 14.2 or later. Works with the **Spotify** and **Apple Music** apps. Players in a browser get the EQ, but not
the song info, controls or per-artist settings.

1. Check your chip under Apple menu > About This Mac, then download `Afterglow-AppleSilicon.dmg` (M1 or newer) or
   `Afterglow-Intel.dmg` from this repo's **Releases** page. Open it and drag Afterglow to Applications.
2. Open Afterglow. macOS will block it, because it isn't signed with a paid Apple developer account. Go to
   System Settings > Privacy & Security, scroll down and choose **Open Anyway**.
3. Play some music and allow both requests: hearing the system's sound (for the EQ) and controlling your music app.

If you miss a request, the app shows a button that opens the right settings page. On a Mac the EQ stops when you quit
the app; closing the window keeps it running in the menu bar. After installing a new version, macOS may ask again.
If something's wrong, look at `~/Library/Application Support/Afterglow/log.txt`.

## Install on Linux

Needs PipeWire with WirePlumber 0.5+, `pipewire-pulse`, PyQt6, and `plasma-browser-integration` for artist and artwork from browsers.

    gh repo clone mattarvon/afterglow ~/Projects/afterglow
    cd ~/Projects/afterglow
    ./install.sh

It checks for anything missing first. To update later: `git pull && ./install.sh`, then quit and reopen the app.

To bring your presets, kept settings and measured songs from another computer, copy `~/.config/afterglow/state.json`
and `~/.local/share/afterglow/songs.json` across while the app is closed. On Windows they go in
`%APPDATA%\Afterglow\state.json` and `%LOCALAPPDATA%\Afterglow\data\songs.json`.

Connect your earbuds first: the installer uses whichever Bluetooth audio device is connected and remembers it.
To switch to a different pair, run `./install.sh AA:BB:CC:DD:EE:FF` (find the address with `bluetoothctl devices`).

## Files

- `engine.py`: EQ maths, presets, artist list, saved settings
- `sound_linux.py`, `sound_windows.py`, `sound_mac.py`: the EQ, player and volume on each system
- `mac/tap.mm`: the Mac EQ itself; `mac/build.sh` builds the app
- `windows/`, `.github/`: the Windows installer, and tests that play real sound through a virtual sound card
- `listen.py`: per-song measurement and correction
- `why.py`: the explanations
- `update.py`: finds and installs new versions
- `suggest.py`: genre lookup and per-artist suggestions
- `afterglow.py`: the window
- `tests/`: `test_afterglow.py` and `test_linux.py` run anywhere on Linux with `QT_QPA_PLATFORM=offscreen`

On Linux and Windows the EQ keeps working when the app is closed. Artist matching needs the app running (it stays in the tray).

## Privacy

To find genres, the app sends the name of the artist you're playing to [MusicBrainz](https://musicbrainz.org), once per
artist, and remembers the answer. Turn this off from the tray icon with **Look up genres online**.

The installed app asks GitHub whether there is a new version when it opens and every six hours.

Song tuning listens only to the music going into the EQ, never the microphone. No audio is saved: just ten level
readings per song, with its name, in `songs.json` on your computer.
