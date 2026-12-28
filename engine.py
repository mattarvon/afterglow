"""Afterglow engine: EQ maths, presets and saved settings. Nothing here depends on the operating system."""
import cmath, json, math, os, sys, time
from pathlib import Path

VERSION = "0.4.0"         # the release tag must match: installed copies compare against it

if sys.platform == "win32":
    STATE = Path(os.environ.get("APPDATA", Path.home())) / "Afterglow/state.json"
    CACHE_DIR = DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Afterglow/data"
elif sys.platform == "darwin":
    DATA_DIR = CACHE_DIR = Path.home() / "Library/Application Support/Afterglow"
    STATE = DATA_DIR / "state.json"
else:
    STATE = Path.home() / ".config/afterglow/state.json"
    CACHE_DIR, DATA_DIR = Path.home() / ".cache/afterglow", Path.home() / ".local/share/afterglow"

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


def at_bands(v, enabled=True):
    """What the EQ does at the centre of each band, in dB."""
    r = response(v) if enabled else [0.0] * len(GRID)
    return [r[min(range(len(GRID)), key=lambda k: abs(math.log(GRID[k] / f)))] for f in FREQS]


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


# ---- saved state -------------------------------------------------------------------------
def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for wait in (0.02, 0.05, 0.1, 0.2, None):
        try:
            return os.replace(tmp, path)
        except PermissionError:         # Windows: something else has the file open for a moment
            if wait is None:
                raise
            time.sleep(wait)


def clean(v):
    lim = lambda x, lo, hi: max(lo, min(hi, float(x)))
    return {"bass": lim(v["bass"], -MAX_DB, MAX_DB), "treble": lim(v["treble"], -MAX_DB, MAX_DB),
            "width": lim(v["width"], 0.5, 1.5), "bands": [lim(g, -MAX_DB, MAX_DB) for g in v["bands"]][:10]}


def load_state():
    """name/values = what is playing now; base = what "Undo changes" returns to."""
    v = clean(PRESETS[DEFAULT])
    st = {"name": DEFAULT, "values": v, "base": v, "enabled": True, "auto": True, "online": True, "song": True, "spectrum": True, "updates": True,
          "user_presets": {}, "artists": {}, "genres": {}}
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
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


def known_preset(artist):
    for n in [artist, *artist.split(",")]:
        if n.strip().lower() in ARTIST_MAP:
            return ARTIST_MAP[n.strip().lower()]
    return None
