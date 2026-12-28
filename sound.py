"""Picks the sound system for this computer. Each module offers the same functions."""
import sys

if sys.platform == "win32":
    from sound_windows import Capture, Worker, persist, read_audio, read_player, setup
elif sys.platform == "darwin":
    from sound_mac import Capture, Worker, persist, read_audio, read_player, setup
else:
    from sound_linux import Capture, Worker, persist, read_audio, read_player, setup
