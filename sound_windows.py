"""Windows sound: Equalizer APO for the EQ, Windows media controls for the player."""
import array, asyncio, hashlib, math, os, queue, re, sys, tempfile, threading, time, webbrowser, winreg
from datetime import datetime, timezone
from pathlib import Path

import engine as E

FILE, HOOK = "afterglow.txt", "Include: afterglow.txt"
APO_KEY = r"SOFTWARE\EqualizerAPO"
APO_GUIDS = ("{EACD2258-FCAC-4FF4-B36D-419E924A6D79}", "{EC1CC9CE-FAED-4822-828A-82A81A6F018F}")
RENDER_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
FX = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},"
GET_APO = "https://sourceforge.net/projects/equalizerapo/"
_local, _file = threading.local(), threading.Lock()


def _load():
    # comtypes picks a threading mode for whichever thread imports it first. Its default waits for window messages,
    # so on a background thread Windows' answers would never arrive. Import it once, here, in the free-threaded mode.
    sys.coinit_flags = 0
    import comtypes, pycaw.pycaw  # noqa: F401


_t = threading.Thread(target=_load); _t.start(); _t.join()


def com():
    """Every thread that talks to Windows audio or media must say so first."""
    if not getattr(_local, "ready", False):
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass            # already set up, which is just as good
        _local.ready = True


# ---- Equalizer APO -----------------------------------------------------------------------
def reg(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def config_dir():
    d = reg(APO_KEY, "ConfigPath")
    return Path(d) if d and Path(d).is_dir() else None


def how_enabled(device_id):
    """None if Equalizer APO is off for this output. Otherwise whether what we hear has been through the EQ:
    Windows lets apps listen just before the last effect stage ("EFX"), and Equalizer APO can sit on either side."""
    guid = device_id.rsplit(".", 1)[-1]
    slots = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{RENDER_KEY}\{guid}\FxProperties", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                n, v, _ = winreg.EnumValue(k, i)
                if n.lower().startswith(FX):
                    slots[n.rsplit(",", 1)[1]] = str(v).upper()
    except OSError:
        return None
    on = {n for n, v in slots.items() if any(g in v for g in APO_GUIDS)}
    if not on:
        return None
    main = {n for n in on if APO_GUIDS[1] in slots[n]} or on        # our filters run in the "post-mix" half
    return not main & {"7", "15"}


def render(values, enabled):
    lines = ["# Written by Afterglow. Change it in the app: edits here get overwritten."]
    if enabled:
        v = values
        lines.append(f"Preamp: {E.preamp_db(v):.2f} dB")
        # whole numbers for Fc: Equalizer APO reads "1.000" as one thousand
        eq = [("LSC", E.BASS_HZ, E.SHELF_Q, v["bass"])]
        eq += [("PK", f, E.BAND_Q, g) for f, g in zip(E.FREQS, v["bands"])]
        eq += [("HSC", E.TREBLE_HZ, E.SHELF_Q, v["treble"])]
        lines += [f"Filter: ON {k} Fc {int(f)} Hz Gain {g:.2f} dB Q {q}" for k, f, q, g in eq if abs(g) > 0.01]
        if abs(v["width"] - 1) > 0.001:
            a, b = (1 + v["width"]) / 2, (1 - v["width"]) / 2
            lines.append(f"Copy: L={a:.4f}*L+{b:.4f}*R R={a:.4f}*R+{b:.4f}*L")
    return "\n".join(lines) + "\n"


def persist(values, enabled):
    """Equalizer APO notices the change by itself and keeps using it when the app is closed."""
    d = config_dir()
    if not d:
        return
    with _file:
        text = render(values, enabled)
        try:
            if (d / FILE).read_text(encoding="utf-8") == text:
                return
        except OSError:
            pass
        E.atomic_write(d / FILE, text)


def _active_lines(raw):
    return [x for x in (y.strip() for y in raw.decode("utf-8", "replace").splitlines()) if x and not x.startswith("#")]


def _is_stock(lines):
    """The settings Equalizer APO is installed with: a sample preamp, sample filter and a flat graphic EQ."""
    return all(re.fullmatch(r"Preamp: -6 dB|Include: example\.txt|GraphicEQ:( *\d+ 0;?)+ *", x) for x in lines)


def hook():
    """Make Equalizer APO load our file. Never removes someone's own settings without being asked."""
    d = config_dir()
    if not d:
        return
    main = d / "config.txt"
    raw = main.read_bytes() if main.exists() else b""
    lines = _active_lines(raw)
    if HOOK in lines:
        return
    if _is_stock(lines):
        only_us()
    else:
        main.write_bytes(raw.rstrip() + f"\r\n\r\nDevice: all\r\nChannel: all\r\n{HOOK}\r\n".encode())


def only_us():
    d = config_dir()
    main = d / "config.txt"
    if main.exists():
        keep = d / "config.before-afterglow.txt"
        if not keep.exists():
            keep.write_bytes(main.read_bytes())
    main.write_bytes(f"# Your earlier settings are in config.before-afterglow.txt\r\n{HOOK}\r\n".encode())


def other_eq():
    d = config_dir()
    try:
        lines = _active_lines((d / "config.txt").read_bytes())
    except (OSError, TypeError):
        return False
    return any(x != HOOK and not re.match(r"(Device|Channel): *all$", x) for x in lines)


def setup():
    try:
        hook()
    except OSError as e:
        print("couldn't set up Equalizer APO:", e)


# ---- output device -----------------------------------------------------------------------
def speakers():
    com()
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers()


def read_audio():
    out = {"eq": None, "volume": None, "active": False, "call": False, "hears_eq": False,
           "status": "No sound output found", "problem": "", "fix": ""}
    try:
        dev = speakers()
        name, out["volume"] = dev.FriendlyName or "your output", round(dev.EndpointVolume.GetMasterVolumeLevelScalar() * 100)
    except Exception as e:
        print("no output:", e)
        return out
    short = re.sub(r"\s*\(.*", "", name) if len(name) > 34 else name
    out["status"] = name if len(name) < 44 else name[:42] + "\u2026"
    if not config_dir():
        out["problem"], out["fix"] = "Equalizer APO isn't installed, so the EQ can't change your sound yet.", "Get Equalizer APO"
        return out
    out["eq"] = dev.id
    how = how_enabled(dev.id)
    out["active"], out["hears_eq"] = how is not None, bool(how)
    # Bluetooth drops to 16 kHz or less while something uses the headset's microphone
    rate = _rate(dev)
    out["call"] = bool(rate and rate <= 16000)
    if not out["active"]:
        out["problem"], out["fix"] = f"The EQ isn't turned on for {short} yet. Tick it in the list, then restart Windows.", "Choose outputs"
    elif out["call"]:
        out["problem"], out["fix"] = "An app is using the headset's mic, so everything plays in call quality. Pick another mic in that app.", "Sound settings"
    elif other_eq():
        out["problem"], out["fix"] = "Equalizer APO has other settings too, so you're hearing both.", "Use only Afterglow"
    return out


def _rate(dev):
    try:
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioClient
        raw = dev._dev.Activate(IAudioClient._iid_, CLSCTX_ALL, None).QueryInterface(IAudioClient)
        return raw.GetMixFormat().contents.nSamplesPerSec
    except Exception:
        return None


# ---- player ------------------------------------------------------------------------------
def _session(mgr, name=None):
    found = [s for s in mgr.get_sessions() if name in (None, s.source_app_user_model_id)]
    playing = [s for s in found if int(s.get_playback_info().playback_status) == 4]
    return (playing or [s for s in [mgr.get_current_session()] if s and name is None] or found or [None])[0]


async def _manager():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
    return await M.request_async()


_art = {"key": None, "uri": "", "tries": 0}


async def _artwork(key, ref):
    """Save the cover to a temp file, once per song. Players often add it a moment late, so retry a little."""
    if _art["key"] != key:
        _art.update(key=key, uri="", tries=0)
    if _art["uri"] or not ref or _art["tries"] > 5:
        return _art["uri"]
    _art["tries"] += 1
    try:
        from winrt.windows.storage.streams import Buffer, InputStreamOptions
        stream = await ref.open_read_async()
        buf = Buffer(stream.size)
        await stream.read_async(buf, buf.capacity, InputStreamOptions.READ_AHEAD)
        data = bytes(memoryview(buf))
        if data:
            f = Path(tempfile.gettempdir()) / "afterglow-art" / hashlib.sha1(data).hexdigest()[:16]
            f.parent.mkdir(exist_ok=True)
            for old in f.parent.iterdir():
                if old != f and time.time() - old.stat().st_mtime > 3600:
                    old.unlink(missing_ok=True)
            f.write_bytes(data)
            _art["uri"] = f.as_uri()
    except Exception as e:
        print("no artwork:", e)
    return _art["uri"]


async def _read():
    s = _session(await _manager())
    if not s:
        return None
    m, info, t = await s.try_get_media_properties_async(), s.get_playback_info(), s.get_timeline_properties()
    if not m or not m.title:
        return None
    playing = int(info.playback_status) == 4
    us = lambda d: int(d.total_seconds() * 1e6)
    pos, length = us(t.position), us(t.end_time - t.start_time)
    if playing and length:          # Windows only reports the position now and then
        pos += max(0, int((datetime.now(timezone.utc) - t.last_updated_time).total_seconds() * 1e6))
    return {"name": s.source_app_user_model_id, "playing": playing, "title": m.title, "artist": m.artist or "",
            "album": m.album_title or "", "art": await _artwork((m.title, m.artist), m.thumbnail), "length": max(0, length),
            "pos": min(pos, length) if length else 0, "track": "", "can_seek": bool(info.controls.is_playback_position_enabled)}


def read_player():
    com()
    try:
        return asyncio.run(asyncio.wait_for(_read(), 5))
    except Exception as e:
        print("can't read the player:", e)
        return None


async def _control(name, action, us):
    s = _session(await _manager(), name)
    if not s:
        return
    if action == "SetPosition":
        await s.try_change_playback_position_async(int(us) * 10)
    else:
        await {"PlayPause": s.try_toggle_play_pause_async, "Next": s.try_skip_next_async,
               "Previous": s.try_skip_previous_async}[action]()


# ---- background work ---------------------------------------------------------------------
class Worker(threading.Thread):
    """Does slow things off the GUI thread. EQ updates are coalesced so dragging stays smooth."""

    def __init__(self):
        super().__init__(daemon=True)
        self.q, self.node_id, self._eq, self._lock = queue.Queue(), None, None, threading.Lock()

    def run(self):
        com()
        while True:
            fn = self.q.get()
            try:
                fn()
            except Exception as e:
                print("command failed:", e)

    def eq(self, values, enabled):
        with self._lock:
            queued, self._eq = self._eq is not None, (values, enabled)
        if not queued:
            self.q.put(self._push)

    def _push(self):
        time.sleep(0.05)
        with self._lock:
            job, self._eq = self._eq, None
        if job:
            persist(*job)

    def media(self, player, action, us=None):
        self.q.put(lambda: asyncio.run(asyncio.wait_for(_control(player["name"], action, us), 5)))

    def volume(self, n):
        self.q.put(lambda: speakers().EndpointVolume.SetMasterVolumeLevelScalar(n / 100, None))

    def fix(self, audio):
        self.q.put(lambda: self._fix(audio["fix"]))

    def _fix(self, what):
        if what == "Get Equalizer APO":
            webbrowser.open(GET_APO)
        elif what == "Sound settings":
            os.startfile("ms-settings:sound")
        elif what == "Use only Afterglow":
            only_us()
        elif what == "Choose outputs":
            root = Path(reg(APO_KEY, "InstallPath") or config_dir().parent)
            for exe in ("DeviceSelector.exe", "Configurator.exe"):      # renamed in newer versions
                if (root / exe).exists():
                    return os.startfile(root / exe)


class Capture:
    """What the default output is playing (never a microphone), as mono."""

    def __init__(self):
        com()
        import pyaudiowpatch as pa
        self.q, self.pa, self.stream = queue.Queue(maxsize=200), pa.PyAudio(), None     # a new PyAudio sees the current output
        try:
            d = self.pa.get_default_wasapi_loopback()
            if not d.get("isLoopbackDevice"):
                raise RuntimeError("no way to hear the output")
            self.ch, full = int(d["maxInputChannels"]), int(d["defaultSampleRate"])
            self.skip = max(1, full // 48000)
            self.rate = full // self.skip

            def heard(data, *_):
                try:
                    self.q.put_nowait(data)
                except queue.Full:
                    pass
                return None, pa.paContinue

            self.stream = self.pa.open(format=pa.paInt16, channels=self.ch, rate=full, input=True, frames_per_buffer=full // 20,
                                       input_device_index=d["index"], stream_callback=heard)
        except Exception:
            self.pa.terminate()
            raise

    def read(self):
        try:
            data = self.q.get(timeout=0.5)
        except queue.Empty:
            return b"" if self.stream.is_active() else None
        a = array.array("h", data)
        left, right = a[0::self.ch], a[1::self.ch] if self.ch > 1 else a[0::self.ch]
        mono = [(x + y) // 2 for x, y in zip(left, right)]
        if self.skip > 1:
            n = self.skip
            mono = [sum(mono[i:i + n]) // n for i in range(0, len(mono) - n + 1, n)]
        return array.array("h", mono).tobytes()

    def close(self):
        try:
            self.stream.close()
        finally:
            self.pa.terminate()
