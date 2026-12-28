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
    q = np.abs(x) < 1e-6; print(f"{name:26} breaks {len(ev):4} in {len(x) / R:.0f}s at {[round(float(e) / R, 1) for e in ev[:8]]}  silent {q.mean() * 100:.2f}%  recorder overruns {over[0]}  load {os.getloadavg()[0]:.1f}", flush=True)


def live():
    for _ in range(100):
        if S.read_audio()["active"]: return
        time.sleep(0.2)
    raise SystemExit("not live")


S.persist(E.PRESETS["Darkwave"], True); real, off = S.HELPER, Path("/usr/bin/true"); S.HELPER = off; S.tap.start()


def swap(helper, frames="1024"):
    os.environ["AFTERGLOW_FRAMES"] = frames; S.HELPER = helper
    if S.tap.proc: S.tap.proc.kill()
    time.sleep(3)
    if helper == real: live(); time.sleep(1); print("frames", S.tap.info["frames"])


for _ in range(3):
    swap(off); listen("no helper", 21); swap(real, "512"); listen("EQ, 512 frames", 21); swap(real); listen("EQ, 1024 frames", 21)

