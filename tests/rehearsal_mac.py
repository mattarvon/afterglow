"""The built app on a real Mac desktop with Apple Music playing a tagged song."""
import json, os, random, shutil, struct, subprocess, sys, time, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, sound_mac as S
here = Path("rehearsal").resolve(); here.mkdir(exist_ok=True)
print("before Music opens:", S.osa(S.READ)); assert subprocess.run(["pgrep", "-x", "Music"]).returncode, "asking must not open Music"
w = wave.open(str(here / "s.wav"), "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000); lo = 0.0; out = bytearray()
for i in range(48000 * 100):
    lo += 0.02 * (random.uniform(-1, 1) - lo); out += struct.pack("<h", int(max(-1, min(1, lo * 5 + random.uniform(-.02, .02))) * 20000))
w.writeframes(bytes(out)); w.close(); subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(here / "s.wav"), str(here / "s.m4a")], check=True)
from mutagen.mp4 import MP4, MP4Cover
from PyQt6.QtGui import QColor, QImage
im = QImage(300, 300, QImage.Format.Format_RGB32); im.fill(QColor("#7a4fb0")); im.save(str(here / "c.png"))
t = MP4(str(here / "s.m4a")); t["\xa9nam"], t["\xa9ART"], t["\xa9alb"], t["covr"] = "Dragonaut é", "Sleep", "Holy Mountain", [MP4Cover((here / "c.png").read_bytes(), MP4Cover.FORMAT_PNG)]; t.save()
subprocess.run(["open", "-g", "-a", "Music"]); time.sleep(12)
r = subprocess.run(["osascript", "-e", f'tell application "Music" to play POSIX file "{here / "s.m4a"}"'], capture_output=True, text=True, timeout=60); print("play:", r)
p = None
for n in range(30):
    time.sleep(1); p = S.read_player()
    if p and p["playing"]: break
    if n % 10 == 0: print("waiting:", S.osa(S.READ), flush=True)
print("player:", p); music = bool(p and p["playing"])
if music:
    assert (p["title"], p["artist"]) == ("Dragonaut é", "Sleep") and 95e6 < p["length"] < 105e6 and p["art"]
    k = S.Worker(); k.start(); k.media(p, "PlayPause"); time.sleep(2); assert not S.read_player()["playing"]
    k.media(p, "PlayPause"); time.sleep(2); assert S.read_player()["playing"]
    k.media(p, "SetPosition", 5_000_000); time.sleep(2); pos = S.read_player()["pos"]; print("position", pos); assert 5e6 < pos < 12e6
app = Path("dist/Afterglow.app/Contents/MacOS/Afterglow").resolve(); r = subprocess.run([str(app), "--shot", str(here / "app.png"), "55"], timeout=150)
print("exit", r.returncode, "\nlog:", (E.DATA_DIR / "log.txt").read_text()); songs = (E.DATA_DIR / "songs.json"); print("songs:", songs.read_text() if songs.exists() else None)
print("genres:", (E.DATA_DIR / "genres.json").read_text()[:300] if (E.DATA_DIR / "genres.json").exists() else None)
assert (here / "app.png").exists() and not subprocess.run(["pgrep", "-x", "afterglow-tap"]).stdout, "helper left behind"
assert music, "Music didn't play here, so the player and song tuning weren't tested"
assert songs.exists(), "the app didn't measure the song"; print("rehearsal passed")
