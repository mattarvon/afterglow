"""Suggests an EQ for an artist by blending settings for each of their genres."""
import json, sys, threading, time, urllib.parse, urllib.request

import engine as E

CACHE = E.CACHE_DIR / "genres.json"
P, S = E.P, E.PRESETS

# name -> (EQ, words that identify it in a genre tag). Longest matching word wins.
GENRES = {
    "Darkwave": (S["Darkwave"], ["darkwave", "dark wave", "coldwave", "cold wave", "gothic", "goth", "ethereal wave",
                                 "minimal wave", "new wave", "synthwave", "synth-pop", "synthpop", "ebm", "industrial"]),
    "Post-Punk": (S["Post-Punk"], ["post-punk", "post punk", "no wave", "art punk"]),
    "Shoegaze": (S["Shoegaze"], ["shoegaze", "dream pop", "dreampop", "noise pop", "slowcore", "blackgaze", "post-rock"]),
    "Doom": (S["Doom"], ["doom", "doom metal", "stoner metal", "stoner rock", "sludge metal", "drone metal", "stoner", "sludge", "drone", "desert rock", "psychedelic metal"]),
    "Metal": (S["Metal"], ["metal", "metalcore", "djent", "grindcore", "deathcore", "hardcore punk", "post-hardcore"]),
    "Classic Rock": (S["Classic Rock"], ["classic rock", "blues rock", "hard rock", "psychedelic rock", "progressive rock",
                                         "southern rock", "garage rock", "heavy psych", "rock and roll", "krautrock"]),
    "Rock": (S["Rock"], ["rock", "grunge", "alternative", "indie rock", "emo", "britpop"]),
    "Punk": (P(4.5, 0.5, 1, {250: -2, 500: -0.5, 2000: 1, 4000: 0.5}), ["punk", "pop punk", "ska", "hardcore"]),
    "Acoustic": (S["Acoustic"], ["acoustic", "folk", "singer-songwriter", "country", "americana", "bluegrass"]),
    "Hip-Hop": (P(6, 0.5, 1, {62: 1, 250: -2, 2000: 1, 4000: 1}), ["hip hop", "hip-hop", "jazz rap", "pop rap", "rap", "trap", "drill", "grime"]),
    "Electronic": (P(5, 1.5, 1.05, {250: -1.5, 4000: 0.5}), ["electronic", "electronica", "techno", "house", "trance", "edm",
                                                          "drum and bass", "dubstep", "idm", "electro", "dance", "trip hop"]),
    "Ambient": (P(2.5, 0.5, 1.15, {250: -0.5, 4000: -1}), ["ambient", "new age", "dark ambient", "soundtrack"]),
    "Pop": (P(4, 1.5, 1, {250: -1.5, 2000: 0.5}), ["pop", "indie pop", "k-pop", "dance-pop", "disco"]),
    "Soul": (P(4, 1, 1, {125: 0.5, 250: -1, 2000: 0.5}), ["soul", "r&b", "rnb", "funk", "motown", "reggae", "dub", "gospel"]),
    "Jazz": (P(2, 1, 1, {125: 0.5, 250: -0.5}), ["jazz", "blues", "bebop", "bossa nova"]),
    "Classical": (P(1, 0.5, 1), ["classical", "orchestral", "opera", "baroque", "choral", "modern classical"]),
}
WORDS = sorted(((w, g) for g, (_, ws) in GENRES.items() for w in ws), key=lambda t: -len(t[0]))
VAGUE = {"rock": 0.35, "pop": 0.35, "metal": 0.6, "electronic": 0.5, "alternative": 0.35, "alternative rock": 0.35,
         "indie": 0.3, "indie rock": 0.5, "punk": 0.6}


def genre_of(tag):
    t = " ".join(tag.lower().split())
    return next((g for w, g in WORDS if w in t), None)


def suggest(artist, tags):
    """-> {name, values, genre, why}. `tags` is [[tag, votes], ...], or None when nothing is known."""
    weight, seen = {}, []
    for tag, n in tags or []:
        g = genre_of(tag)
        if g and n > 0:
            weight[g] = weight.get(g, 0) + n * VAGUE.get(tag.lower(), 1)
            seen.append((tag, g))
    known = E.known_preset(artist)
    if known:       # hand-picked artists: the pick counts as much as all the genres together
        weight[known] = weight.get(known, 0) + (sum(weight.values()) or 1)
    if not weight:
        return {"name": E.DEFAULT, "values": E.clean(S[E.DEFAULT]), "genre": None,
                "why": "No genre found, so this is the default." if tags is not None else "Genre not known yet, so this is the default."}
    top = sorted(weight.items(), key=lambda t: -t[1])[:3]
    top = [(g, w) for g, w in top if w >= 0.15 * sum(x for _, x in top)]
    total = sum(w for _, w in top)
    vals = [(E.clean(GENRES[g][0]), w / total) for g, w in top]
    half = lambda k: round(2 * sum(k(v) * w for v, w in vals)) / 2
    blend = {"bass": half(lambda v: v["bass"]), "treble": half(lambda v: v["treble"]),
             "width": round(20 * sum(v["width"] * w for v, w in vals)) / 20,
             "bands": [half(lambda v, i=i: v["bands"][i]) for i in range(10)]}
    name = " + ".join(g for g, _ in top[:2])
    mix = ", ".join(f"{round(100 * w / total)}% {g}" for g, w in top) if len(top) > 1 else top[0][0]
    used = [t for t, g in seen if g in dict(top)][:3]
    why = f"{mix}. Tagged {', '.join(used)}." if used else f"{mix}, from the built-in artist list."
    return {"name": name, "values": E.clean(blend), "genre": top[0][0], "why": why}


def main_artist(artist):
    return artist.split(", ")[0].strip()


def _trust():
    """The packaged Mac app can't see the system's web certificates, so it brings its own."""
    if sys.platform != "darwin":
        return None
    import certifi, ssl
    return ssl.create_default_context(cafile=certifi.where())


def fetch(artist):
    """Genre tags from MusicBrainz. Only the artist's name is sent. None = lookup failed."""
    q = artist.replace("\\", "").replace('"', "")
    url = "https://musicbrainz.org/ws/2/artist?" + urllib.parse.urlencode({"query": f'artist:"{q}"', "fmt": "json", "limit": 10})
    req = urllib.request.Request(url, headers={"User-Agent": "Afterglow/1.0", "Accept": "application/json"})
    for wait in (0, 2, 5):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(req, timeout=10, context=_trust()) as r:
                found = json.loads(r.read(2_000_000)).get("artists", [])
        except (OSError, ValueError):
            continue
        same = [a for a in found if a.get("name", "").lower() == artist.lower()]
        votes = lambda a: sum(max(0, t["count"]) for t in a.get("tags", []))
        if not same:
            return []
        tags = max(same, key=votes).get("tags", [])       # several bands can share a name: take the best known
        return sorted(([t["name"], t["count"]] for t in tags if t["count"] > 0), key=lambda t: -t[1])[:12]
    return None


class Lookup:
    """Cached lookups on one background thread. Calls done(artist) when an answer arrives."""

    def __init__(self, done):
        self.done, self.busy, self.tried = done, set(), {}
        try:
            self.cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.cache = {}
        self.gate = threading.Lock()

    def tags(self, artist):
        return self.cache.get(main_artist(artist).lower())

    def want(self, artist):
        a = main_artist(artist); k = a.lower()
        if k in self.cache or k in self.busy or time.monotonic() - self.tried.get(k, -999) < 120:
            return
        self.busy.add(k)
        threading.Thread(target=self._go, args=(a, k, artist), daemon=True).start()

    def _go(self, a, k, artist):
        with self.gate:
            tags = fetch(a)
            time.sleep(1.1)     # MusicBrainz allows one request a second
        self.busy.discard(k); self.tried[k] = time.monotonic()
        if tags is not None:
            self.cache[k] = tags
            E.atomic_write(CACHE, json.dumps(dict(self.cache)))
        try:
            self.done(artist)
        except RuntimeError:
            pass        # window already closed
