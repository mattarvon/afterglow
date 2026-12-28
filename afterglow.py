#!/usr/bin/env python3
"""Afterglow: now-playing controls and a live EQ for your earbuds."""
import colorsys, html, math, sys, threading, time
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QAction, QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket, QNetworkAccessManager, QNetworkRequest
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QMessageBox,
                             QLabel, QMenu, QPushButton, QSizePolicy, QSlider, QSystemTrayIcon, QVBoxLayout, QWidget)

import engine as E
import listen as L
import sound as S
import suggest as G
import update as U
import why as W

BG, PANEL, LINE, TEXT, DIM = "#141517", "#1c1e21", "#2f3237", "#eceae6", "#a3a5aa"
ACCENT = "#a9bfd6"
CHECK = Path(__file__).resolve().with_name("check.svg").as_posix()


def accent_from(img):
    """Most characteristic colour of the artwork, lifted enough to read on a dark background."""
    im = img.scaled(24, 24, transformMode=Qt.TransformationMode.SmoothTransformation)
    bins = {}
    for y in range(im.height()):
        for x in range(im.width()):
            c = im.pixelColor(x, y)
            h, l, s = colorsys.rgb_to_hls(c.redF(), c.greenF(), c.blueF())
            w = s * (1 - abs(2 * l - 1))
            b = bins.setdefault(int(h * 12) % 12, [0, 0, 0])
            b[0] += w; b[1] += w * h; b[2] += w * s
    w, h, s = max(bins.values(), key=lambda b: b[0])
    if w < 6:
        return QColor(ACCENT)
    r, g, b = colorsys.hls_to_rgb(h / w, 0.74, min(0.62, max(0.3, s / w)))
    return QColor.fromRgbF(r, g, b)


class Bus(QObject):
    player = pyqtSignal(object)
    audio = pyqtSignal(object)
    genres = pyqtSignal(str)
    heard = pyqtSignal(str)
    seen = pyqtSignal(object)
    update = pyqtSignal(object)


class Poller(threading.Thread):
    def __init__(self, bus):
        super().__init__(daemon=True)
        self.bus, self.kick = bus, threading.Event()

    def run(self):
        n = 0
        while True:
            try:
                self.bus.player.emit(S.read_player())
                if n % 3 == 0 or self.kick.is_set():
                    self.bus.audio.emit(S.read_audio())
            except RuntimeError:
                return
            except Exception as e:
                print("poll failed:", e)
            self.kick.clear()
            n += 1
            self.kick.wait(1.0)


class Curve(QWidget):
    """The EQ. Drag a point, or focus it and use the arrow keys. Double-click resets a point."""
    changed = pyqtSignal()
    pointed = pyqtSignal(object)       # band under the mouse or keyboard, or None
    L, R, T, B = 38, 14, 16, 26
    LABELS = ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]

    def __init__(self):
        super().__init__()
        self.v, self.on, self.accent, self.extra = E.P(), True, QColor(ACCENT), None
        self.bars, self.top, self.after, self._heard = [0.0] * len(L.BARS), -30.0, False, (None, None)
        self.fade = QTimer(self); self.fade.setInterval(40); self.fade.timeout.connect(self.sink)
        self.quiet = QTimer(self); self.quiet.setSingleShot(True); self.quiet.setInterval(200); self.quiet.timeout.connect(self.fade.start)
        self.sel, self.hover, self.drag = 5, None, None
        self.setMinimumSize(440, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Equalizer curve")
        self.resp = E.response(self.v)

    def load(self, v, on):
        self.v, self.on = v, on
        self.resp = E.response(v)
        self.update()

    def heard_curve(self):
        """The full EQ including the song's correction, worked out only when it changes."""
        k = (self.v["bass"], self.v["treble"], *self.v["bands"], *(self.extra or ()))
        if self._heard[0] != k:
            self._heard = (k, E.response(E.with_song(self.v, self.extra)) if self.extra else self.resp)
        return self._heard[1]

    def show_sound(self, db):
        """One frame of the live spectrum. Bars jump up and fall gently; the scale follows how loud the music is."""
        loud = max(db)
        self.top = max(loud, self.top - 0.12, -70)
        eq = self.heard_curve() if self.on and not self.after else None
        last = len(E.GRID) - 1
        for i, (f, d) in enumerate(zip(L.BARS, db)):
            g = eq[round(last * math.log(f / 20) / math.log(1000))] if eq else 0
            h = max(0.0, min(1.25, 1 + (d + g - self.top) / 42)) if loud > -85 else 0.0
            self.bars[i] = max(h, self.bars[i] - 0.045) if h < self.bars[i] else self.bars[i] + 0.7 * (h - self.bars[i])
        self.fade.stop(); self.quiet.start(); self.update()

    def sink(self):
        self.bars = [max(0.0, b - 0.045) for b in self.bars]
        if not any(self.bars): self.fade.stop()
        self.update()

    def x(self, f):
        return self.L + (self.width() - self.L - self.R) * math.log10(f / 20) / 3

    def y(self, db):
        h = self.height() - self.T - self.B
        return self.T + h * (0.5 - max(-13, min(13, db)) / 26)

    def pts(self):
        out = []
        for f in E.FREQS:
            i = min(range(len(E.GRID)), key=lambda k: abs(math.log(E.GRID[k] / f)))
            out.append(QPointF(self.x(f), self.y(self.resp[i])))
        return out

    def near(self, pos):
        i, p = min(enumerate(self.pts()), key=lambda t: abs(t[1].x() - pos.x()))
        return i if abs(p.x() - pos.x()) < 26 and abs(p.y() - pos.y()) < 34 else None

    def set_band(self, i, g):
        g = max(-E.MAX_DB, min(E.MAX_DB, round(g * 2) / 2))
        if g != self.v["bands"][i]:
            self.v["bands"][i] = g
            self.resp = E.response(self.v)
            self.changed.emit()
        self.update()

    def mousePressEvent(self, e):
        i = self.near(e.position())
        if i is not None and e.button() == Qt.MouseButton.LeftButton:
            self.sel, self.drag = i, (i, e.position().y(), self.v["bands"][i])
            self.pointed.emit(i); self.update()

    def mouseMoveEvent(self, e):
        if self.drag:
            i, y0, g0 = self.drag
            self.set_band(i, g0 + (y0 - e.position().y()) * 26 / (self.height() - self.T - self.B))
        else:
            h = self.near(e.position())
            if h != self.hover:
                self.hover = h
                self.pointed.emit(h if h is not None else self.sel if self.hasFocus() else None)
                self.setCursor(Qt.CursorShape.SizeVerCursor if h is not None else Qt.CursorShape.ArrowCursor)
                self.update()

    def mouseReleaseEvent(self, _):
        self.drag = None

    def leaveEvent(self, _):
        self.hover = None
        self.pointed.emit(self.sel if self.hasFocus() else None); self.update()

    def focusInEvent(self, e):
        super().focusInEvent(e); self.pointed.emit(self.sel)

    def focusOutEvent(self, e):
        super().focusOutEvent(e); self.pointed.emit(None)

    def mouseDoubleClickEvent(self, e):
        i = self.near(e.position())
        if i is not None:
            self.set_band(i, 0)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.sel = (self.sel + (1 if k == Qt.Key.Key_Right else -1)) % 10
            self.pointed.emit(self.sel); self.update()
        elif k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.set_band(self.sel, self.v["bands"][self.sel] + (0.5 if k == Qt.Key.Key_Up else -0.5))
        elif k in (Qt.Key.Key_0, Qt.Key.Key_Delete):
            self.set_band(self.sel, 0)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(self.font()); f.setPixelSize(11); p.setFont(f)
        right = self.width() - self.R
        for db in (-12, -6, 0, 6, 12):
            y = self.y(db)
            p.setPen(QPen(QColor("#4a4e55" if db == 0 else "#292c30"), 1))
            p.drawLine(QPointF(self.L, y), QPointF(right, y))
            p.setPen(QColor(DIM))
            p.drawText(QRectF(0, y - 8, self.L - 8, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"+{db}" if db > 0 else str(db).replace("-", "\u2212"))
        for hz, lab in zip(E.FREQS, self.LABELS):
            p.drawText(QRectF(self.x(hz) - 20, self.height() - self.B + 8, 40, 16), Qt.AlignmentFlag.AlignCenter, lab)
        col = self.accent if self.on else QColor("#6d7076")
        if any(self.bars):
            c = QColor(col); c.setAlpha(52); p.setPen(Qt.PenStyle.NoPen); p.setBrush(c)
            base, tall = self.height() - self.B, (self.height() - self.T - self.B) * 0.72
            wide = (self.x(L.BARS[1]) - self.x(L.BARS[0])) - 2
            for f, b in zip(L.BARS, self.bars):
                if b > 0.004: p.drawRect(QRectF(self.x(f) - wide / 2, base - b * tall, wide, b * tall))
            p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        for i, (hz, db) in enumerate(zip(E.GRID, self.resp)):
            q = QPointF(self.x(hz), self.y(db))
            path.lineTo(q) if i else path.moveTo(q)
        fill = QPainterPath(path)
        fill.lineTo(right, self.y(0)); fill.lineTo(self.L, self.y(0)); fill.closeSubpath()
        c = QColor(col); c.setAlpha(38)
        p.fillPath(fill, c)
        p.setPen(QPen(col, 2.5)); p.drawPath(path)
        if self.on and self.extra and any(self.extra):      # dashed: what you hear with the song's correction
            tuned = QPainterPath()
            for i, (hz, db) in enumerate(zip(E.GRID, self.heard_curve())):
                q = QPointF(self.x(hz), self.y(db))
                tuned.lineTo(q) if i else tuned.moveTo(q)
            p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor(TEXT), 1.5, Qt.PenStyle.DashLine)); p.drawPath(tuned)
        pts = self.pts()
        act = self.drag[0] if self.drag else self.hover if self.hover is not None else self.sel if self.hasFocus() else None
        for i, q in enumerate(pts):
            p.setPen(QPen(col, 2)); p.setBrush(col if i == act else QColor(PANEL))
            p.drawEllipse(q, 7 if i == act else 5, 7 if i == act else 5)
        if act is not None:
            g = self.v["bands"][act]
            t = f"{self.LABELS[act]}Hz  {g:+.1f} dB".replace("-", "\u2212").replace("kHz", " kHz")
            t = t if "k" in self.LABELS[act] else t.replace("Hz", " Hz")
            w = p.fontMetrics().horizontalAdvance(t) + 18
            q = pts[act]
            r = QRectF(max(self.L, min(right - w, q.x() - w / 2)), q.y() - 38 if q.y() > 58 else q.y() + 14, w, 24)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(TEXT)); p.drawRoundedRect(r, 5, 5)
            p.setPen(QColor(BG)); p.drawText(r, Qt.AlignmentFlag.AlignCenter, t)


class IconButton(QAbstractButton):
    def __init__(self, kind, tip, size=44, solid=False):
        super().__init__()
        self.kind, self.solid, self.accent = kind, solid, QColor(ACCENT)
        self.setFixedSize(size, size)
        self.setToolTip(tip); self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, _): self.update()
    def leaveEvent(self, _): self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s, on = self.width(), self.isEnabled()
        p.setPen(QPen(QColor(TEXT), 2) if self.hasFocus() else Qt.PenStyle.NoPen)
        base = self.accent if self.solid else QColor(LINE)
        if self.solid or self.underMouse() or self.hasFocus():
            p.setBrush((base.lighter(110) if self.underMouse() else base) if on else QColor(LINE))
            p.drawEllipse(QRectF(1, 1, s - 2, s - 2))
        p.translate(s / 2, s / 2); u = s / 44 * (1 if self.solid else 1.05)
        p.scale(u, u); p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BG if self.solid and on else TEXT if on else "#6d7076"))
        tri = lambda x, d: QPainterPath_poly([(x, -8), (x, 8), (x + 13 * d, 0)])
        if self.kind == "play": p.drawPath(tri(-5, 1))
        elif self.kind == "pause": p.drawRoundedRect(QRectF(-7, -8, 5, 16), 1, 1); p.drawRoundedRect(QRectF(2, -8, 5, 16), 1, 1)
        elif self.kind == "next": p.drawPath(tri(-7, 1)); p.drawRect(QRectF(6, -8, 3, 16))
        elif self.kind == "prev": p.drawPath(tri(7, -1)); p.drawRect(QRectF(-9, -8, 3, 16))


def QPainterPath_poly(pts):
    path = QPainterPath(QPointF(*pts[0]))
    for q in pts[1:]:
        path.lineTo(QPointF(*q))
    path.closeSubpath()
    return path


class Art(QWidget):
    def __init__(self):
        super().__init__()
        self.pm = None
        self.setFixedSize(300, 300)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath(); clip.addRoundedRect(QRectF(self.rect()), 6, 6); p.setClipPath(clip)
        if self.pm:
            s = min(self.pm.width(), self.pm.height())
            p.drawPixmap(QRectF(self.rect()), self.pm, QRectF((self.pm.width() - s) / 2, (self.pm.height() - s) / 2, s, s))
        else:
            p.fillRect(self.rect(), QColor(PANEL))
            p.setPen(QColor(DIM)); p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No artwork")


class Elided(QLabel):
    def __init__(self):
        super().__init__()
        self.full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def put(self, t):
        self.full = t
        self.setToolTip(t)
        self.fit()

    def fit(self):
        super().setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width()))

    def resizeEvent(self, e):
        super().resizeEvent(e); self.fit()


class JumpSlider(QSlider):
    """Slider that jumps to where you click."""
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            t = max(0, min(1, (e.position().x() - 8) / max(1, self.width() - 16)))
            self.setValue(round(self.minimum() + t * (self.maximum() - self.minimum())))
        super().mousePressEvent(e)


class Tone(QWidget):
    """Labelled slider for one tone control."""
    moved = pyqtSignal(float)
    pointed = pyqtSignal(bool)

    def enterEvent(self, _): self.pointed.emit(True)
    def leaveEvent(self, _): self.pointed.emit(self.sl.hasFocus())

    def eventFilter(self, _, e):
        if e.type() == e.Type.FocusIn: self.pointed.emit(True)
        elif e.type() == e.Type.FocusOut: self.pointed.emit(False)
        return False

    def __init__(self, name, lo, hi, scale, fmt, neutral, tip):
        super().__init__()
        self.scale, self.fmt, self.neutral = scale, fmt, neutral
        self.val = QLabel(); self.val.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.sl = QSlider(Qt.Orientation.Horizontal)
        self.sl.setRange(round(lo * scale), round(hi * scale)); self.sl.setAccessibleName(name); self.sl.installEventFilter(self); self.setToolTip(tip)
        g = QGridLayout(self); g.setContentsMargins(0, 0, 0, 0); g.setVerticalSpacing(4)
        g.addWidget(QLabel(name), 0, 0); g.addWidget(self.val, 0, 1); g.addWidget(self.sl, 1, 0, 1, 2)
        self.sl.valueChanged.connect(self._ch)

    def _ch(self, n):
        self.val.setText(self.fmt(n / self.scale)); self.moved.emit(n / self.scale)

    def put(self, v):
        self.sl.blockSignals(True); self.sl.setValue(round(v * self.scale)); self.sl.blockSignals(False)
        self.val.setText(self.fmt(v))

    def mouseDoubleClickEvent(self, _):
        self.sl.setValue(round(self.neutral * self.scale))


def clock(us):
    s = max(0, int(us / 1e6))
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.st, self.p, self.audio = E.load_state(), None, None
        self.artist, self.art_url, self.node = None, None, None
        self.song, self.adj = None, [0.0] * 10
        self.source, self.sug = "manual", None      # source: auto, artist, genre or manual
        self.pos_at, self.hold_until, self.accent = (0, time.monotonic()), 0, QColor(ACCENT)
        self.setWindowTitle("Afterglow"); self.setObjectName("win"); self.resize(1040, 790); self.setMinimumSize(940, 740)
        self.net = QNetworkAccessManager(self)
        self.worker = S.Worker(); self.worker.start()
        self.build(); self.style_up(); self.show_values()
        self.saver = QTimer(self, singleShot=True, interval=600, timeout=self.save_all)
        self.tick = QTimer(self, interval=250, timeout=self.show_pos); self.tick.start()
        self.bus = Bus(); self.bus.player.connect(self.on_player); self.bus.audio.connect(self.on_audio)
        self.bus.genres.connect(self.on_genres); self.look = G.Lookup(self.bus.genres.emit)
        self.bus.seen.connect(self.curve.show_sound); self.bus.heard.connect(self.on_heard); self.ear = L.Listener(self.bus.heard.emit, self.bus.seen.emit); self.ear.start()
        self.poll = Poller(self.bus); self.poll.start(); self.new = None; self.bus.update.connect(self.on_update)

    def save_all(self):
        E.save_state(self.st); S.persist(self.st["values"], self.st["enabled"])

    # ---- layout
    def build(self):
        root = QHBoxLayout(self); root.setContentsMargins(28, 28, 28, 24); root.setSpacing(32)
        left = QVBoxLayout(); left.setSpacing(0); root.addLayout(left)
        self.art = Art(); left.addWidget(self.art); left.addSpacing(18)
        self.title, self.sub, self.album = Elided(), Elided(), Elided()
        self.title.setObjectName("title"); self.sub.setObjectName("sub"); self.album.setObjectName("dim")
        for w in (self.title, self.sub, self.album):
            left.addWidget(w); left.addSpacing(3)
        left.addSpacing(10)
        self.seek = JumpSlider(Qt.Orientation.Horizontal); self.seek.setAccessibleName("Position"); self.seek.setRange(0, 1000)
        self.seek.sliderReleased.connect(self.do_seek); left.addWidget(self.seek)
        row = QHBoxLayout(); self.t0, self.t1 = QLabel("0:00"), QLabel("0:00")
        for w in (self.t0, self.t1): w.setObjectName("dim")
        row.addWidget(self.t0); row.addStretch(); row.addWidget(self.t1); left.addLayout(row); left.addSpacing(6)
        row = QHBoxLayout(); row.setSpacing(14); row.addStretch()
        self.prev, self.play, self.next = IconButton("prev", "Previous"), IconButton("play", "Play or pause (Space)", 56, True), IconButton("next", "Next")
        self.prev.clicked.connect(lambda: self.media("Previous")); self.play.clicked.connect(self.toggle_play)
        self.next.clicked.connect(lambda: self.media("Next"))
        for b in (self.prev, self.play, self.next): row.addWidget(b)
        row.addStretch(); left.addLayout(row); left.addStretch()
        row = QHBoxLayout(); row.setSpacing(12); row.addWidget(QLabel("Volume"))
        self.vol = JumpSlider(Qt.Orientation.Horizontal); self.vol.setRange(0, 100); self.vol.setAccessibleName("Volume")
        self.vol.valueChanged.connect(self.do_volume); row.addWidget(self.vol)
        self.volt = QLabel("--"); self.volt.setFixedWidth(38); self.volt.setAlignment(Qt.AlignmentFlag.AlignRight); row.addWidget(self.volt)
        left.addLayout(row)

        right = QVBoxLayout(); right.setSpacing(0); root.addLayout(right, 1)
        self.banner = QFrame(); self.banner.setObjectName("banner"); b = QHBoxLayout(self.banner); b.setContentsMargins(14, 10, 10, 10)
        self.btext = QLabel(); self.btext.setWordWrap(True); b.addWidget(self.btext, 1)
        self.bfix = QPushButton("Use laptop mic"); self.bfix.clicked.connect(self.fix_stereo); b.addWidget(self.bfix)
        right.addWidget(self.banner); self.banner.hide()
        head = QHBoxLayout(); self.pname = QLabel(); self.pname.setObjectName("title"); head.addWidget(self.pname); head.addStretch()
        self.auto = QCheckBox("Auto EQ for each artist"); self.auto.setChecked(self.st["auto"]); self.auto.toggled.connect(self.set_auto)
        self.power = QCheckBox("EQ on"); self.power.setChecked(self.st["enabled"]); self.power.toggled.connect(self.set_power)
        head.addWidget(self.auto); head.addSpacing(18); head.addWidget(self.power); right.addLayout(head); right.addSpacing(2)
        self.about = QLabel(); self.about.setObjectName("dim"); self.about.setWordWrap(True); self.about.setMinimumHeight(20)
        right.addWidget(self.about); right.addSpacing(12)
        self.strip = QFrame(); self.strip.setObjectName("strip"); b = QHBoxLayout(self.strip); b.setContentsMargins(14, 9, 9, 9); b.setSpacing(8)
        self.stext = QLabel(); self.stext.setWordWrap(True); b.addWidget(self.stext, 1)
        self.use = QPushButton("Use suggestion"); self.use.clicked.connect(self.use_suggestion); b.addWidget(self.use)
        self.keep = QPushButton("Keep"); self.keep.clicked.connect(self.keep_menu); b.addWidget(self.keep)
        self.forget = QPushButton("Back to auto"); self.forget.clicked.connect(self.do_forget); b.addWidget(self.forget)
        right.addWidget(self.strip); right.addSpacing(10)
        row = QHBoxLayout(); row.setSpacing(12)
        self.tune = QCheckBox("Tune to each song"); self.tune.setChecked(self.st["song"]); self.tune.toggled.connect(self.set_tune)
        self.tune.setToolTip("Measures the song as it plays and corrects its balance by up to 3 dB")
        self.tstat = QLabel(); self.tstat.setObjectName("dim"); row.addWidget(self.tune); row.addWidget(self.tstat, 1)
        right.addLayout(row); right.addSpacing(12)
        self.chips = QGridLayout(); self.chips.setSpacing(6); right.addLayout(self.chips); self.fill_chips(); right.addSpacing(14)
        self.curve = Curve(); self.curve.changed.connect(self.edited); right.addWidget(self.curve, 1); right.addSpacing(8)
        self.lever = None; self.curve.pointed.connect(self.point)
        self.why = QLabel(); self.why.setWordWrap(True); self.why.setMinimumHeight(40); self.why.setAlignment(Qt.AlignmentFlag.AlignTop)
        right.addWidget(self.why); right.addSpacing(8)
        db = lambda v: f"{v:+.1f} dB".replace("-", "\u2212") if abs(v) > 0.01 else "0 dB"
        self.bass = Tone("Bass", -12, 12, 2, db, 0, "Low end below about 100 Hz")
        self.treble = Tone("Treble", -12, 12, 2, db, 0, "Air and cymbals above about 7 kHz")
        self.width_ = Tone("Stereo width", 0.5, 1.5, 20, lambda v: f"{v * 100:.0f}%", 1.0, "100% is the original mix")
        row = QHBoxLayout(); row.setSpacing(26)
        for k, w in (("bass", self.bass), ("treble", self.treble), ("width", self.width_)):
            w.moved.connect(lambda x, k=k: self.tone(k, x)); w.pointed.connect(lambda on, k=k: self.point(k if on else None)); row.addWidget(w)
        right.addLayout(row); right.addSpacing(18)
        row = QHBoxLayout(); row.setSpacing(8)
        self.save = QPushButton("Save as preset\u2026"); self.save.clicked.connect(self.do_save)
        self.reset = QPushButton("Undo changes"); self.reset.clicked.connect(self.undo)
        for w in (self.save, self.reset): row.addWidget(w)
        row.addStretch(); self.stat = QLabel("Checking your sound\u2026"); self.stat.setObjectName("dim"); row.addWidget(self.stat)
        self.upb = QPushButton(); self.upb.clicked.connect(self.do_update); self.upb.hide(); row.addWidget(self.upb)
        right.addLayout(row)

    def fill_chips(self):
        while self.chips.count():
            self.chips.takeAt(0).widget().deleteLater()
        self.chip = {}
        for i, n in enumerate([*E.PRESETS, *self.st["user_presets"]]):
            b = QPushButton(n); b.setCheckable(True); b.setProperty("chip", True)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _, n=n: self.pick(n))
            if n in self.st["user_presets"]:
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda pt, n=n, b=b: self.chip_menu(n, b.mapToGlobal(pt)))
                b.setToolTip("Right-click to delete")
            self.chips.addWidget(b, i // 6, i % 6); self.chip[n] = b
        for c in range(6): self.chips.setColumnStretch(c, 1)

    def style_up(self):
        a = self.accent.name()
        self.setStyleSheet(f"""
          #win {{ background: {BG}; }} QWidget {{ color: {TEXT}; font-size: 13px; }}
          #title {{ font-size: 21px; font-weight: 600; }} #sub {{ font-size: 15px; }} #dim {{ color: {DIM}; }}
          #banner {{ background: #3a2f1c; border-radius: 6px; margin-bottom: 14px; }}
          #strip {{ background: {PANEL}; border-radius: 6px; }} #strip QPushButton {{ background: {LINE}; }}
          #strip QPushButton:hover {{ background: #41454c; }}
          QToolTip, QMenu {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE}; }}
          QMenu::item:selected {{ background: {LINE}; }}
          QPushButton {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 5px; padding: 7px 12px; }}
          QPushButton:hover {{ background: {LINE}; }} QPushButton:focus {{ border-color: {TEXT}; }}
          QPushButton:disabled {{ color: #6d7076; }}
          QPushButton[chip="true"] {{ padding: 7px 4px; }}
          QPushButton[chip="true"]:checked {{ background: {a}; border-color: {a}; color: {BG}; font-weight: 600; }}
          QPushButton[chip="true"]:checked:focus {{ border-color: {TEXT}; }}
          QCheckBox {{ spacing: 8px; }}
          QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #70747b; border-radius: 4px; background: {PANEL}; }}
          QCheckBox::indicator:checked {{ background: {a}; border-color: {a}; image: url("{CHECK}"); }} QCheckBox:focus {{ text-decoration: underline; }}
          QSlider {{ min-height: 20px; }}
          QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
          QSlider::sub-page:horizontal {{ background: {a}; border-radius: 2px; }}
          QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {TEXT}; }}
          QSlider::handle:horizontal:focus {{ background: {a}; }}
          QSlider::handle:horizontal:disabled {{ background: #6d7076; }}""")
        self.curve.accent = self.play.accent = self.accent
        self.curve.update(); self.play.update()

    # ---- EQ
    def preset_values(self, n):
        return E.PRESETS.get(n) or self.st["user_presets"].get(n)

    def dirty(self):
        return self.st["values"] != self.st["base"]

    def short(self):
        a = G.main_artist(self.artist or "")
        return a if len(a) < 26 else a[:24] + "\u2026"

    def show_values(self):
        v, n, d = self.st["values"], self.st["name"], self.dirty()
        self.pname.setText(n + (" (changed)" if d else ""))
        exact = self.preset_values(n) and E.clean(self.preset_values(n)) == self.st["base"]
        self.about.setText(E.ABOUT.get(n, "Your preset.") if exact else "A blend made for this artist." if self.source == "auto" else "Your saved sound.")
        for k, b in self.chip.items(): b.setChecked(k == n and bool(exact))
        self.bass.put(v["bass"]); self.treble.put(v["treble"]); self.width_.put(v["width"])
        self.curve.extra = self.adj if self.tuning() else None
        self.curve.load(v, self.st["enabled"]); self.reset.setVisible(d)
        self.show_tune(); self.show_why()
        self.show_strip()

    def show_strip(self):
        a, s = self.artist, self.sug
        self.strip.setVisible(bool(a and s))
        if not (a and s): return
        kept = self.source in ("artist", "genre") and not self.dirty()
        matches = self.st["values"] == s["values"]
        who = self.short() if self.source != "genre" else f"all {s['genre']}"
        if kept: t = f"<b>Kept for {html.escape(who)}.</b> This plays every time."
        elif self.source == "auto" and not self.dirty(): t = f"<b>Suggested for {html.escape(self.short())}.</b> {html.escape(s['why'])}"
        else: t = f"<b>Suggestion for {html.escape(self.short())}: {html.escape(s['name'])}.</b> {html.escape(s['why'])}"
        self.stext.setText(t)
        self.use.setVisible(not kept and not matches)
        self.keep.setVisible(not kept)
        self.forget.setVisible(kept)

    def apply(self):
        self.send(); self.show_values(); self.saver.start()

    def point(self, lever):
        self.lever = lever; self.show_why()

    def show_why(self):
        v, adj = self.st["values"], self.adj if self.tuning() else None
        k = self.lever if self.lever is not None else W.biggest(v, adj)
        if not self.st["enabled"]: self.why.setText("The EQ is off, so you're hearing the original sound."); return
        if k is None: self.why.setText("Nothing is changed. Point at the curve or a slider to see what it does."); return
        name, t = W.explain(k, v, adj)
        self.why.setText(f"<b>{'Biggest change, ' + (name if name[0].isdigit() else name.lower()) if self.lever is None else name}:</b> {html.escape(t)}")

    # ---- per-song tuning
    def tuning(self):
        return self.st["song"] and self.st["enabled"] and self.st["name"] != "Flat" and bool(self.song)

    def send(self):
        v = self.st["values"]
        if self.tuning(): v = E.with_song(v, self.adj)
        self.ear.eq = E.at_bands(v, self.st["enabled"]) if self.audio and self.audio["hears_eq"] else None
        self.worker.eq(v, self.st["enabled"])

    def set_tune(self, on):
        self.st["song"] = on; self.aim(); self.apply()

    def aim(self):
        """Point the listener at the current song, only while it is really playing through the EQ."""
        p, a = self.p, self.audio
        song = L.song_key(p["artist"], p["title"]) if p and p["title"] else None
        if song != self.song:
            self.song = song; self.adj = self.ear.adjust(song) if song else [0.0] * 10
            self.send(); self.show_values()
        ok = self.tuning() and p["playing"] and a and a["eq"] and a["active"] and not a["call"]
        self.ear.set(song if ok else None, a["eq"] if a else None)
        self.watch()

    def watch(self):
        """Only work out the live spectrum while someone can see it."""
        p, a = self.p, self.audio
        self.curve.after = bool(a and a["hears_eq"])
        self.ear.watch = bool(self.st["spectrum"] and self.isVisible() and not self.isMinimized() and p and p["playing"]
                              and a and a["eq"] and a["active"] and not a["call"])

    def on_update(self, u):
        self.new = u; self.upb.setText(f"Update to {u['version']}"); self.upb.show()
        self.upb.setToolTip("Closes Afterglow, installs the new version and opens it again. Your settings are kept." if U.SELF else "Opens the download page.")

    def do_update(self):
        self.save_all()
        if U.go(self.new): self.leave()

    def leave(self):
        self.quitting = True; self.save_all(); self.ear.save(); self.ear._stop(); QApplication.quit()

    def set_updates(self, on):
        self.st["updates"] = on; self.saver.start()

    def set_spectrum(self, on):
        self.st["spectrum"] = on; self.saver.start(); self.watch()

    def showEvent(self, e): super().showEvent(e); self.watch()

    def hideEvent(self, e): super().hideEvent(e); self.watch()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange: self.watch()

    def on_heard(self, key):
        if key != self.song: return
        adj = self.ear.adjust(key)
        if adj != self.adj:
            self.adj = adj; self.send(); self.show_values()
        else: self.show_tune()

    def show_tune(self):
        if not self.st["song"] or not self.song: t = ""
        elif self.st["name"] == "Flat": t = "Off while Flat is selected"
        elif not self.st["enabled"]: t = "Off while the EQ is off"
        else:
            secs = self.ear.songs.get(self.song, {}).get("secs", 0)
            big = sorted((i for i in range(10) if self.adj[i]), key=lambda i: -abs(self.adj[i]))[:3]
            t = ", ".join(f"{self.adj[i]:+g} dB at {Curve.LABELS[i].replace('k', ' k')}{'' if 'k' in Curve.LABELS[i] else ' '}Hz" for i in sorted(big)).replace("-", "\u2212")
            if secs < L.FULL: t = f"Listening, {round(100 * secs / L.FULL)}%" + (f": {t}" if t else "")
            elif not t: t = "This song is already well balanced"
        self.tstat.setText(t)

    def load(self, name, values, source):
        self.source = source
        self.st["name"], self.st["values"], self.st["base"] = name, E.clean(values), E.clean(values)
        self.apply()

    def pick(self, n): self.load(n, self.preset_values(n), "manual")

    def undo(self):
        self.st["values"] = E.clean(self.st["base"]); self.apply()

    def edited(self): self.apply()

    def tone(self, k, x):
        self.st["values"][k] = x; self.apply()

    def set_power(self, on):
        self.st["enabled"] = on; self.apply()

    # ---- suggestions: kept for artist > kept for genre > suggestion
    def refresh_suggestion(self):
        if self.artist:
            self.sug = G.suggest(self.artist, self.look.tags(self.artist))
            if self.st["online"]: self.look.want(self.artist)
        else: self.sug = None

    def auto_apply(self):
        k = G.main_artist(self.artist).lower()
        mine, genre = self.st["artists"].get(k), self.st["genres"].get(self.sug["genre"] or "")
        if mine: self.load(mine["name"], mine["values"], "artist")
        elif genre: self.load(genre["name"], genre["values"], "genre")
        else: self.use_suggestion()

    def use_suggestion(self): self.load(self.sug["name"], self.sug["values"], "auto")

    def on_genres(self, artist):
        if artist != self.artist: return
        old = self.sug; self.refresh_suggestion()
        # never replace something you picked or changed by hand
        if self.st["auto"] and self.source in ("auto", "genre") and not self.dirty() and old != self.sug: self.auto_apply()
        else: self.show_values()

    def set_auto(self, on):
        self.st["auto"] = on; self.saver.start()
        if on and self.artist: self.auto_apply()

    def set_online(self, on):
        self.st["online"] = on; self.saver.start()
        if on: self.refresh_suggestion(); self.show_values()

    def keep_menu(self):
        m = QMenu(self); g = self.sug["genre"]
        one = m.addAction(f"For {self.short()}".replace("&", "&&")); two = m.addAction(f"For all {g}") if g else None
        got = m.exec(self.keep.mapToGlobal(self.keep.rect().bottomLeft()))
        if got is one: self.do_keep("artists")
        elif got and got is two: self.do_keep("genres")

    def do_keep(self, kind):
        k = G.main_artist(self.artist).lower() if kind == "artists" else self.sug["genre"]
        name = self.st["name"]
        if self.dirty(): name = f"My {self.short() if kind == 'artists' else k}"
        self.st[kind][k] = {"name": name, "values": E.clean(self.st["values"])}
        if kind == "genres": self.st["artists"].pop(G.main_artist(self.artist).lower(), None)
        self.load(name, self.st["values"], kind[:-1])

    def do_forget(self):
        if self.source == "artist": self.st["artists"].pop(G.main_artist(self.artist).lower(), None)
        else: self.st["genres"].pop(self.sug["genre"], None)
        self.auto_apply()

    def do_save(self):
        n, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
        n = n.strip()[:18]
        if not ok or not n: return
        if n in E.PRESETS: n = f"My {n}"[:18]
        self.st["user_presets"][n] = E.clean(self.st["values"])
        self.fill_chips(); self.pick(n)

    def chip_menu(self, n, pt):
        m = QMenu(self); d = m.addAction(f"Delete {n}".replace("&", "&&"))
        if m.exec(pt) is d:
            del self.st["user_presets"][n]
            self.fill_chips(); self.show_values(); self.saver.start()

    # ---- player
    def on_player(self, p):
        self.p = p
        for w in (self.prev, self.play, self.next): w.setEnabled(bool(p))
        self.seek.setEnabled(bool(p and p["can_seek"] and p["length"]))
        self.title.put(p["title"] if p else "Nothing playing")
        self.sub.put(p["artist"] if p else "Start a song in Spotify or any browser tab")
        self.album.put(p["album"] if p else "")
        self.play.kind = "pause" if p and p["playing"] else "play"; self.play.update()
        if p and time.monotonic() > self.hold_until: self.pos_at = (p["pos"], time.monotonic())
        self.load_art(p["art"] if p else "")
        a = p["artist"] if p else self.artist
        if a != self.artist:
            self.artist = a; self.refresh_suggestion()
            if self.st["auto"] and a: self.auto_apply()
            else: self.source = "manual"; self.show_values()
        self.aim()

    def load_art(self, url):
        if url == self.art_url: return
        self.art_url = url
        u = QUrl(url)
        if u.isLocalFile(): self.set_art(QImage(u.toLocalFile()))
        elif u.scheme() == "https":
            r = self.net.get(QNetworkRequest(u))
            def done():
                if self.art_url == url: self.set_art(QImage.fromData(r.readAll()))
                r.deleteLater()
            r.finished.connect(done)
        else: self.set_art(QImage())

    def set_art(self, img):
        self.art.pm = None if img.isNull() else QPixmap.fromImage(img)
        self.accent = QColor(ACCENT) if img.isNull() else accent_from(img)
        self.art.update(); self.style_up()

    def show_pos(self):
        p = self.p
        if not p or not p["length"]:
            self.t0.setText("0:00"); self.t1.setText("0:00"); self.seek.setValue(0); return
        pos = self.pos_at[0] + ((time.monotonic() - self.pos_at[1]) * 1e6 if p["playing"] else 0)
        pos = min(pos, p["length"])
        if self.seek.isSliderDown(): pos = self.seek.value() / 1000 * p["length"]
        else: self.seek.setValue(round(1000 * pos / p["length"]))
        self.t0.setText(clock(pos)); self.t1.setText(clock(p["length"]))

    def do_seek(self):
        if not self.p: return
        us = int(self.seek.value() / 1000 * self.p["length"])
        self.pos_at, self.hold_until = (us, time.monotonic()), time.monotonic() + 1.5
        self.media("SetPosition", us)

    def media(self, action, us=None):
        if self.p: self.worker.media(self.p, action, us)
        QTimer.singleShot(350, self.poll.kick.set)

    def toggle_play(self): self.media("PlayPause")

    # ---- audio device
    def do_volume(self, n):
        self.volt.setText(f"{n}%"); self.vol_hold = time.monotonic() + 1.5
        if self.audio: self.worker.volume(n)

    def on_audio(self, a):
        self.audio = a
        if a["eq"] != self.node:
            self.node = self.worker.node_id = a["eq"]
        if (a["eq"], a["hears_eq"]) != getattr(self, "route", None):
            self.route = (a["eq"], a["hears_eq"]); self.send()
        self.aim()
        if a["volume"] is not None and not self.vol.isSliderDown() and time.monotonic() > getattr(self, "vol_hold", 0):
            self.vol.blockSignals(True); self.vol.setValue(min(100, a["volume"])); self.vol.blockSignals(False)
            self.volt.setText(f"{a['volume']}%")
        self.btext.setText(a["problem"]); self.banner.setVisible(bool(a["problem"]))
        self.bfix.setText(a["fix"]); self.bfix.setVisible(bool(a["fix"])); self.stat.setText(a["status"])

    def fix_stereo(self):
        if self.audio: self.worker.fix(self.audio)
        QTimer.singleShot(1800, self.poll.kick.set)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Space: self.toggle_play()
        else: super().keyPressEvent(e)

    def raise_up(self):
        self.show(); self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized); self.raise_(); self.activateWindow()

    def closeEvent(self, e):
        if QSystemTrayIcon.isSystemTrayAvailable() and getattr(self, "tray", None) and not getattr(self, "quitting", False): e.ignore(); self.hide()
        else: self.save_all(); self.ear.save(); self.ear._stop()


class App(QApplication):
    """On a Mac, Cmd+Q must quit (closing the window only hides it) and clicking the Dock icon brings the window back."""
    win = None

    def event(self, e):
        if sys.platform == "darwin" and self.win:
            if e.type() == QEvent.Type.Quit:
                self.win.quitting = True
            elif e.type() == QEvent.Type.ApplicationActivate and not self.win.isVisible():
                self.win.raise_up()
        return super().event(e)


def main():
    if getattr(sys, "frozen", False):       # the built Windows and Mac apps have no console, so keep a small log
        E.DATA_DIR.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(E.DATA_DIR / "log.txt", "w", encoding="utf-8", buffering=1)
    app = App(sys.argv); app.setApplicationName("Afterglow"); app.setDesktopFileName("afterglow")
    shot = sys.argv[sys.argv.index("--shot") + 1] if "--shot" in sys.argv else None
    stop = S.setup()
    if stop:
        QMessageBox.information(None, "Afterglow", stop)
        return 1
    icon = QIcon(str(Path(__file__).with_name("afterglow.svg"))); app.setWindowIcon(icon)
    if not shot:
        s = QLocalSocket(); s.connectToServer("afterglow-ui")
        if s.waitForConnected(300): return 0          # already running: that copy shows its window
        QLocalServer.removeServer("afterglow-ui"); srv = QLocalServer(); srv.listen("afterglow-ui")
        if U.at_start(E.load_state()): return 0
    w = Window(); w.show()
    if shot:
        def grab():
            w.grab().save(shot); w.ear.save(); w.ear._stop(); app.quit()
        QTimer.singleShot(int(float(sys.argv[-1]) * 1000) if sys.argv[-1].isdigit() else 3500, grab); return app.exec()
    srv.newConnection.connect(lambda: (srv.nextPendingConnection().deleteLater(), w.raise_up()))
    app.setQuitOnLastWindowClosed(False)
    w.tray = QSystemTrayIcon(icon, w); w.tray.setToolTip("Afterglow"); m = QMenu()
    for t, f in (("Show Afterglow", w.raise_up), ("Play or pause", w.toggle_play), ("Next track", lambda: w.media("Next"))):
        m.addAction(t).triggered.connect(lambda _, f=f: f())
    m.addSeparator(); o = m.addAction("Look up genres online"); o.setCheckable(True); o.setChecked(w.st["online"]); o.toggled.connect(w.set_online)
    o = m.addAction("Live spectrum"); o.setCheckable(True); o.setChecked(w.st["spectrum"]); o.toggled.connect(w.set_spectrum)
    if getattr(sys, "frozen", False) and U.asset_name():
        o = m.addAction("Update automatically" if U.SELF else "Tell me about updates"); o.setCheckable(True); o.setChecked(w.st["updates"]); o.toggled.connect(w.set_updates)
        U.Checker(w.st, w.bus.update.emit).start()
    o = m.addAction(f"Afterglow {E.VERSION}"); o.setEnabled(False)
    m.addAction("Quit").triggered.connect(w.leave)
    w.tray.setContextMenu(m)
    w.tray.activated.connect(lambda r: r == QSystemTrayIcon.ActivationReason.Trigger and (w.hide() if w.isVisible() else w.raise_up()))
    w.tray.show(); app.win = w
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
