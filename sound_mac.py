"""Mac sound: our own small helper (mac/tap.mm) for the EQ, Spotify and Apple Music for the player."""
import json, platform, queue, subprocess, tempfile, threading, time
from pathlib import Path

import engine as E

HELPER = Path(__file__).resolve().with_name("afterglow-tap")
PRIVACY = "x-apple.systempreferences:com.apple.preference.security?Privacy_"
APPS = ("Spotify", "Music")
_seen = {"playing": False, "denied": None}


def setup():
    v = tuple(int(x) for x in (platform.mac_ver()[0] or "0").split(".")[:2])
    if v < (14, 2):
        return "Afterglow needs macOS 14.2 or later, because older versions can't share the system's sound with an EQ."
    if not HELPER.exists():
        return "Part of Afterglow is missing. Please download it again."
    tap.start()


# ---- the EQ helper -----------------------------------------------------------------------
def eq_line(v, enabled=True):
    v = v if enabled else E.P()
    s = [("low", E.BASS_HZ, E.SHELF_Q, v["bass"]), ("high", E.TREBLE_HZ, E.SHELF_Q, v["treble"])]
    s += [("peak", f, E.BAND_Q, g) for f, g in zip(E.FREQS, v["bands"])]
    s = [x for x in s if abs(x[3]) > 0.01]
    return " ".join([f"eq {10 ** (E.preamp_db(v) / 20):.6f} {v['width']:.4f} {len(s)}", *(f"{k} {f} {q} {g:.3f}" for k, f, q, g in s)])


class Tap:
    """Keeps the helper running. It stops by itself when this app does, and macOS then plays the original sound."""

    def __init__(self):
        self.proc, self.line, self.info, self.at, self.ears = None, None, {}, 0.0, []
        self.lock, self.started = threading.Lock(), False

    def start(self):
        if not self.started:
            self.started = True
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        wait = 1
        while True:
            began = time.monotonic()
            try:
                p = subprocess.Popen([str(HELPER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            except OSError as e:
                print("the EQ helper won't start:", e); time.sleep(30); continue
            with self.lock:
                self.proc = p
            if self.line:
                self.send(self.line)
            threading.Thread(target=self._status, args=(p,), daemon=True).start()
            while data := p.stdout.read(16384):
                for q in list(self.ears):
                    try:
                        q.put_nowait(data)
                    except queue.Full:
                        pass
            print("the EQ helper stopped:", p.wait()); self.info = {}
            wait = 1 if time.monotonic() - began > 60 else min(60, wait * 2)
            time.sleep(wait)

    def _status(self, p):
        for raw in p.stderr:
            try:
                new = json.loads(raw)
            except ValueError:
                print("helper:", raw.decode("utf-8", "replace").strip()); continue
            if (new["state"], new["error"]) != (self.info.get("state"), self.info.get("error")):
                print("EQ:", new["state"], new["error"])
            self.info, self.at = new, time.monotonic()

    def send(self, line):
        with self.lock:
            try:
                self.proc.stdin.write(line.encode() + b"\n")
            except (AttributeError, OSError, ValueError):
                pass            # not running: the last EQ is sent again when it starts

    def status(self):
        return self.info if time.monotonic() - self.at < 5 else {}


tap = Tap()


def persist(values, enabled):
    line = eq_line(values, enabled)
    if line != tap.line:
        tap.line = line
        tap.send(line)


def read_audio():
    out = {"eq": None, "volume": None, "active": False, "call": False, "hears_eq": False, "status": "Starting", "problem": "", "fix": ""}
    i = tap.status()
    if not i:
        return out
    out.update(eq=i["uid"] or None, volume=i["volume"], active=i["state"] == "live", status=i["name"] or "No sound output found")
    # Bluetooth drops to a low rate while something uses the headset's microphone
    out["call"] = bool(i["bluetooth"] and 0 < i["hz"] <= 24000)
    if out["call"]:
        out["problem"], out["fix"] = "An app is using the headset's mic, so everything plays in call quality. Pick another mic in that app.", "Sound settings"
    elif _seen["playing"] and not i["proven"] and i["others"]:
        out["problem"], out["fix"] = ("macOS isn't letting Afterglow hear your music yet, so the EQ is off. Allow it under Screen & System Audio "
                                      "Recording, then reopen Afterglow."), "Open settings"
    elif _seen["denied"]:
        out["problem"], out["fix"] = f"Afterglow isn't allowed to see what {_seen['denied']} is playing. Turn it on under Automation.", "Allow control"
    return out


# ---- player ------------------------------------------------------------------------------
# running() is checked first, so asking never opens an app. Durations: Spotify uses milliseconds, Music seconds.
READ = """
function one(name) {
  try {
    const a = Application(name);
    if (!a.running()) return null;
    const state = a.playerState();
    if (state === "stopped") return null;
    const t = a.currentTrack, sp = name === "Spotify", get = f => { try { return f() } catch (e) { return null } };
    return {name, playing: state === "playing", title: get(() => t.name()), artist: get(() => t.artist()), album: get(() => t.album()),
            length: (get(() => t.duration()) || 0) * (sp ? 1e3 : 1e6), pos: (get(() => a.playerPosition()) || 0) * 1e6,
            art: sp ? get(() => t.artworkUrl()) : "", track: String(get(() => sp ? t.id() : t.databaseID()) || "")};
  } catch (e) { return {name, error: e.errorNumber || 0} }
}
JSON.stringify([%s].map(one))
""" % ", ".join(f'"{a}"' for a in APPS)
_art = {"key": None, "uri": "", "tries": 0}


def osa(script, js=True, timeout=40):       # the first call waits while macOS asks for permission
    r = subprocess.run(["osascript", *(["-l", "JavaScript"] if js else []), "-e", script], capture_output=True, text=True, timeout=timeout)
    return r.stdout.strip() if r.returncode == 0 else None


def _music_art(key):
    """Apple Music has no artwork link, so save the picture to a temp file, once per song."""
    if _art["key"] != key:
        _art.update(key=key, uri="", tries=0)
    if not _art["uri"] and _art["tries"] < 4:
        _art["tries"] += 1
        d = Path(tempfile.gettempdir()) / "afterglow-art"; d.mkdir(exist_ok=True)
        for old in d.iterdir():
            old.unlink(missing_ok=True)
        f = d / str(time.time_ns())
        osa(f'''tell application "Music" to set d to raw data of artwork 1 of current track
set f to open for access POSIX file "{f}" with write permission
write d to f
close access f''', js=False, timeout=10)
        if f.exists() and f.stat().st_size:
            _art["uri"] = f.as_uri()
    return _art["uri"]


def parse(text):
    found, _seen["denied"] = [], None
    for p in json.loads(text or "[]"):
        if not p:
            continue
        if "error" in p:
            if p["error"] == -1743:
                _seen["denied"] = p["name"]
        elif p["title"]:
            found.append({**p, "artist": p["artist"] or "", "album": p["album"] or "", "length": int(p["length"]), "pos": int(p["pos"]),
                          "art": (p["art"] or "").replace("http://", "https://"), "can_seek": p["length"] > 0})
    found.sort(key=lambda p: p["playing"], reverse=True)
    _seen["playing"] = bool(found and found[0]["playing"])
    return found[0] if found else None


def read_player():
    try:
        p = parse(osa(READ))
        if p and p["name"] == "Music":
            p["art"] = _music_art((p["title"], p["artist"], p["album"]))
        return p
    except (subprocess.TimeoutExpired, ValueError) as e:
        print("can't read the player:", e)
        return None


# ---- background work ---------------------------------------------------------------------
class Worker(threading.Thread):
    """Does slow things off the GUI thread. EQ updates are quick, so they go straight out."""

    def __init__(self):
        super().__init__(daemon=True)
        self.q, self.node_id = queue.Queue(), None

    def run(self):
        while True:
            fn = self.q.get()
            try:
                fn()
            except Exception as e:
                print("command failed:", e)

    def eq(self, values, enabled):
        persist(values, enabled)

    def media(self, player, action, us=None):
        if player["name"] not in APPS:
            return
        do = {"PlayPause": "a.playpause()", "Next": "a.nextTrack()", "Previous": "a.previousTrack()",
              "SetPosition": f"a.playerPosition = {int(us or 0) / 1e6}"}[action]
        self.q.put(lambda: osa(f'const a = Application("{player["name"]}"); if (a.running()) {{ {do} }}'))

    def volume(self, n):
        tap.send(f"vol {int(n)}")

    def fix(self, audio):
        where = {"Open settings": PRIVACY + "ScreenCapture", "Allow control": PRIVACY + "Automation",
                 "Sound settings": "x-apple.systempreferences:com.apple.Sound-Settings.extension"}.get(audio["fix"])
        if where:
            self.q.put(lambda: subprocess.run(["open", where]))


class Capture:
    """The music before the EQ, as mono, from the helper."""

    def __init__(self):
        self.rate = int(tap.status().get("rate") or 0)
        if self.rate < 8000:
            raise RuntimeError("nothing is playing yet")
        self.q = queue.Queue(maxsize=200); tap.ears.append(self.q)

    def read(self):
        try:
            return self.q.get(timeout=0.5)
        except queue.Empty:
            now = tap.status()
            return b"" if now and int(now["rate"] or self.rate) == self.rate else None

    def close(self):
        if self.q in tap.ears:
            tap.ears.remove(self.q)
