"""Per-song EQ: measures a song's tonal balance as it plays and works out small corrections.

It listens to the music on its way INTO the EQ, never the microphone, and stores only ten numbers per song.
"""
import array, cmath, json, math, threading, time

import engine as E
import sound as S

SONGS = E.DATA_DIR / "songs.json"
RATE, N = 48000, 4096             # one 85 ms look every quarter second
# Typical level of each octave band in finished rock/pop masters, in dB relative to 1 kHz. A starting point:
# it drifts toward the average of your own songs as more are measured.
TYPICAL = [-3.0, 4.5, 5.0, 3.5, 2.0, 0.0, -2.0, -4.0, -8.0, -16.0]
PRIOR_SONGS, STRENGTH, LIMIT = 15, 0.5, 3.0
START, FULL = 6.0, 40.0                         # seconds heard before correcting at all / fully

_TW = {2 ** k: [cmath.exp(-2j * math.pi * i / 2 ** k) for i in range(2 ** (k - 1))] for k in range(1, 13)}
_WIN = [0.5 - 0.5 * math.cos(2 * math.pi * i / N) for i in range(N)]


def fft(x):
    n = len(x)
    if n == 1:
        return x
    e, o = fft(x[::2]), fft(x[1::2])
    m = [a * b for a, b in zip(_TW[n], o)]
    return [a + b for a, b in zip(e, m)] + [a - b for a, b in zip(e, m)]


def band_power(samples, rate=RATE):
    s = fft([a * w / 32768 for a, w in zip(samples, _WIN)])
    p = [abs(c) ** 2 for c in s[:N // 2]]
    edge = lambda f: max(1, min(N // 2 - 1, math.ceil(f * N / rate)))
    return [sum(p[edge(f / math.sqrt(2)):max(edge(f / math.sqrt(2)) + 1, edge(f * math.sqrt(2)))]) for f in E.FREQS]


# ---- live spectrum: 48 bars, 25 times a second
BARS = [28 * (17000 / 28) ** (i / 47) for i in range(48)]
_M = 1024
_HANN = [0.5 - 0.5 * math.cos(2 * math.pi * i / _M) for i in range(_M)]


def spectrum(samples, rate=RATE):
    """dB per bar, tilted so typical music looks level. Needs 4096 samples.

    Two looks for the price of one: the last 21 ms for the highs, and 85 ms at a quarter of the rate for the lows.
    Two real signals can share one complex FFT and be separated afterwards."""
    fast = samples[-_M:]
    s = samples[-4 * _M:]
    slow = [(a + b + c + d) / 4 for a, b, c, d in zip(s[0::4], s[1::4], s[2::4], s[3::4])]
    z = fft([complex(a, b) * w for a, b, w in zip(fast, slow, _HANN)])
    out, half = [], 2 ** (0.5 * math.log2(17000 / 28) / 47)
    for f in BARS:
        low = f < 1200
        hz = (rate / 4 if low else rate) / _M
        a, b = f / half / hz, f * half / hz
        k0 = max(1, round(a)); k1 = min(_M // 2 - 1, max(k0, math.ceil(b) - 1))
        if k0 > _M // 2 - 1:
            out.append(-99.0); continue
        p = 0.0
        for k in range(k0, k1 + 1):
            u, v = z[k], z[_M - k].conjugate()
            p += abs((u - v) if low else (u + v)) ** 2
        p *= (b - a) / (k1 - k0 + 1)          # narrow bars share a frequency step; keep their level fair
        out.append(10 * math.log10(p / (32768 * _M / 2) ** 2 + 1e-10) + 1.5 * math.log2(f / 1000))
    return out


def levels(power):
    """Band powers -> dB, centred on the 62 Hz to 8 kHz bands so overall loudness doesn't matter."""
    db = [10 * math.log10(max(p, 1e-12)) for p in power]
    mid = sum(db[1:9]) / 8
    return [d - mid for d in db]


def reference(songs):
    done = [s["levels"] for s in songs.values() if s["secs"] >= FULL]
    base = levels([10 ** (d / 10) for d in TYPICAL])
    n = PRIOR_SONGS + len(done)
    return [(PRIOR_SONGS * b + sum(d[i] for d in done)) / n for i, b in enumerate(base)]


def correction(lv, ref, secs):
    """Gentle on purpose: half of the difference, smoothed over neighbouring bands, at most 3 dB."""
    k = max(0.0, min(1.0, (secs - START) / (FULL - START)))
    diff = [r - m for r, m in zip(ref, lv)]
    out = []
    for i in range(10):
        near = [(diff[j], 2 if j == i else 1) for j in (i - 1, i, i + 1)
                if j == i or 1 <= j <= 8]      # the extremes vary wildly, so they do not sway their neighbours
        d = STRENGTH * sum(x * w for x, w in near) / sum(w for _, w in near)
        # barely boost the extremes (often there is nothing there but noise), and go easy at 8 kHz:
        # plenty of records are dark on purpose
        d = max(-LIMIT, min({0: 0.5, 8: 1.5, 9: 0.5}.get(i, LIMIT), d))
        out.append(round(2 * d * k) / 2 + 0.0)
    return out


def song_key(artist, title):
    return f"{artist.strip().lower()} | {title.strip().lower()}"


class Listener(threading.Thread):
    """Calls heard(key) every couple of seconds while a song is being measured."""

    def __init__(self, heard, seen=None):
        super().__init__(daemon=True)
        self.seen, self.watch = seen, False      # seen(bars) is called for the live spectrum while watch is on
        self.heard, self.key, self.node, self.cap = heard, None, None, None
        self.eq = None          # the EQ in use, when the sound we hear has already been through it
        try:
            self.songs = json.loads(SONGS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.songs = {}

    def set(self, key, node):
        self.key, self.node = key, node

    def adjust(self, key):
        s = self.songs.get(key)
        return correction(s["levels"], reference(self.songs), s["secs"]) if s else [0.0] * 10

    def save(self):
        keep = sorted(self.songs.items(), key=lambda t: -t[1]["at"])[:3000]
        E.atomic_write(SONGS, json.dumps({k: v for k, v in keep if v["secs"] >= START}))

    def _stop(self):
        cap, self.cap = self.cap, None
        if cap:
            cap.close()

    def run(self):
        cur = node = None
        total, secs, since, last, buf, tail, drawn = [0.0] * 10, 0.0, 0.0, 0.0, b"", b"", 0.0
        while True:
            key, watch = self.key, self.watch and self.seen
            if key != cur or self.node != node:
                if cur and secs >= START:
                    self.save()
                if self.node != node or not (key or watch):
                    self._stop()
                old = self.songs.get(key)
                secs = min(old["secs"], 180.0) if old else 0.0
                total = [10 ** (d / 10) * secs for d in old["levels"]] if old else [0.0] * 10
                gain = None
                cur, node, since, last, buf = key, self.node, time.monotonic(), secs, b""
            if not node or not (key or watch):
                self._stop(); tail = b""; time.sleep(0.3); continue
            if not self.cap:
                try:
                    self.cap = S.Capture()
                except Exception as e:
                    print("can't listen:", e); time.sleep(5); continue
            try:
                data = self.cap.read()
            except Exception as e:
                print("listening stopped:", e); data = None
            if data is None:                            # the output changed or went away
                self._stop(); time.sleep(1); continue
            if watch and data:
                tail = (tail + data)[-8192:]
                if len(tail) == 8192 and time.monotonic() - drawn > 0.03:
                    drawn = time.monotonic()
                    try:
                        self.seen(spectrum(array.array("h", tail), self.cap.rate))
                    except RuntimeError:
                        self._stop(); return
            if not key:
                buf = b""; continue
            buf += data
            step = self.cap.rate // 4 * 2
            if len(buf) < max(step, N * 2):
                continue
            frame, buf = buf[:N * 2], buf[step:]
            if time.monotonic() - since < 2.5:          # the title can change slightly before the sound does
                continue
            pw = band_power(array.array("h", frame), self.cap.rate)
            if self.eq:                                 # work out how it sounded before the EQ
                pw = [p / 10 ** (g / 10) for p, g in zip(pw, self.eq)]
            if sum(pw) < 1e-2:                          # silence
                continue
            if gain is None:                            # put old and new measurements on the same scale
                mid = math.exp(sum(math.log(max(p, 1e-12)) for p in pw[1:9]) / 8)
                gain = 0.25 / mid
            total = [t + p * gain for t, p in zip(total, pw)]
            secs += 0.25
            if secs - last >= 2:
                last = secs
                self.songs[key] = {"levels": [round(x, 2) for x in levels(total)], "secs": secs, "at": int(time.time())}
                try:
                    self.heard(key)
                except RuntimeError:
                    self._stop(); return
