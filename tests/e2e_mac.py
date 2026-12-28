"""Real sound on a real Mac: plays tones to a virtual sound card (BlackHole) and records what comes out the far end."""
import array, atexit, math, os, subprocess, sys, threading, time, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sounddevice as sd
import engine as E, listen as L, sound_mac as S
TONES, RATE = [62, 250, 1000, 4000, 12000], 48000
w = wave.open("tones.wav", "wb"); w.setnchannels(2); w.setsampwidth(2); w.setframerate(RATE)
one = array.array("h", (int(sum(2500 * math.sin(2 * math.pi * f * i / RATE) for f in TONES)) for i in range(RATE) for _ in "lr"))
w.writeframes(one.tobytes() * 240); w.close()


def level(x, f):
    n = len(x); k = 2 * math.pi * f / RATE
    return 20 * math.log10(max(1e-9, 2 * math.hypot(sum(v * math.cos(k * i) for i, v in enumerate(x)), sum(v * math.sin(k * i) for i, v in enumerate(x))) / n))


def cable():
    d = next(i for i, d in enumerate(sd.query_devices()) if "BlackHole" in d["name"] and d["max_input_channels"])
    x = sd.rec(int(RATE * 1.6), samplerate=RATE, channels=2, device=d, blocking=True)
    return [float(v) for v in x[-RATE:, 0]]


def show(name, rec):
    """Middle of three recordings: these shared machines sometimes stutter, which lowers one of them. All three are printed."""
    runs = [[level(x, f) for f in TONES] for x in (rec, cable(), cable())]
    r = [round(sorted(t)[1], 1) for t in zip(*runs)]; off = max(max(t) - min(t) for t in zip(*runs))
    print(f"{name:12}", r, f"recordings differ by up to {off:.1f} dB", flush=True); return r


def until(what, ok, secs=20):
    end = time.time() + secs
    while time.time() < end:
        if ok(): return
        time.sleep(0.2)
    raise SystemExit(f"FAILED waiting for {what}: {S.tap.info}")


print(sd.query_devices(), "default out:", sd.query_devices(kind="output")["name"])
assert S.setup() is None
until("helper", lambda: S.tap.status()); time.sleep(1); print(S.read_audio()); assert S.tap.info["state"] == "idle", "should rest while nothing plays"
song = subprocess.Popen(["afplay", "tones.wav"]); atexit.register(song.kill); S.persist(E.PRESETS["Flat"], True)
until("the EQ to go live", lambda: S.read_audio()["active"]); time.sleep(1); flat = show("flat", cable())
v = E.PRESETS["Darkwave"]; S.persist(v, True); time.sleep(1); eq = show("eq", cable())
bad = []
for f, a, b in zip(TONES, flat, eq):
    i = min(range(len(E.GRID)), key=lambda k: abs(math.log(E.GRID[k] / f))); want = E.response(v)[i] + E.preamp_db(v)
    print(f"{f:6} Hz  wanted {want:+.1f}  output {b - a:+.1f}"); bad += [f] if abs(b - a - want) > 0.6 else []
assert not bad, f"the EQ doesn't match at {bad}"
S.persist(v, False); time.sleep(1); off = show("eq off", cable()); assert all(abs(a - b) < 0.3 for a, b in zip(off, flat))
got = threading.Event(); L.SONGS = Path("songs-test.json"); ear = L.Listener(lambda k: got.set()); ear.start(); ear.set("a | b", "x")
S.persist(v, True); assert got.wait(15), "listener heard nothing"; time.sleep(3); print("listener", ear.songs)
near = [ear.songs["a | b"]["levels"][E.FREQS.index(f)] for f in (62, 250, 1000, 4000)]; assert max(near) - min(near) < 1, "the listener should hear the music before the EQ"
ear.set(None, None)
wk = S.Worker(); wk.start(); before = S.read_audio()["volume"]; wk.volume(37); time.sleep(1.5); print("volume", before, "->", S.read_audio()["volume"])
if before is not None: assert S.read_audio()["volume"] == 37; wk.volume(before); time.sleep(1)
# if the helper dies, the original sound must come back by itself, and the EQ after it
real, S.HELPER = S.HELPER, Path("/usr/bin/true"); S.tap.proc.kill(); time.sleep(1); raw = [round(level(cable(), f), 1) for f in TONES]; print("helper dead ", raw); S.HELPER = real; assert all(abs(a - b) < 0.5 for a, b in zip(raw, flat)), "sound changed level or vanished"
until("the EQ to return", lambda: S.read_audio()["active"], 45); time.sleep(1); again = show("restarted", cable()); assert all(abs(a - b) < 0.6 for a, b in zip(again, eq))
song.kill(); until("rest when the music stops", lambda: S.tap.info["state"] == "idle", 25)
a = subprocess.run(["pmset", "-g", "assertions"], capture_output=True, text=True).stdout; print("\n".join(x for x in a.splitlines() if "coreaudiod" in x) or "nothing keeps the Mac awake")
print("real sound test passed")
