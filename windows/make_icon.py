"""afterglow.svg -> afterglow.ico (several sizes, PNG inside)."""
import struct, sys
from pathlib import Path
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
app, here = QGuiApplication(sys.argv), Path(__file__).resolve().parent.parent
r, pics = QSvgRenderer(str(here / "afterglow.svg")), []
for n in (16, 24, 32, 48, 64, 128, 256):
    im = QImage(n, n, QImage.Format.Format_ARGB32); im.fill(Qt.GlobalColor.transparent)
    p = QPainter(im); r.render(p); p.end()
    ba = QByteArray(); b = QBuffer(ba); b.open(QIODevice.OpenModeFlag.WriteOnly); im.save(b, "PNG"); pics.append((n, bytes(ba)))
off, head, body = 6 + 16 * len(pics), struct.pack("<HHH", 0, 1, len(pics)), b""
for n, d in pics:
    head += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(d), off + len(body)); body += d
(here / "afterglow.ico").write_bytes(head + body)
