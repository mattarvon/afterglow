"""Per-song EQ: measures a song's tonal balance as it plays and works out small corrections.

It listens to the music on its way INTO the EQ, never the microphone, and stores only ten numbers per song.
"""
import array, cmath, json, math, os, select, subprocess, threading, time
from pathlib import Path

import engine as E

SONGS = Path.home() / ".local/share/afterglow/songs.json"
RATE, N, CHUNK = 48000, 4096, 12000             # one 85 ms look every quarter second
# Typical level of each octave band in finished rock/pop masters, in dB relative to 1 kHz. A starting point:
# it drifts toward the average of your own songs as more are measured.
TYPICAL = [-3.0, 4.5, 5.0, 3.5, 2.0, 0.0, -2.0, -4.0, -8.0, -16.0]
PRIOR_SONGS, STRENGTH, LIMIT = 15, 0.5, 3.0
START, FULL = 6.0, 40.0                         # seconds heard before correcting at all / fully

_TW = {2 ** k: [cmath.exp(-2j * math.pi * i / 2 ** k) for i in range(2 ** (k - 1))] for k in range(1, 13)}
_WIN = [0.5 - 0.5 * math.cos(2 * math.pi * i / N) for i in range(N)]
_BINS = [(max(1, math.ceil(f / math.sqrt(2) * N / RATE)), min(N // 2, math.ceil(f * math.sqrt(2) * N / RATE))) for f in E.FREQS]


def fft(x):
    n = len(x)
    if n == 1:
        return x
    e, o = fft(x[::2]), fft(x[1::2])
    m = [a * b for a, b in zip(_TW[n], o)]
    return [a + b for a, b in zip(e, m)] + [a - b for a, b in zip(e, m)]


def band_power(samples):
    s = fft([a * w / 32768 for a, w in zip(samples, _WIN)])
    p = [abs(c) ** 2 for c in s[:N // 2]]
    return [sum(p[a:b]) for a, b in _BINS]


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

    def __init__(self, heard):
        super().__init__(daemon=True)
        self.heard, self.key, self.node, self.proc = heard, None, None, None
        try:
            self.songs = json.loads(SONGS.read_text())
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
        if self.proc:
            self.proc.kill(); self.proc.wait(); self.proc = None

    def _open(self):
        # dont-reconnect: if the EQ goes away this must end, not fall back to the microphone
        self.proc = subprocess.Popen(
            ["parec", "-d", E.NODE + ".monitor", "--format=s16le", f"--rate={RATE}", "--channels=1", "--raw",
             "--latency-msec=250", "--property=node.dont-reconnect=true", "--property=media.name=afterglow-listen"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        os.set_blocking(self.proc.stdout.fileno(), False)

    def run(self):
        cur = node = None
        total, secs, since, last, buf = [0.0] * 10, 0.0, 0.0, 0.0, b""
        while True:
            key = self.key
            if key != cur or self.node != node:
                if cur and secs >= START:
                    self.save()
                if self.node != node or not key:
                    self._stop()
                old = self.songs.get(key)
                secs = min(old["secs"], 180.0) if old else 0.0
                total = [10 ** (d / 10) * secs for d in old["levels"]] if old else [0.0] * 10
                gain = None
                cur, node, since, last, buf = key, self.node, time.monotonic(), secs, b""
            if not key or not node:
                time.sleep(0.3); continue
            if not self.proc:
                self._open()
            if not select.select([self.proc.stdout], [], [], 0.5)[0]:
                continue
            data = self.proc.stdout.read(65536)
            if not data:                                # EQ restarted or went away
                self._stop(); time.sleep(1); continue
            buf += data
            if len(buf) < CHUNK * 2:
                continue
            frame, buf = buf[:N * 2], buf[CHUNK * 2:]
            if time.monotonic() - since < 2.5:          # the title can change slightly before the sound does
                continue
            pw = band_power(array.array("h", frame))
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
