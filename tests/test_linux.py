"""Linux sound module, without touching real settings."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, sound_linux as S
tmp = Path(tempfile.mkdtemp()); S.CONF, S.DEVICE = tmp / "eq.conf", tmp / "device"
S.run = lambda *a, **k: ""
assert S.setup() and not S.find_device()
S.DEVICE.write_text("00:11:22:33:44:55\n"); assert S.setup() is None and S.SINK == "bluez_output.00_11_22_33_44_55.1"
S.persist(E.PRESETS["Rock"], True); assert "filter.smart" in S.CONF.read_text()
print("linux tests passed")
