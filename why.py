"""Short, plain reasons for each EQ setting."""
import engine as E

# what it is, why you'd raise it, why you'd lower it
BANDS = [
    ("the deepest rumble", "adds sub-bass you feel more than hear", "clears rumble that eats up volume"),
    ("kick drum thump and bass weight", "gives drums and low riffs more punch", "keeps the kick from swamping the rest"),
    ("the body of bass guitar", "makes bass lines fuller and easier to follow", "stops the low end sounding boomy"),
    ("warmth, and where mud builds up", "thickens a thin recording", "clears mud so the bass stays defined"),
    ("the body of guitars and drums", "adds thickness and amp growl", "removes a boxy, closed-in sound"),
    ("the core of vocals and guitars", "brings buried vocals and melodies forward", "takes away a honky, nasal edge"),
    ("vocal clarity and guitar attack", "makes words and riffs clearer", "eases a sharp, tiring edge"),
    ("bite, pick attack and snare snap", "adds definition and edge", "smooths harsh fuzz and guitars"),
    ("cymbals and the 's' in vocals", "adds sparkle and detail", "calms hissy cymbals and sharp 's' sounds"),
    ("air at the very top", "adds openness", "reduces hiss"),
]
TONES = {
    "bass": ("everything below about 100 Hz", "adds weight that small earbuds and quiet listening lose", "leaves room for voices and detail"),
    "treble": ("everything above about 7 kHz", "adds air and shimmer to cymbals and reverb", "softens the top for long, loud listening"),
    "width": ("how far the sound spreads left and right", "opens up reverb and layered guitars", "pulls the mix toward the centre"),
}
NAMES = ["31 Hz", "62 Hz", "125 Hz", "250 Hz", "500 Hz", "1 kHz", "2 kHz", "4 kHz", "8 kHz", "16 kHz"]


def num(g):
    return f"{abs(g):g} dB"


def explain(lever, v, adj=None):
    """lever: a band number 0-9, or bass / treble / width. Returns (name, reason)."""
    if lever == "width":
        what, up, down = TONES[lever]
        w = v["width"]
        now = "At 100%, the original mix." if abs(w - 1) < 0.01 else f"At {w * 100:.0f}%, which {up if w > 1 else down}."
        return "Stereo width", f"{what[0].upper()}{what[1:]}. {now}"
    if isinstance(lever, str):
        what, up, down = TONES[lever]; g, name, song = v[lever], lever.capitalize(), 0
    else:
        what, up, down = BANDS[lever]; g, name = v["bands"][lever], NAMES[lever]
        song = adj[lever] if adj else 0
    t = f"{what[0].upper()}{what[1:]}. "
    t += f"{'Raised' if g > 0 else 'Lowered'} {num(g)}: {up if g > 0 else down}." if g else "Left alone here."
    if song:
        t += f" This song: {num(song)} {'more' if song > 0 else 'less'}, because it's {'light' if song > 0 else 'heavy'} around here."
    return name, t


def biggest(v, adj=None):
    """The lever doing the most right now."""
    size = {"bass": abs(v["bass"]), "treble": abs(v["treble"]), "width": abs(v["width"] - 1) * 12}
    size.update({i: abs(g + (adj[i] if adj else 0)) for i, g in enumerate(v["bands"])})
    k = max(size, key=size.get)
    return k if size[k] > 0.01 else None
