"""afterglow.svg -> afterglow.iconset, which iconutil turns into the app icon."""
import sys
from pathlib import Path
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
app, here = QGuiApplication(sys.argv + ["-platform", "offscreen"]), Path(__file__).resolve().parent.parent
out = here / "afterglow.iconset"; out.mkdir(exist_ok=True); r = QSvgRenderer(str(here / "afterglow.svg"))
for size in (16, 32, 128, 256, 512):
    for scale in (1, 2):
        n = size * scale; im = QImage(n, n, QImage.Format.Format_ARGB32); im.fill(Qt.GlobalColor.transparent)
        p = QPainter(im); r.render(p, QRectF(n * .08, n * .08, n * .84, n * .84)); p.end()      # Mac icons leave a margin
        im.save(str(out / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"))
