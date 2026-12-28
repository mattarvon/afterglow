"""Mac module logic that needs no Mac: what we send to the EQ helper and how we read the players."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, sound_mac as S
f = S.eq_line(E.PRESETS["Rock"]).split(); assert f[0] == "eq" and int(f[3]) == 3 and len(f) == 4 + 4 * 3 and f[4:8] == ["low", "105.0", "0.7", "6.000"]
assert S.eq_line(E.PRESETS["Rock"], False) == "eq 1.000000 1.0000 0"
sp = dict(name="Spotify", playing=True, title="Dragonaut", artist="Sleep", album="Holy Mountain", length=343e6, pos=1.5e6, art="http://i.scdn.co/x", track="t")
mu = dict(sp, name="Music", playing=False, art="")
p = S.parse(json.dumps([sp, mu])); assert p["name"] == "Spotify" and p["art"].startswith("https") and p["length"] == 343000000 and p["can_seek"]
assert S.parse(json.dumps([dict(sp, playing=False), dict(mu, playing=True)]))["name"] == "Music"
assert S.parse(json.dumps([None, None])) is None and S.parse(None) is None and not S._seen["playing"]
st = dict(state="probe", name="AirPods", uid="u", volume=40, rate=48000, hz=48000, bluetooth=True, others=True, proven=False, error="")
S.tap.status = lambda: st
assert not S.read_audio()["problem"]                                    # nothing playing: no false alarm
S.parse(json.dumps([sp, None])); a = S.read_audio(); assert a["fix"] == "Open settings" and not a["active"]
st.update(state="live", proven=True); a = S.read_audio(); assert a["active"] and not a["problem"] and a["volume"] == 40
st["hz"] = 24000; assert S.read_audio()["call"]; st["hz"] = 48000
S.parse(json.dumps([{"name": "Spotify", "error": -1743}, None])); assert S.read_audio()["fix"] == "Allow control"
print("mac logic tests passed")
