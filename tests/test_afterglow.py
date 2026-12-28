"""Run: QT_QPA_PLATFORM=offscreen python3 tests/test_afterglow.py   (never touches real settings, audio or the network)"""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, listen as L, sound as S, suggest as G, why as W
tmp = Path(tempfile.mkdtemp())
E.STATE, G.CACHE, L.SONGS = tmp / "state.json", tmp / "genres.json", tmp / "songs.json"
S.read_player = lambda: None
S.persist = lambda *a: None
AUDIO = dict(eq="1", volume=40, active=True, call=False, hears_eq=False, status="", problem="", fix="")
S.read_audio = lambda: dict(AUDIO)
S.Worker.start = lambda self: None
G.Lookup.want = lambda *a: None
L.Listener.start = lambda self: None
import afterglow as A
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

for n, v in {**E.PRESETS, **{g: x[0] for g, x in G.GENRES.items()}}.items():
    assert max(E.response(v)) + E.preamp_db(v) < 0.01, f"{n} could clip"
assert set(E.PRESETS) == set(E.ABOUT) and set(E.ARTISTS) <= set(G.GENRES)
for tag, g in (("dream pop", "Shoegaze"), ("doom metal", "Doom"), ("post-punk", "Post-Punk"), ("pop punk", "Punk"),
               ("trap", "Hip-Hop"), ("synth-pop", "Darkwave"), ("hard rock", "Classic Rock"), ("sillyname", None)):
    assert G.genre_of(tag) == g, (tag, G.genre_of(tag))
assert G.suggest("Nobody", None)["name"] == "Rock" and G.suggest("Nobody", [])["genre"] is None
mix = G.suggest("Nobody", [["darkwave", 5], ["shoegaze", 5]])
assert mix["name"] == "Darkwave + Shoegaze" and mix["values"]["width"] in (1.15, 1.2)

# per-song analysis: a tone lands in its own band; corrections are gentle, limited and point the right way
import math
for i, f in enumerate(E.FREQS):
    pw = L.band_power([int(8000 * math.sin(2 * math.pi * f * n / L.RATE)) for n in range(L.N)])
    assert max(range(10), key=lambda b: pw[b]) == i, f
for f in (40, 100, 440, 1000, 1500, 5000, 12000):      # live spectrum: a tone lights up its own bar, equally at any pitch
    s = L.spectrum([int(8000 * math.sin(2 * math.pi * f * n / L.RATE)) for n in range(4096)]); b = max(range(48), key=lambda i: s[i])
    assert abs(math.log2(L.BARS[b] / f)) < 0.3, (f, L.BARS[b])
assert max(L.spectrum([0] * 4096)) < -75
ref = L.reference({}); boomy = list(ref); boomy[3] += 8; huge = [r + 30 * (-1) ** (i // 3) for i, r in enumerate(ref)]
assert L.correction(ref, ref, 60) == [0.0] * 10
c = L.correction(boomy, ref, 60); assert min(c) == c[3] == -2.0 and L.correction(boomy, ref, 5) == [0.0] * 10
assert max(map(abs, L.correction(huge, ref, 60))) <= L.LIMIT

assert len(W.BANDS) == 10 and W.biggest(E.PRESETS["Flat"]) is None and W.biggest(E.PRESETS["Rock"]) == "bass"
assert "clears mud" in W.explain(3, E.PRESETS["Rock"])[1] and "heavy" in W.explain(3, E.PRESETS["Rock"], [0, 0, 0, -1] + [0] * 6)[1]

app = QApplication([])
w = A.Window(); w.show()
song = lambda a: dict(name="x", playing=True, title="t", artist=a, album="", art="", length=10**8, pos=0, track="/t", can_seek=True)
play = lambda a: w.on_player(song(a))
play("Sleep"); assert (w.st["name"], w.source) == ("Doom", "auto")
play("Drab Majesty, Rachel Goswell"); assert w.st["name"] == "Darkwave"
# a late answer refines the automatic setting...
play("New Band"); assert w.st["name"] == "Rock"
w.look.cache["new band"] = [["shoegaze", 4]]; w.on_genres("New Band"); assert w.st["name"] == "Shoegaze"
# ...but never replaces a manual choice or edit
w.look.cache["other"] = None; play("Other"); w.pick("Metal"); w.look.cache["other"] = [["doom metal", 3]]; w.on_genres("Other")
assert w.st["name"] == "Metal" and w.use.isVisible()
w.use.click(); assert w.st["name"] == "Doom"
# keep for an artist, come back, then return to auto
w.bass.sl.setValue(4); assert w.dirty(); w.do_keep("artists"); assert w.source == "artist" and not w.dirty()
play("Sleep"); play("Other"); assert w.st["values"]["bass"] == 2 and w.forget.isVisible()
w.do_forget(); assert w.source == "auto" and w.st["values"]["bass"] != 2
# keep for a genre reaches other artists in it; the artist's own setting still wins
play("Other"); w.pick("Flat"); w.do_keep("genres"); play("Sleep"); assert (w.st["name"], w.source) == ("Flat", "genre")
w.pick("Metal"); w.do_keep("artists"); play("Other"); play("Sleep"); assert w.st["name"] == "Metal"
w.do_forget(); w.do_forget(); assert w.st["name"] == "Doom" and not w.st["genres"]
# auto off leaves the sound alone
w.auto.setChecked(False); w.pick("Flat"); play("Drab Majesty"); assert w.st["name"] == "Flat" and w.use.isVisible(); w.auto.setChecked(True)
# song tuning sits on top of the EQ without changing the saved setting
w.pick("Metal"); w.ear.songs[L.song_key("Sleep", "t")] = {"levels": boomy, "secs": 60, "at": 1}; play("Sleep")
assert w.adj[3] == -2.0 and w.st["values"] == w.st["base"] and w.tuning() and "250" in w.tstat.text()
w.pick("Flat"); assert not w.tuning(); w.pick("Metal"); w.tune.setChecked(False); assert not w.tuning(); w.tune.setChecked(True)
# the reason follows whatever you point at
w.pick("Rock"); w.point(None); assert "Biggest change, bass" in w.why.text()
w.curve.pointed.emit(3); assert "250 Hz" in w.why.text(); w.width_.pointed.emit(True); assert "Stereo width" in w.why.text(); w.point(None)
# editing
w.pick("Metal"); w.curve.sel = 0; QTest.keyClick(w.curve, Qt.Key.Key_Up); assert w.dirty() and E.PRESETS["Metal"]["bands"][0] == 0
w.reset.click(); assert not w.dirty()
A.QInputDialog.getText = staticmethod(lambda *a: ("Mine", True)); w.do_save(); assert w.st["name"] == "Mine" and "Mine" in w.chip
w.on_audio(dict(AUDIO, call=True, problem="Mic in use", fix="Fix")); assert w.banner.isVisible() and w.ear.key is None
# when we can only hear the music after the EQ, the EQ is subtracted again
w.on_audio(dict(AUDIO, hears_eq=True)); assert w.ear.eq and not w.banner.isVisible(); w.on_audio(dict(AUDIO)); assert w.ear.eq is None
# the live spectrum runs only while it can be seen, shows what the EQ does, and fades out when the music stops
play("Sleep"); assert w.ear.watch; w.hide(); assert not w.ear.watch; w.show(); assert w.ear.watch
w.set_spectrum(False); assert not w.ear.watch; w.set_spectrum(True); w.on_player(dict(song("Sleep"), playing=False)); assert not w.ear.watch
w.pick("Flat"); c = w.curve; [c.show_sound([-40.0] * 48) for _ in range(90)]; flat = list(c.bars)
w.pick("Rock"); [c.show_sound([-40.0] * 48) for _ in range(90)]; assert c.bars[2] > flat[2] + 0.05 and abs(c.bars[24] - flat[24]) < 0.06
w.on_audio(dict(AUDIO, hears_eq=True)); [c.show_sound([-40.0] * 48) for _ in range(90)]; assert abs(c.bars[2] - flat[2]) < 0.02; w.on_audio(dict(AUDIO))
[c.sink() for _ in range(60)]; assert not any(c.bars)
# saved settings survive a restart, upgrade from the first version, and survive damage
E.save_state(w.st); assert E.load_state() == w.st
old = {"preset": "Doom", "values": E.PRESETS["Doom"], "artists": {"x": "Metal"}, "user_presets": {}}
E.STATE.write_text(json.dumps(old)); up = E.load_state(); assert up["name"] == "Doom" and up["artists"]["x"]["name"] == "Metal"
E.STATE.write_text("{broken"); assert E.load_state()["name"] == "Rock"
print("all tests passed")
