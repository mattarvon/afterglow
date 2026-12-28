"""Afterglow engine: EQ maths, presets, saved state, PipeWire / MPRIS control. No GUI code."""
import cmath, json, math, os, queue, re, subprocess, threading, time
from pathlib import Path

NODE = "effect_input.earbuds_bass"
CONF = Path.home() / ".config/pipewire/filter-chain.conf.d/50-earbuds-bass.conf"
STATE = Path.home() / ".config/afterglow/state.json"
DEVICE = Path.home() / ".config/afterglow/device"      # which earbuds to use, e.g. 00_11_22_33_44_55
EARBUDS = SINK = CARD = None
ADAPTER = next((p.name for p in sorted(Path("/sys/class/bluetooth").glob("hci*")) if ":" not in p.name), "hci0")

RATE = 48000.0
FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
BAND_Q, BASS_HZ, TREBLE_HZ, SHELF_Q = 1.2, 105.0, 7000.0, 0.7
MAX_DB = 12.0


def P(bass=0, treble=0, width=1.0, bands=None):
    b = [0.0] * 10
    for f, g in (bands or {}).items():
        b[FREQS.index(f)] = float(g)
    return {"bass": float(bass), "treble": float(treble), "width": float(width), "bands": b}


DEFAULT = "Rock"
# Shared approach: keep the low shelf doing the heavy lifting, trim 250 Hz where boosted bass turns to mud,
# stay gentle around 2-4 kHz where ears are most sensitive, and only widen mixes that are already spacious.
PRESETS = {
    "Rock": P(6, 0, 1.0, {250: -1.5, 4000: 1}),
    "Classic Rock": P(4.5, 1.5, 1.0, {125: 1, 250: -1, 2000: 0.5}),
    "Post-Punk": P(3.5, 0.5, 1.05, {125: 1.5, 250: -1.5, 1000: 1, 4000: 1}),
    "Darkwave": P(4.5, 1, 1.15, {250: -1, 500: -0.5, 2000: 0.5, 4000: 1}),
    "Doom": P(4.5, -1, 1.0, {62: 1.5, 125: 1, 250: -1, 500: 1, 4000: -1}),
    "Shoegaze": P(4, 0.5, 1.2, {250: -1.5, 1000: 1, 2000: -0.5, 4000: -1.5}),
    "Metal": P(4.5, 0.5, 1.0, {62: 1, 250: -2, 500: -1, 2000: 1, 4000: 1.5}),
    "Acoustic": P(1.5, 1.5, 1.05, {125: 1, 250: -1, 4000: 1}),
    "Late Night": P(7, 3, 1.0, {250: -1, 2000: -1, 4000: -1.5}),
    "Games": P(3, 1, 1.1, {250: -2, 2000: 1.5, 4000: 2}),
    "Voices": P(-2, 0, 1.0, {250: -1, 2000: 2, 4000: 1}),
    "Flat": P(),
}
ABOUT = {
    "Rock": "The bass boost you liked, plus a touch of guitar bite.",
    "Classic Rock": "Older mixes are light on lows and highs, so this fills in both.",
    "Post-Punk": "Pushes the melodic bass line forward and keeps the drums dry and clear.",
    "Darkwave": "Deep synth bass, airy chorus guitars and a wider stage for the reverb.",
    "Doom": "More weight and amp growl, with the fuzz smoothed so long songs don't tire you.",
    "Shoegaze": "Wide and warm. Softens harsh guitar layers and lifts buried vocals.",
    "Metal": "Tight lows, less mud, and extra pick attack and kick click.",
    "Acoustic": "Natural and close, with warm body and clear strings.",
    "Late Night": "For low volume, when ears lose the lows and highs first.",
    "Games": "Brings out footsteps and voices without losing the impact.",
    "Voices": "Podcasts and calls. Less rumble, clearer speech.",
    "Flat": "No changes. Hear it as the earbuds play it.",
}
ARTISTS = {
    "Darkwave": ["Drab Majesty", "VR SEX", "Nation of Language", "The Cure", "The Sisters of Mercy", "Clan of Xymox",
                 "Boy Harsher", "Lebanon Hanover", "She Past Away", "Twin Tribes", "TR/ST", "Cold Cave", "Black Marble",
                 "The Soft Moon", "HTRK", "Depeche Mode", "Choir Boy", "Riki", "Body of Light", "Kaelan Mikla"],
    "Post-Punk": ["Joy Division", "New Order", "Siouxsie and the Banshees", "Bauhaus", "Molchat Doma", "Interpol",
                  "DIIV", "ACTORS", "Gang of Four", "Wire", "Fontaines D.C.", "IDLES", "Protomartyr", "Preoccupations"],
    "Doom": ["Sleep", "Om", "High on Fire", "Electric Wizard", "Black Sabbath", "Kyuss", "Windhand", "Monolord",
             "Acid King", "Bongripper", "Weedeater", "Earth", "Sunn O)))", "Saint Vitus", "Candlemass", "Pallbearer",
             "Melvins", "Fu Manchu", "Belzebong", "Conan", "YOB", "Boris", "Uncle Acid & the Deadbeats"],
    "Shoegaze": ["My Bloody Valentine", "Slowdive", "Ride", "Cocteau Twins", "Nothing", "Whirr", "Lush",
                 "Swervedriver", "Beach House", "Have a Nice Life", "Deafheaven", "Alvvays", "The Jesus and Mary Chain"],
    "Metal": ["Metallica", "Slayer", "Megadeth", "Pantera", "Mastodon", "Gojira", "Iron Maiden", "Judas Priest",
              "Power Trip", "Meshuggah", "Tool", "Opeth", "Lamb of God", "Death"],
    "Classic Rock": ["Led Zeppelin", "Pink Floyd", "The Rolling Stones", "The Who", "Jimi Hendrix", "Cream",
                     "The Doors", "Deep Purple", "Fleetwood Mac", "Creedence Clearwater Revival", "AC/DC", "Queen",
                     "The Beatles", "Neil Young", "Blue \u00d6yster Cult", "Thin Lizzy", "ZZ Top"],
}
ARTIST_MAP = {a.lower(): p for p, names in ARTISTS.items() for a in names}


# ---- maths -------------------------------------------------------------------------------
def biquad(kind, f0, q, gain):
    a = 10 ** (gain / 40)
    w = 2 * math.pi * f0 / RATE
    c, al = math.cos(w), math.sin(w) / (2 * q)
    if kind == "peak":
        return (1 + al * a, -2 * c, 1 - al * a), (1 + al / a, -2 * c, 1 - al / a)
    s, k = (1 if kind == "low" else -1), 2 * math.sqrt(a) * al
    return ((a * ((a + 1) - s * (a - 1) * c + k), s * 2 * a * ((a - 1) - s * (a + 1) * c),
             a * ((a + 1) - s * (a - 1) * c - k)),
            ((a + 1) + s * (a - 1) * c + k, -s * 2 * ((a - 1) + s * (a + 1) * c), (a + 1) + s * (a - 1) * c - k))


GRID = [20 * (1000 ** (i / 159)) for i in range(160)]
_Z = [cmath.exp(-2j * math.pi * f / RATE) for f in GRID]


def response(v):
    """Combined EQ curve in dB at each GRID frequency (before the preamp)."""
    fs = [("low", BASS_HZ, SHELF_Q, v["bass"]), ("high", TREBLE_HZ, SHELF_Q, v["treble"])]
    fs += [("peak", f, BAND_Q, g) for f, g in zip(FREQS, v["bands"])]
    out = [0.0] * len(GRID)
    for kind, f, q, g in fs:
        if abs(g) < 0.01:
            continue
        b, a = biquad(kind, f, q, g)
        for i, z in enumerate(_Z):
            out[i] += 20 * math.log10(abs((b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)))
    return out


def preamp_db(v):
    """Turn down by the biggest boost (and any widening) so nothing can clip from the EQ."""
    peak = max(0.0, max(response(v)))
    return -(peak + 20 * math.log10(max(1.0, v["width"])))


def with_song(v, adj):
    """The chosen EQ plus the per-song correction."""
    return clean({**v, "bands": [a + b for a, b in zip(v["bands"], adj)]})


def controls(v, enabled=True):
    v = v if enabled else P()
    same, cross = (1 + v["width"]) / 2, (1 - v["width"]) / 2
    c = {}
    for s in "lr":
        c[f"pre_{s}:Mult"] = 10 ** (preamp_db(v) / 20)
        c[f"bass_{s}:Gain"] = v["bass"]
        c[f"treble_{s}:Gain"] = v["treble"]
        for i, g in enumerate(v["bands"]):
            c[f"b{i}_{s}:Gain"] = g
        c[f"wide_{s}:Gain 1"], c[f"wide_{s}:Gain 2"] = same, cross
    return c


def render_conf(v, enabled=True):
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
        filter.smart.target = {{ node.name = "{SINK}" }}
      }}
      playback.props = {{
        node.name    = "effect_output.earbuds_bass"
        node.passive = true
      }}
    }}
  }}
]
"""


# ---- saved state -------------------------------------------------------------------------
def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def clean(v):
    lim = lambda x, lo, hi: max(lo, min(hi, float(x)))
    return {"bass": lim(v["bass"], -MAX_DB, MAX_DB), "treble": lim(v["treble"], -MAX_DB, MAX_DB),
            "width": lim(v["width"], 0.5, 1.5), "bands": [lim(g, -MAX_DB, MAX_DB) for g in v["bands"]][:10]}


def load_state():
    """name/values = what is playing now; base = what "Undo changes" returns to."""
    v = clean(PRESETS[DEFAULT])
    st = {"name": DEFAULT, "values": v, "base": v, "enabled": True, "auto": True, "online": True, "song": True,
          "user_presets": {}, "artists": {}, "genres": {}}
    try:
        d = json.loads(STATE.read_text())
        new = {**st, **{k: d[k] for k in st if k in d}}
        new["name"] = d.get("name") or d.get("preset") or DEFAULT
        new["values"] = clean(new["values"]); new["base"] = clean(d.get("base") or new["values"])
        new["user_presets"] = {n: clean(p) for n, p in new["user_presets"].items()}
        for kind in ("artists", "genres"):      # older versions stored just a preset name
            full = {}
            for k, x in new[kind].items():
                if isinstance(x, str):
                    p = PRESETS.get(x) or new["user_presets"].get(x)
                    x = p and {"name": x, "values": p}
                if x:
                    full[k] = {"name": x["name"], "values": clean(x["values"])}
            new[kind] = full
        assert len(new["values"]["bands"]) == 10
        st = new
    except FileNotFoundError:
        pass
    except Exception as e:
        print("saved settings unreadable, using defaults:", e)
    return st


def save_state(st):
    atomic_write(STATE, json.dumps(st, indent=1))
    if EARBUDS:
        atomic_write(CONF, render_conf(st["values"], st["enabled"]))


def known_preset(artist):
    for n in [artist, *artist.split(",")]:
        if n.strip().lower() in ARTIST_MAP:
            return ARTIST_MAP[n.strip().lower()]
    return None


# ---- system control ----------------------------------------------------------------------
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


def use_device(addr):
    global EARBUDS, SINK, CARD
    addr = addr.strip().upper().replace(":", "_")
    if not re.fullmatch(r"([0-9A-F]{2}_){5}[0-9A-F]{2}", addr):
        raise ValueError(f"not a Bluetooth address: {addr!r}")
    EARBUDS, SINK, CARD = addr, f"bluez_output.{addr}.1", f"bluez_card.{addr}"


def find_device():
    """Use the saved earbuds, or the Bluetooth audio device connected right now (and remember it)."""
    try:
        use_device(DEVICE.read_text())
        return True
    except (OSError, ValueError):
        pass
    for c in js("pactl", "-f", "json", "list", "cards") or []:
        if c["name"].startswith("bluez_card."):
            use_device(c["name"].removeprefix("bluez_card."))
            atomic_write(DEVICE, EARBUDS + "\n")
            return True
    return False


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

    def eq(self, ctl):
        with self._lock:
            queued, self._eq = self._eq is not None, ctl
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
            run("pactl", "set-card-profile", CARD, "a2dp-sink")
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


def read_audio():
    sinks = js("pactl", "-f", "json", "list", "sinks") or []
    default = run("pactl", "get-default-sink").strip()
    out = {"node_id": None, "sink": default, "volume": None, "profile": None, "battery": None, "on_buds": bool(SINK) and default == SINK}
    for s in sinks:
        if s["name"] == NODE:
            out["node_id"] = s["properties"].get("object.id")
        if s["name"] == default:
            out["volume"] = max(int(c["value_percent"].rstrip("%")) for c in s["volume"].values())
    for c in js("pactl", "-f", "json", "list", "cards") or []:
        if c["name"] == CARD:
            out["profile"] = c["active_profile"]
    b = EARBUDS and js("busctl", "--json=short", "get-property", "org.bluez", f"/org/bluez/{ADAPTER}/dev_{EARBUDS}", "org.bluez.Battery1", "Percentage")
    out["battery"] = b["data"] if b else None
    return out
