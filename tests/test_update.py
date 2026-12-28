"""The updater, with a pretend GitHub: only newer, intact files are ever installed, and a bad one can't loop."""
import hashlib, io, json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine as E, update as U
U.FOLDER = Path(tempfile.mkdtemp()) / "u"; U.NOTE = U.FOLDER / "ready.json"; U.asset_name = lambda: "AfterglowSetup.exe"; U.SELF = True
ran = []; U.install = lambda f: ran.append(str(f)); E.VERSION = "0.4.0"; good = b"setup" * 1000
served = {"file": good}; tag = lambda v, d=None: served.update(api=json.dumps({"tag_name": v, "html_url": "p", "assets": [
    {"name": "AfterglowSetup.exe", "browser_download_url": "file", "size": len(good), "digest": d or "sha256:" + hashlib.sha256(good).hexdigest()}]}).encode())
U._open = lambda url, wait: io.BytesIO(served["api" if url == U.API else "file"])
for v, yes in (("v0.4.1", 1), ("v0.10", 1), ("v1", 1), ("v0.4.0", 0), ("v0.4", 0), ("v0.3", 0), ("junk", 0)): tag(v); assert bool(U.latest()) == bool(yes), v
tag("v0.5", "md5:1"); assert U.latest() is None
tag("v0.5"); u = U.latest(); on = {"updates": True}
for bad in (b"evil" + good[4:], good[:-1], good + b"x"):
    served["file"] = bad
    try: U.download(u); assert 0, "accepted a wrong file"
    except ValueError: assert not U.ready() and not list(U.FOLDER.glob("*.exe*"))
served["file"] = good; f = U.download(u); assert U.ready() and not U.at_start({"updates": False}) and not ran
assert U.at_start(on) and ran == [str(f)] and not U.at_start(on) and len(ran) == 1        # one automatic try only
assert U.go(u) and len(ran) == 2                                                          # the button still works
U.download(u); f.write_bytes(b"changed"); assert not U.at_start(on) and len(ran) == 2     # changed on disk since
f.unlink(); U.download(u); E.VERSION = "0.5"; assert not U.ready()                        # already installed
print("update tests passed")
