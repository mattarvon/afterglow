"""Keeps the app current from its GitHub releases. Only the installed Windows app can replace itself; a Mac gets a link."""
import hashlib, json, os, platform, subprocess, sys, threading, time, urllib.request, webbrowser
from pathlib import Path

import engine as E
import suggest as G

API = "https://api.github.com/repos/mattarvon/afterglow/releases/latest"
FOLDER = E.DATA_DIR / "update"
NOTE = FOLDER / "ready.json"
SELF = sys.platform == "win32" and getattr(sys, "frozen", False)


def number(v):
    try:
        return tuple(int(x) for x in v.lstrip("v").split("."))
    except ValueError:
        return (0,)


def newer(v):
    a, b = number(v), number(E.VERSION)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def asset_name():
    if sys.platform == "win32":
        return "AfterglowSetup.exe"
    if sys.platform == "darwin":
        return f"Afterglow-{'AppleSilicon' if platform.machine() == 'arm64' else 'Intel'}.dmg"


def _open(url, wait):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Afterglow"}), timeout=wait, context=G._trust())


def latest():
    """The newest release for this computer if it is newer than this one, else None."""
    with _open(API, 15) as r:
        d = json.loads(r.read(1_000_000))
    a = next((a for a in d.get("assets", []) if a["name"] == asset_name()), None)
    if not a or not newer(d["tag_name"]) or not (a.get("digest") or "").startswith("sha256:"):
        return None
    return {"version": d["tag_name"].lstrip("v"), "url": a["browser_download_url"], "sha": a["digest"][7:], "size": a["size"], "page": d["html_url"]}


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def download(u):
    """Fetch the installer and keep it only if it is exactly the file GitHub lists."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    f = FOLDER / f"AfterglowSetup-{u['version']}.exe"
    for old in FOLDER.glob("*.exe*"):
        if old != f:
            old.unlink(missing_ok=True)
    if not (f.exists() and _sha(f) == u["sha"]):
        part = f.with_suffix(".exe.part")
        with _open(u["url"], 60) as r, open(part, "wb") as out:
            while b := r.read(1 << 18):
                out.write(b)
                if out.tell() > u["size"]:
                    break
        if part.stat().st_size != u["size"] or _sha(part) != u["sha"]:
            part.unlink(); raise ValueError("the download didn't match, so it was thrown away")
        os.replace(part, f)
    E.atomic_write(NOTE, json.dumps({**u, "file": str(f), "tried": False}))
    return f


def install(path):
    """Start the installer, which closes this app, replaces it and opens it again. Settings live elsewhere and are kept."""
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1"], env=env, cwd=str(Path(path).parent),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ready(first_try=False):
    """A downloaded, still intact, newer installer. first_try: only if it hasn't been attempted, so a bad one can't loop."""
    try:
        n = json.loads(NOTE.read_text(encoding="utf-8"))
        if newer(n["version"]) and not (first_try and n["tried"]) and _sha(n["file"]) == n["sha"]:
            return n
    except (OSError, ValueError, KeyError):
        pass
    return None


def go(u):
    """The update button."""
    n = ready() if SELF else None
    if not n:
        webbrowser.open(u["page"]); return False
    E.atomic_write(NOTE, json.dumps({**n, "tried": True})); install(n["file"])
    return True


def at_start(st):
    """True if an update downloaded earlier is now being installed and this copy should close."""
    n = ready(first_try=True) if SELF and st["updates"] else None
    return bool(n) and go(n)


class Checker(threading.Thread):
    """Looks soon after opening and every six hours. Calls found(update) once it can be installed."""

    def __init__(self, st, found):
        super().__init__(daemon=True)
        self.st, self.found = st, found

    def run(self):
        time.sleep(8)
        while True:
            try:
                u = latest() if self.st["updates"] else None
                if u:
                    if SELF:
                        download(u)
                    self.found(u)
            except RuntimeError:
                return
            except Exception as e:
                print("couldn't check for updates:", e)
            time.sleep(6 * 3600)
