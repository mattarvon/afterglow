"""Listens for dropouts: a steady tone through the EQ must come out steady. Compares with no EQ helper at all."""
import array, atexit, math, os, subprocess, sys, time, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np, sounddevice as sd
import engine as E, sound_mac as S
R = 48000
w = wave.open("tone.wav", "wb"); w.setnchannels(2); w.setsampwidth(2); w.setframerate(R)
w.writeframes(array.array("h", (int(8000 * math.sin(2 * math.pi * 1000 * i / R)) for i in range(R) for _ in "lr")).tobytes() * 600); w.close()
song = subprocess.Popen(["afplay", "tone.wav"]); atexit.register(song.kill); time.sleep(2)
d = next(i for i, x in enumerate(sd.query_devices()) if "BlackHole" in x["name"])


def listen(name, secs=40):
    over = [0]; got = []
    with sd.InputStream(device=d, channels=2, samplerate=R, blocksize=4096, latency="high", callback=lambda x, n, t, st: (got.append(x[:, 0].copy()), over.__setitem__(0, over[0] + bool(st)))):
        time.sleep(secs)
    x = np.concatenate(got)[R:]
    r = np.abs(x[2:] + x[:-2] - 2 * math.cos(2 * math.pi * 1000 / R) * x[1:-1])       # zero for a perfect 1 kHz tone
    bad = np.flatnonzero(r > 0.004); ev = bad[np.insert(np.diff(bad) > 480, 0, True)] if len(bad) else bad
    q = np.abs(x) < 1e-6; print(f"{name:26} breaks {len(ev):4} in {len(x) / R:.0f}s at {[round(e / R, 2) for e in ev[:14]]}  silent {q.mean() * 100:.2f}%  recorder overruns {over[0]}  load {os.getloadavg()[0]:.1f}", flush=True)


def live():
    for _ in range(100):
        if S.read_audio()["active"]: return
        time.sleep(0.2)
    raise SystemExit("not live")


listen("no helper")
S.persist(E.PRESETS["Flat"], True); S.tap.start(); live(); listen("helper, flat")
S.persist(E.PRESETS["Darkwave"], True); listen("helper, EQ")
print({k: S.tap.info[k] for k in ("rate", "hz")})
os.environ["AG_NODRIFT"] = "1"; S.tap.proc.kill(); time.sleep(4); live(); listen("no drift correction, EQ"); listen("no drift correction, again")
listen("no helper again") if (setattr(S, "HELPER", "/nonexistent"), S.tap.proc.kill()) else None
import suggest as G, urllib.request
try: print(urllib.request.urlopen(urllib.request.Request("https://musicbrainz.org/ws/2/artist?query=sleep&fmt=json&limit=1", headers={"User-Agent": "Afterglow/1.0"}), timeout=15, context=G._trust()).status)
except Exception as e: print("musicbrainz:", repr(e))
