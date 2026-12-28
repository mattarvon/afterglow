"""Linux sound module, without touching real settings."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, sound_linux as S
tmp = Path(tempfile.mkdtemp()); S.CONF, E.STATE = tmp / "eq.conf", tmp / "state.json"
sink = lambda name, desc, **k: dict(name=name, description=desc, properties={"object.id": "9"}, volume={"l": {"value_percent": "40%"}}, **k)
eq, bt = sink(S.NODE, "Afterglow EQ"), sink("bluez_output.00_11_22_33_44_55.1", "Nothing Ear (a)")
pc = sink("alsa_output.pci-0", "Built-in Audio Analog Stereo", active_port="spk", ports=[dict(name="spk", description="Speaker"), dict(name="hp", description="Headphones")])
dac = sink("alsa_output.usb-Mytek", "Brooklyn Bridge", active_port="x", ports=[dict(name="x", description="Analog Output")])
now, ran = dict(sinks=[eq, bt, pc, dac], default=bt["name"], profile="a2dp-sink"), []
def run(*a, **k):
    ran.append(a)
    if a[1] == "get-default-sink": return now["default"] + "\n"
    if a[-1] == "sinks": return json.dumps(now["sinks"])
    if a[-1] == "cards": return json.dumps([dict(name="bluez_card.00_11_22_33_44_55", active_profile=now["profile"])])
    return '{"data": 80}' if a[-1] == "Percentage" else ""
S.run = run
assert S.setup() is None and not S.CONF.exists()
a = S.read_audio(); assert a["active"] and a["status"] == "Nothing Ear (a), battery 80%" and a["volume"] == 40 and not a["problem"]
now["profile"] = "headset-head-unit"; assert S.read_audio()["call"]
for s, name in ((pc, "Built-in speakers"), (dac, "Brooklyn Bridge")):       # every output gets the EQ
    now["default"] = s["name"]; a = S.read_audio(); assert a["active"] and a["status"] == name and not a["call"], a
pc["active_port"] = "hp"; now["default"] = pc["name"]; assert S.read_audio()["status"] == "Headphones"
now["sinks"] = [pc]; a = S.read_audio(); assert not a["active"] and a["fix"] == "Start EQ"
S.persist(E.PRESETS["Rock"], True); t = S.CONF.read_text(); assert "filter.smart = true" in t and "smart.target" not in t
S.CONF.write_text('filter.smart.target = { node.name = "x" }'); ran.clear(); S.setup()        # an older setup is moved over once
assert "smart.target" not in S.CONF.read_text() and any("restart" in a for a in ran); ran.clear(); S.setup(); assert not ran
print("linux tests passed")
