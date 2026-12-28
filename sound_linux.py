"""Linux sound: PipeWire for the EQ, MPRIS for the player."""
import json, os, queue, re, select, subprocess, threading, time
from pathlib import Path

import engine as E
from engine import BASS_HZ, BAND_Q, FREQS, SHELF_Q, TREBLE_HZ, atomic_write, controls

NODE = "effect_input.earbuds_bass"
CONF = Path.home() / ".config/pipewire/filter-chain.conf.d/50-earbuds-bass.conf"
ADAPTER = next((p.name for p in sorted(Path("/sys/class/bluetooth").glob("hci*")) if ":" not in p.name), "hci0")


def render_conf(v, enabled=True):
    """A "smart" filter with no fixed target: WirePlumber puts it in front of whichever output is the default."""
    c = controls(v, enabled)
    nodes, links = [], []

    def node(name, label, ctl):
        body = " ".join(f'"{k}" = {x:.5f}' for k, x in ctl.items())
        nodes.append(f'          {{ type = builtin name = {name} label = {label} control = {{ {body} }} }}')

    for s in "lr":
        node(f"pre_{s}", "linear", {"Mult": c[f"pre_{s}:Mult"], "Add": 0.0})
        node(f"bass_{s}", "bq_lowshelf", {"Freq": BASS_HZ, "Q": SHELF_Q, "Gain": c[f"bass_{s}:Gain"]})
        for i, f in enumerate(FREQS):
            node(f"b{i}_{s}", "bq_peaking", {"Freq": f, "Q": BAND_Q, "Gain": c[f"b{i}_{s}:Gain"]})
        node(f"treble_{s}", "bq_highshelf", {"Freq": TREBLE_HZ, "Q": SHELF_Q, "Gain": c[f"treble_{s}:Gain"]})
        node(f"wide_{s}", "mixer", {"Gain 1": c[f"wide_{s}:Gain 1"], "Gain 2": c[f"wide_{s}:Gain 2"]})
        chain = ["pre", "bass"] + [f"b{i}" for i in range(10)] + ["treble"]
        links += [f'          {{ output = "{a}_{s}:Out" input = "{b}_{s}:In" }}' for a, b in zip(chain, chain[1:])]
    for a, b, n in (("l", "l", 1), ("r", "l", 2), ("r", "r", 1), ("l", "r", 2)):
        links.append(f'          {{ output = "treble_{a}:Out" input = "wide_{b}:In {n}" }}')
    nl = "\n"
    return f"""# Written by Afterglow. Change it in the app: edits here get overwritten.
# Turn the EQ off entirely:  systemctl --user disable --now filter-chain
context.modules = [
  {{ name = libpipewire-module-filter-chain
    args = {{
      node.description = "Afterglow EQ"
      media.name       = "Afterglow EQ"
      filter.graph = {{
        nodes = [
{nl.join(nodes)}
        ]
        links = [
{nl.join(links)}
        ]
        inputs  = [ "pre_l:In" "pre_r:In" ]
        outputs = [ "wide_l:Out" "wide_r:Out" ]
      }}
      audio.channels = 2
      audio.position = [ FL FR ]
      capture.props = {{
        node.name   = "{NODE}"
        media.class = Audio/Sink
        filter.smart = true
        filter.smart.name = "earbuds-bass"
      }}
      playback.props = {{
        node.name    = "effect_output.earbuds_bass"
        node.passive = true
      }}
    }}
  }}
]
"""


def run(*cmd, timeout=5):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def js(*cmd):
    try:
        return json.loads(run(*cmd) or "null")
    except ValueError:
        return None


def setup():
    """Returns a message if the app can't start. Moves older setups, tied to one pair of earbuds, to every output."""
    try:
        if "filter.smart.target" in CONF.read_text():
            st = E.load_state(); persist(st["values"], st["enabled"])
            run("systemctl", "--user", "restart", "filter-chain", timeout=15)
    except OSError:
        pass            # not installed yet: the app offers to start the EQ


def persist(values, enabled):
    """Used by PipeWire at login, before the app is open."""
    atomic_write(CONF, render_conf(values, enabled))


class Worker(threading.Thread):
    """Runs commands off the GUI thread. EQ updates are coalesced so dragging stays smooth."""

    def __init__(self):
        super().__init__(daemon=True)
        self.q, self.node_id, self._eq, self._lock = queue.Queue(), None, None, threading.Lock()

    def run(self):
        while True:
            fn = self.q.get()
            try:
                fn()
            except Exception as e:
                print("command failed:", e)

    def do(self, *cmd):
        self.q.put(lambda: run(*cmd))

    def media(self, player, action, us=None):
        args = ("ox", player["track"], str(us)) if action == "SetPosition" else ()
        self.do("busctl", "--user", "call", player["name"], OBJ, MP + ".Player", action, *args)

    def volume(self, n):
        self.do("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{n}%")

    def fix(self, audio):
        if not audio["eq"]: self.do("systemctl", "--user", "restart", "filter-chain")
        else: self.restore_stereo()

    def eq(self, values, enabled):
        with self._lock:
            queued, self._eq = self._eq is not None, controls(values, enabled)
        if not queued:
            self.q.put(self._push)

    def _push(self):
        with self._lock:
            ctl, self._eq = self._eq, None
        if ctl and self.node_id:
            body = " ".join(f'"{k}" {v:.5f}' for k, v in ctl.items())
            run("pw-cli", "set-param", str(self.node_id), "Props", f"{{ params = [ {body} ] }}")
            time.sleep(0.03)

    def restore_stereo(self):
        def go():
            mic = next((s["name"] for s in js("pactl", "-f", "json", "list", "sources") or []
                        if s["name"].startswith("alsa_input")), None)
            if mic:
                run("pactl", "set-default-source", mic)
                for o in js("pactl", "-f", "json", "list", "source-outputs") or []:
                    if o["properties"].get("media.name") == "afterglow-listen":
                        continue        # the app's own listener must never be pointed at a mic
                    run("pactl", "move-source-output", str(o["index"]), mic)
                time.sleep(0.5)
            sink = run("pactl", "get-default-sink").strip()
            if sink.startswith("bluez_output."):
                run("pactl", "set-card-profile", "bluez_card." + address(sink), "a2dp-sink")
        self.q.put(go)


MP, OBJ = "org.mpris.MediaPlayer2", "/org/mpris/MediaPlayer2"


def unwrap(x):
    if isinstance(x, dict) and set(x) == {"type", "data"}:
        return unwrap(x["data"])
    if isinstance(x, dict):
        return {k: unwrap(v) for k, v in x.items()}
    return [unwrap(v) for v in x] if isinstance(x, list) else x


def read_player():
    r = js("busctl", "--user", "--json=short", "call", "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "ListNames")
    found = []
    for name in (r["data"][0] if r else []):
        if not name.startswith(MP + "."):
            continue
        d = js("busctl", "--user", "--json=short", "call", name, OBJ, "org.freedesktop.DBus.Properties", "GetAll", "s", MP + ".Player")
        if not d:
            continue
        p = unwrap(d["data"][0])
        m = p.get("Metadata") or {}
        artist = ", ".join(a for a in (m.get("xesam:artist") or []) if a)
        if not m.get("xesam:title"):
            continue
        found.append({"name": name, "playing": p.get("PlaybackStatus") == "Playing", "title": m["xesam:title"],
                      "artist": artist, "album": m.get("xesam:album") or "", "art": m.get("mpris:artUrl") or "",
                      "length": int(m.get("mpris:length") or 0), "pos": int(p.get("Position") or 0),
                      "track": m.get("mpris:trackid") or "", "can_seek": bool(p.get("CanSeek"))})
    # The browser is listed twice; the KDE integration entry has the artist and artwork.
    found.sort(key=lambda f: (f["playing"], bool(f["artist"]), bool(f["art"])), reverse=True)
    return found[0] if found else None


def address(sink):
    """bluez_output.00_11_22_33_44_55.1 -> 00_11_22_33_44_55 (some versions write it with colons)"""
    m = re.search(r"([0-9A-F]{2}[:_]){5}[0-9A-F]{2}", sink)
    return m[0].replace(":", "_") if m else ""


def label(s):
    """What people call this output: the headphones' own name, or the port for built-in sound."""
    if s["name"].startswith("bluez_output."):
        return s["description"]
    port = next((p["description"] for p in s.get("ports") or [] if p["name"] == s.get("active_port")), "")
    built_in = s["name"].startswith("alsa_output.pci")
    return {"Speaker": "Built-in speakers", "Speakers": "Built-in speakers"}.get(port, port) if built_in and port else s["description"]


def read_audio():
    sinks = js("pactl", "-f", "json", "list", "sinks") or []
    default = run("pactl", "get-default-sink").strip()
    out = {"eq": None, "volume": None, "active": False, "call": False, "problem": "", "fix": "", "status": "No sound output found",
           "hears_eq": False}       # the listener taps the music before the EQ
    for s in sinks:
        if s["name"] == NODE:
            out["eq"] = s["properties"].get("object.id")
        elif s["name"] == default:
            out["volume"] = max(int(c["value_percent"].rstrip("%")) for c in s["volume"].values())
            out["active"], out["status"] = True, label(s)
    if default.startswith("bluez_output."):
        a = address(default)
        b = js("busctl", "--json=short", "get-property", "org.bluez", f"/org/bluez/{ADAPTER}/dev_{a}", "org.bluez.Battery1", "Percentage")
        out["status"] += f", battery {b['data']}%" if b else ""
        profile = next((c["active_profile"] for c in js("pactl", "-f", "json", "list", "cards") or [] if address(c["name"]) == a), "")
        out["call"] = (profile or "").startswith("headset")
    out["active"] = out["active"] and bool(out["eq"])
    if not out["eq"]:
        out["problem"], out["fix"] = "The EQ service isn't running, so changes won't be heard.", "Start EQ"
    elif out["call"]:
        out["problem"], out["fix"] = "An app is using the headset's mic, so everything plays in call quality.", "Use built-in mic"
    return out


class Capture:
    """The music on its way into the EQ, as 48 kHz mono."""
    rate = 48000

    def __init__(self):
        # dont-reconnect: if the EQ goes away this must end, not fall back to the microphone
        self.proc = subprocess.Popen(
            ["parec", "-d", NODE + ".monitor", "--format=s16le", "--rate=48000", "--channels=1", "--raw",
             "--latency-msec=40", "--property=node.dont-reconnect=true", "--property=media.name=afterglow-listen"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        os.set_blocking(self.proc.stdout.fileno(), False)

    def read(self):
        """Bytes, b"" when there's nothing yet, or None when the source is gone."""
        if not select.select([self.proc.stdout], [], [], 0.5)[0]:
            return b""
        return self.proc.stdout.read(65536) or None

    def close(self):
        self.proc.kill(); self.proc.wait()
