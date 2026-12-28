"""Windows sound module: the settings we write, and how we treat settings that were already there."""
import cmath, math, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, sound_windows as S
d = Path(tempfile.mkdtemp()); S.config_dir = lambda: d

# read our own file back the way Equalizer APO does, and compare with the curve the app draws
def heard(text):
    total = [0.0] * len(E.GRID)
    for line in text.splitlines():
        if m := re.match(r"Preamp: (\S+) dB$", line): total = [t + float(m[1]) for t in total]
        elif m := re.match(r"Filter: ON (LSC|HSC|PK) Fc (\d+) Hz Gain (\S+) dB Q (\S+)$", line):
            b, a = E.biquad({"LSC": "low", "HSC": "high", "PK": "peak"}[m[1]], float(m[2]), float(m[4]), float(m[3]))
            for i, z in enumerate(E._Z): total[i] += 20 * math.log10(abs((b[0] + b[1]*z + b[2]*z*z) / (a[0] + a[1]*z + a[2]*z*z)))
        else: assert line.startswith(("#", "Copy: L=")), line
    return total
for n, v in E.PRESETS.items():
    want = [r + E.preamp_db(v) for r in E.response(v)]
    assert max(abs(a - b) for a, b in zip(heard(S.render(v, True)), want)) < 0.02, n
assert "Copy: L=1.0750*L+-0.0750*R" in S.render(E.PRESETS["Darkwave"], True) and "Filter" not in S.render(E.PRESETS["Rock"], False)

stock = b"Preamp: -6 dB\r\nInclude: example.txt\r\nGraphicEQ: 25 0; 40 0; 63 0; 16000 0"
(d / "config.txt").write_bytes(stock); S.hook()
assert S._active_lines((d / "config.txt").read_bytes()) == [S.HOOK] and (d / "config.before-afterglow.txt").read_bytes() == stock and not S.other_eq()
mine = b"Preamp: -3 dB\r\nFilter: ON PK Fc 100 Hz Gain 3 dB Q 1"
(d / "config.txt").write_bytes(mine); (d / "config.before-afterglow.txt").unlink(); S.hook(); S.hook()
now = (d / "config.txt").read_bytes(); assert now.startswith(mine) and now.count(S.HOOK.encode()) == 1 and S.other_eq()
S.only_us(); assert not S.other_eq() and mine in (d / "config.before-afterglow.txt").read_bytes()
S.persist(E.PRESETS["Doom"], True); assert "LSC" in (d / S.FILE).read_text()
print("windows tests passed")
