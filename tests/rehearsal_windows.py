"""The installed app on a real Windows desktop, with a browser playing a song."""
import atexit, json, math, os, random, struct, subprocess, sys, time, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sound_windows as S
from PyQt6.QtGui import QColor, QGuiApplication, QImage
here = Path("rehearsal").resolve(); here.mkdir(exist_ok=True)
im = QImage(300, 300, QImage.Format.Format_RGB32); im.fill(QColor("#7a4fb0")); im.save(str(here / "cover.png"))
import base64; cover = "data:image/png;base64," + base64.b64encode((here / "cover.png").read_bytes()).decode()
w = wave.open(str(here / "song.wav"), "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000); lo = 0.0; out = bytearray()
for i in range(48000 * 100):        # deliberately boomy noise
    lo += 0.02 * (random.uniform(-1, 1) - lo); out += struct.pack("<h", int(max(-1, min(1, lo * 5 + random.uniform(-0.02, 0.02))) * 20000))
w.writeframes(bytes(out)); w.close()
(here / "p.html").write_text(f"""<audio id=a src=song.wav autoplay loop></audio><script>
navigator.mediaSession.metadata=new MediaMetadata({{title:'Dragonaut \u00e9',artist:'Sleep',album:'Holy Mountain',artwork:[{{src:'{cover}',sizes:'300x300',type:'image/png'}}]}});
for (const [k,f] of Object.entries({{play:()=>a.play(),pause:()=>a.pause(),seekto:e=>a.currentTime=e.seekTime,nexttrack:()=>document.title='next'}})) navigator.mediaSession.setActionHandler(k,f);
</script>""", encoding="utf-8")
edge = next(p for p in (Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe", Path(os.environ["ProgramFiles"]) / "Microsoft/Edge/Application/msedge.exe") if p.exists())
atexit.register(lambda: subprocess.run(["taskkill", "/F", "/T", "/IM", "msedge.exe"], capture_output=True))
subprocess.Popen([str(edge), "--no-first-run", "--autoplay-policy=no-user-gesture-required", f"--user-data-dir={here / 'prof'}", (here / "p.html").as_uri()],
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("browser started")
p = None
for n in range(40):
    time.sleep(1); p = S.read_player()
    if n % 10 == 0: print("waiting, player:", p)
    if p and p["playing"] and p["art"]: break
print("player:", p); assert p and p["title"] == "Dragonaut \u00e9" and p["artist"] == "Sleep" and p["playing"] and p["length"] > 9e7
wk = S.Worker(); wk.start()
wk.media(p, "PlayPause"); time.sleep(2); assert not S.read_player()["playing"], "pause"
wk.media(p, "PlayPause"); time.sleep(2); assert S.read_player()["playing"], "play"
wk.media(p, "SetPosition", 50_000_000); time.sleep(2); pos = S.read_player()["pos"]; print("position", pos); assert 49e6 < pos < 56e6, "seek"
app = Path(os.environ["LOCALAPPDATA"]) / "Programs/Afterglow/Afterglow.exe"; assert app.exists(), "not installed"
r = subprocess.run([str(app), "--shot", str(here / "app.png"), "58"], timeout=120)
data = Path(os.environ["LOCALAPPDATA"]) / "Afterglow/data"
print("exit", r.returncode); print("log:", (data / "log.txt").read_text(encoding="utf-8")); print("eq file:\n" + (S.config_dir() / S.FILE).read_text())
songs = json.loads((data / "songs.json").read_text(encoding="utf-8")) if (data / "songs.json").exists() else {}
print("songs:", songs); assert (here / "app.png").exists() and p["art"]
assert songs, "the installed app did not measure the song"

# updating itself: a real download from the real releases, then the installer replaces and reopens the running app
import update as U, engine as E
real, E.VERSION = E.VERSION, "0.2"; u = U.latest(); print("latest:", u); f = U.download(u); assert f.stat().st_size == u["size"] and U.ready(); E.VERSION = real
def running(): return {x.split('","')[1] for x in subprocess.run(["tasklist", "/fo", "csv", "/nh", "/fi", "imagename eq Afterglow.exe"], capture_output=True, text=True).stdout.splitlines() if "Afterglow.exe" in x}
subprocess.Popen([str(app)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(8); old = running(); assert old, "app didn't open"
U.install(Path("AfterglowSetup.exe").resolve())
for _ in range(60):
    time.sleep(1); now = running()
    if now and not now & old: break
print("before", old, "after", now); assert now and not now & old, "the update didn't close and reopen the app"
time.sleep(5); assert running() == now; print((data / "log.txt").read_text(encoding="utf-8")); subprocess.run(["taskkill", "/F", "/IM", "Afterglow.exe"], capture_output=True)
print("rehearsal passed")
