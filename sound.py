"""Picks the sound system for this computer. Both modules offer the same functions."""
import sys

if sys.platform == "win32":
    from sound_windows import Capture, Worker, persist, read_audio, read_player, setup
else:
    from sound_linux import Capture, Worker, persist, read_audio, read_player, setup
