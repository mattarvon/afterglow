"""Real sound on a real Windows machine: plays tones through a virtual sound card with Equalizer APO on it, and checks
(1) what comes out matches the curve, and (2) the app knows whether it is listening before or after the EQ."""
import array, math, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, listen as L, sound_windows as S
import pyaudiowpatch as pa

S.setup()
a = S.read_audio(); print(a)
print("config:", S.config_dir(), S._active_lines((S.config_dir() / "config.txt").read_bytes()))
assert a["eq"] and a["active"], "Equalizer APO is not attached"
TONES = [62, 250, 1000, 4000, 12000]


def level(buf, rate, f):            # one frequency's level, by correlation
    n = len(buf); w = 2 * math.pi * f / rate
    re_, im = sum(x * math.cos(w * i) for i, x in enumerate(buf)), sum(x * math.sin(w * i) for i, x in enumerate(buf))
    return 20 * math.log10(max(1e-9, 2 * math.hypot(re_, im) / n / 32768))


class Player:
    def __init__(self):
        self.p, self.i = pa.PyAudio(), 0
        d = self.p.get_default_wasapi_device(d_out=True) if hasattr(self.p, "get_default_wasapi_device") else self.p.get_default_output_device_info()
        self.rate, self.ch = int(d["defaultSampleRate"]), 2
        self.tab = [int(sum(2500 * math.sin(2 * math.pi * f * i / self.rate) for f in TONES)) for i in range(self.rate)]
        self.s = self.p.open(format=pa.paInt16, channels=2, rate=self.rate, output=True, output_device_index=d["index"], frames_per_buffer=960, stream_callback=self.cb)
    def cb(self, _, n, *__):
        out = array.array("h")
        for k in range(n): v = self.tab[(self.i + k) % self.rate]; out.append(v); out.append(v)
        self.i += n; return out.tobytes(), pa.paContinue


def tap():
    c, buf, end = S.Capture(), b"", time.time() + 2.5
    while time.time() < end: buf += c.read() or b""
    rate = c.rate; c.close(); x = array.array("h", buf); return x[-rate:], rate


def cable():                        # the far end of the virtual cable: exactly what headphones would get
    p = pa.PyAudio()
    d = next(p.get_device_info_by_index(i) for i in range(p.get_device_count())
             if "CABLE Output" in p.get_device_info_by_index(i)["name"] and p.get_device_info_by_index(i)["hostApi"] == p.get_host_api_info_by_type(pa.paWASAPI)["index"]
             and not p.get_device_info_by_index(i).get("isLoopbackDevice"))
    rate, ch = int(d["defaultSampleRate"]), int(d["maxInputChannels"])
    s = p.open(format=pa.paInt16, channels=ch, rate=rate, input=True, input_device_index=d["index"], frames_per_buffer=1024)
    x = array.array("h")
    for _ in range(int(2.2 * rate / 1024)): x.frombytes(s.read(1024, exception_on_overflow=False))
    s.close(); p.terminate(); return x[0::ch][-rate:], rate


play = Player(); time.sleep(1)
S.persist(E.PRESETS["Flat"], True); time.sleep(1.5)
flat_t, flat_c = tap(), cable()
v = E.PRESETS["Darkwave"]; S.persist(v, True); time.sleep(1.5)
eq_t, eq_c = tap(), cable()
# tones are the same on both sides, so widening does not change them
want = {}
for f in TONES:
    i = min(range(len(E.GRID)), key=lambda k: abs(math.log(E.GRID[k] / f))); want[f] = E.response(v)[i] + E.preamp_db(v)
ok, heard = True, []
for f in TONES:
    out = level(*eq_c, f) - level(*flat_c, f); ear = level(*eq_t, f) - level(*flat_t, f); heard.append(abs(ear - want[f]) < 0.6)
    print(f"{f:6} Hz  wanted {want[f]:+.1f}  output {out:+.1f}  listener {ear:+.1f}"); ok &= abs(out - want[f]) < 0.6
print("listener hears the EQ:", heard, "| app thinks:", a["hears_eq"])
assert ok, "the EQ at the output does not match the curve"
assert all(heard) == a["hears_eq"] and any(heard) == a["hears_eq"], "the app is wrong about where it is listening"

S.persist(v, False); time.sleep(1)
off = cable(); assert all(abs(level(*off, f) - level(*flat_c, f)) < 0.6 for f in TONES), "EQ off still changes the sound"
# the real listener thread, start to finish
got = threading.Event(); L.SONGS = Path("songs-test.json"); ear = L.Listener(lambda k: got.set()); ear.start(); ear.set("a | b", a["eq"])
assert got.wait(15), "listener heard nothing"; ear.set(None, a["eq"]); time.sleep(1.5); print("listener:", ear.songs)
w = S.Worker(); w.start(); w.volume(37); time.sleep(1); assert S.read_audio()["volume"] == 37, "volume"; w.volume(100)
print("real sound test passed")
