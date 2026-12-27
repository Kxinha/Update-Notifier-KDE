# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every icon is painted at runtime, so any style/colour/animation combo works.

Nothing in here knows about packages: it takes a style, a colour, an animation
phase and a small bag of counters, and gives back a QIcon. That is the whole
reason there are no SVG files any more - a file per shape per colour was 35
files for five shapes, and it could never animate.

The mark of the project is an arrow coming down into a tray: the universally
understood "there is something to fetch" glyph, drawn as geometry so it never
depends on an installed font or icon theme.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

# The accent the application icon is drawn in, independent of any state colour.
ACCENT = "#4a9eff"

ICON_STYLES = [
    # -- the project's own mark ---------------------------------------
    ("arrow_tray", "Arrow into a tray"),
    ("arrow_tile", "Arrow on a tile"),
    ("arrow", "Download arrow"),
    ("arrow_circle", "Arrow in a circle"),
    ("arrow_up", "Upgrade arrow"),
    ("arrow_double", "Double arrow"),
    # -- refreshing ---------------------------------------------------
    ("refresh", "Refresh"),
    ("refresh_double", "Refresh (two arrows)"),
    ("sync", "Sync"),
    ("clock", "Clock"),
    # -- packages -----------------------------------------------------
    ("box", "Package"),
    ("box_solid", "Package (solid)"),
    ("box_open", "Open package"),
    ("crate", "Crate"),
    ("stack", "Layers"),
    ("pile", "Three packages"),
    ("gift", "Package with a ribbon"),
    ("truck", "Delivery"),
    ("disc", "Install disc"),
    ("cloud", "Cloud download"),
    # -- security -----------------------------------------------------
    ("shield", "Shield"),
    ("shield_check", "Shield with a tick"),
    ("shield_alert", "Shield with a warning"),
    ("warn", "Warning triangle"),
    ("check", "Tick"),
    # -- alerts -------------------------------------------------------
    ("bell", "Bell"),
    ("bell_dot", "Bell with a dot"),
    # -- the machine --------------------------------------------------
    ("gear", "Cog"),
    ("gear_arrow", "Cog with an arrow"),
    ("chip", "Chip"),
    ("terminal", "Terminal"),
    ("rocket", "Rocket"),
    ("power", "Power (reboot)"),
    # -- geometry -----------------------------------------------------
    ("hex", "Hexagon"),
    ("hex_arrow", "Hexagon with an arrow"),
    ("ring", "Ring meter"),
    ("bar", "Bar meter"),
    ("dot", "Dot"),
    ("dot_ring", "Dot with a ring"),
    ("led", "LED tile"),
    ("count", "Number only"),
]

# Styles that carry their own colours and so must not be tinted per state.
FIXED_BRAND_STYLES = {"arrow_tile"}

# Styles that paint right up to their box. Scaling them past the cell only
# crops the corners off, so the fill setting is capped for these.
EDGE_TO_EDGE_STYLES = {"arrow_tile", "led"}

ANIMATIONS = [
    ("none", "None"),
    # rotation
    ("spin", "Spin"),
    ("spin_slow", "Spin (slow)"),
    ("spin_reverse", "Spin (reverse)"),
    ("tick", "Tick (stepped)"),
    ("swing", "Swing"),
    ("wobble", "Wobble"),
    # scale and fade
    ("pulse", "Pulse (scale)"),
    ("breathe", "Breathe (fade)"),
    ("blink", "Blink"),
    ("flash", "Fast strobe"),
    ("fade_in", "Fade in"),
    ("heartbeat", "Heartbeat"),
    # movement
    ("bounce", "Bounce"),
    ("bob", "Float"),
    ("drop", "Drop in"),
    ("rise", "Rise"),
    ("jiggle", "Jiggle"),
    ("alarm", "Ring like a bell"),
    ("nudge", "Nudge"),
    # overlays
    ("glow", "Glow halo"),
    ("ripple", "Ripple rings"),
    ("sparkle", "Sparkle"),
    ("shimmer", "Shimmer sweep"),
    ("scan", "Scan line"),
    ("radar", "Radar sweep"),
    ("orbit", "Orbiting dots"),
    ("marching", "Marching ants"),
    ("progress", "Progress arc"),
    ("countdown", "Countdown ring"),
    ("rainbow", "Rainbow"),
    # driven by how much is pending
    ("scale_updates", "Grow with the backlog"),
    ("glow_updates", "Glow with the backlog"),
]

BADGE_STYLES = [
    ("circle", "Circle"),
    ("pill", "Pill"),
    ("plain", "Plain number"),
    ("dot", "Dot only"),
]

BADGE_POSITIONS = [
    ("br", "Bottom right"),
    ("bl", "Bottom left"),
    ("tr", "Top right"),
    ("tl", "Top left"),
]


# --------------------------------------------------------------------------
# render context
# --------------------------------------------------------------------------
@dataclass
class RenderCtx:
    """Everything a style may want to know beyond colour and geometry."""
    pending: int = 0            # packages waiting
    security: int = 0           # of those, ones with a security advisory
    critical: int = 0           # of those, kernel or driver
    progress: float = -1.0      # 0..1 while installing, <0 when unknown
    thickness: float = 1.0
    padding: float = 0.04
    scale: float = 1.0          # fills more or less of the tray cell
    badge: bool = False
    badge_text: str = ""
    badge_style: str = "circle"
    badge_position: str = "br"
    badge_color: str = "#0d1117"
    badge_text_color: str = "#ffffff"
    state_dot: str = ""         # colour of the corner dot, "" for none


@dataclass
class AnimState:
    scale: float = 1.0
    alpha: float = 1.0
    glow: float = 0.0
    rotation: float = 0.0
    dx: float = 0.0
    dy: float = 0.0
    ripple: float = -1.0        # 0..1 while a ring expands, <0 when unused
    sparkle: float = 0.0        # 0..1 twinkle intensity
    shimmer: float = -1.0       # 0..1 sweep position, <0 when unused
    scan: float = -1.0          # 0..1 scan line position, <0 when unused
    radar: float = -1.0         # 0..1 sweep angle, <0 when unused
    hue_shift: float = 0.0      # degrees
    orbit: float = -1.0         # 0..1 orbit angle, <0 when unused
    march: float = -1.0         # 0..1 dash offset, <0 when unused
    arc: float = -1.0           # 0..1 of a ring to draw, <0 when unused
    extra: dict = field(default_factory=dict)


def anim_state(animation: str, phase: float, ctx: RenderCtx | None = None) -> AnimState:
    """Turn (animation, phase 0..1, counters) into drawing parameters."""
    ctx = ctx or RenderCtx()
    t = phase % 1.0
    wave = 0.5 + 0.5 * math.sin(t * 2 * math.pi)
    # Twelve pending packages is treated as "a lot"; past that the effects stop
    # growing, because an icon that keeps swelling with a 400 package Rawhide
    # sync would just be a blob.
    backlog = min(1.0, ctx.pending / 12.0)
    st = AnimState()

    if animation == "spin":
        st.rotation = t * 360.0
    elif animation == "spin_slow":
        st.rotation = t * 180.0
    elif animation == "spin_reverse":
        st.rotation = -t * 360.0
    elif animation == "tick":
        st.rotation = math.floor(t * 8.0) * 45.0
    elif animation == "swing":
        st.rotation = 22.0 * math.sin(t * 2 * math.pi)
    elif animation == "wobble":
        st.rotation = 16.0 * math.sin(t * 2 * math.pi)
    elif animation == "pulse":
        st.scale = 0.88 + 0.22 * wave
    elif animation == "breathe":
        st.alpha = 0.45 + 0.55 * wave
        st.scale = 0.95 + 0.07 * wave
    elif animation == "blink":
        st.alpha = 1.0 if t < 0.5 else 0.18
    elif animation == "flash":
        st.alpha = 1.0 if (t * 4.0) % 1.0 < 0.5 else 0.15
    elif animation == "fade_in":
        st.alpha = min(1.0, t * 1.8)
        st.scale = 0.72 + 0.28 * min(1.0, t * 1.4)
    elif animation == "heartbeat":
        # two quick beats, then a rest
        if t < 0.14:
            st.scale = 1.0 + 0.26 * math.sin(t / 0.14 * math.pi)
        elif t < 0.30:
            st.scale = 1.0 + 0.16 * math.sin((t - 0.14) / 0.16 * math.pi)
    elif animation == "bounce":
        st.dy = -abs(math.sin(t * math.pi)) * 0.16
    elif animation == "bob":
        st.dy = 0.06 * math.sin(t * 2 * math.pi)
    elif animation == "drop":
        # falls in from above, then settles: the download gesture
        f = min(1.0, t * 1.6)
        st.dy = -(1.0 - f) * 0.55
        st.alpha = 0.25 + 0.75 * f
        if t > 0.72:
            st.scale = 1.0 + 0.10 * math.sin((t - 0.72) / 0.28 * math.pi)
    elif animation == "rise":
        f = min(1.0, t * 1.6)
        st.dy = (1.0 - f) * 0.55
        st.alpha = 0.25 + 0.75 * f
    elif animation == "jiggle":
        st.dx = 0.05 * math.sin(t * 8 * math.pi)
    elif animation == "alarm":
        # a bell rings in bursts, not continuously
        if t < 0.45:
            st.rotation = 18.0 * math.sin(t / 0.45 * 6 * math.pi)
    elif animation == "nudge":
        if t < 0.30:
            st.dx = 0.08 * math.sin(t / 0.30 * 2 * math.pi)
    elif animation == "glow":
        st.glow = 0.25 + 0.75 * wave
    elif animation == "ripple":
        st.ripple = t
        st.scale = 0.94
    elif animation == "sparkle":
        st.sparkle = wave
        st.glow = 0.30 * wave
    elif animation == "shimmer":
        st.shimmer = t
    elif animation == "scan":
        st.scan = t
    elif animation == "radar":
        st.radar = t
    elif animation == "orbit":
        st.orbit = t
    elif animation == "marching":
        st.march = t
    elif animation == "progress":
        # a real bar when there is one to show, a sweep otherwise
        st.arc = ctx.progress if ctx.progress >= 0.0 else t
        st.scale = 0.86
    elif animation == "countdown":
        st.arc = 1.0 - t
        st.scale = 0.86
    elif animation == "rainbow":
        st.hue_shift = t * 360.0
    elif animation == "scale_updates":
        st.scale = 0.80 + 0.35 * backlog
        st.glow = 0.20 * backlog
    elif animation == "glow_updates":
        st.glow = 0.15 + 0.85 * backlog
        st.alpha = 0.75 + 0.25 * backlog

    return st


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _pen(color: QColor, width: float, cap=Qt.RoundCap) -> QPen:
    pen = QPen(color)
    pen.setWidthF(max(0.8, width))
    pen.setCapStyle(cap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _shift_hue(color: QColor, degrees: float) -> QColor:
    if not degrees:
        return color
    h, s, v, a = color.getHsv()
    if h < 0:            # achromatic; give it something to shift
        h, s = 210, max(s, 140)
    return QColor.fromHsv(int((h + degrees) % 360), s, v, a)


def _poly(cx: float, cy: float, r: float, n: int, rot: float = 0.0) -> list[QPointF]:
    return [
        QPointF(cx + r * math.cos(math.radians(rot + i * 360.0 / n)),
                cy + r * math.sin(math.radians(rot + i * 360.0 / n)))
        for i in range(n)
    ]


def _fmt_count(n: int) -> str:
    if n >= 1000:
        return f"{n // 1000}k"
    return str(n)


def _arrow_path(cx: float, cy: float, r: float, up: bool = False,
                shaft: float = 0.30, head: float = 0.62,
                top: float = -1.0, bottom: float = 0.72) -> QPainterPath:
    """A block arrow, tip at the bottom unless up is asked for."""
    s = -1.0 if up else 1.0
    y0, y1 = cy + r * top * s, cy + r * bottom * s
    hw = r * shaft / 2.0
    hh = r * head / 2.0
    path = QPainterPath()
    path.moveTo(cx - hw, y0)
    path.lineTo(cx + hw, y0)
    path.lineTo(cx + hw, y1 - r * 0.42 * s)
    path.lineTo(cx + hh, y1 - r * 0.42 * s)
    path.lineTo(cx, y1)
    path.lineTo(cx - hh, y1 - r * 0.42 * s)
    path.lineTo(cx - hw, y1 - r * 0.42 * s)
    path.closeSubpath()
    return path


def _curved_arrow(p: QPainter, cx: float, cy: float, r: float, color: QColor,
                  width: float, start_deg: float, span_deg: float) -> None:
    """An arc with a solid triangular head at its end. Used by the refresh
    family, where a stroked arrowhead closes up into a blob at 22 px."""
    box = QRectF(cx - r, cy - r, r * 2, r * 2)
    p.setBrush(Qt.NoBrush)
    p.setPen(_pen(color, width, cap=Qt.FlatCap))
    p.drawArc(box, int(start_deg * 16), int(span_deg * 16))

    end = math.radians(start_deg + span_deg)
    ex, ey = cx + r * math.cos(end), cy - r * math.sin(end)
    # tangent at the end of the arc, pointing the way the arc was drawn
    tangent = end + (math.pi / 2 if span_deg > 0 else -math.pi / 2)
    head = width * 1.9
    path = QPainterPath()
    path.moveTo(ex + head * math.cos(tangent), ey - head * math.sin(tangent))
    for side in (tangent + 2.5, tangent - 2.5):
        path.lineTo(ex + head * math.cos(side), ey - head * math.sin(side))
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPath(path)


# --------------------------------------------------------------------------
# the project's own mark: an arrow dropping into a tray
# --------------------------------------------------------------------------
def _draw_mark(p: QPainter, rect: QRectF, color: QColor, weight: float = 1.0,
               tray: bool = True) -> None:
    s = min(rect.width(), rect.height())
    cx = rect.center().x()
    cy = rect.center().y()
    r = s / 2.0
    stroke = max(1.0, s * 0.10 * weight)

    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPath(_arrow_path(cx, cy - r * 0.14, r, top=-0.86, bottom=0.60,
                           shaft=0.30, head=0.66))
    if tray:
        # the tray: two shoulders and a floor, open at the top
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(color, stroke, cap=Qt.RoundCap))
        y = cy + r * 0.66
        p.drawLine(QPointF(cx - r * 0.78, y - r * 0.30), QPointF(cx - r * 0.78, y))
        p.drawLine(QPointF(cx - r * 0.78, y), QPointF(cx + r * 0.78, y))
        p.drawLine(QPointF(cx + r * 0.78, y - r * 0.30), QPointF(cx + r * 0.78, y))


def _draw_tile(p: QPainter, rect: QRectF, tile: QColor, glyph: QColor,
               weight: float = 1.0) -> None:
    s = min(rect.width(), rect.height())
    p.setPen(Qt.NoPen)
    p.setBrush(tile)
    p.drawRoundedRect(rect, s * 0.22, s * 0.22)
    inner = QRectF(rect.left() + s * 0.16, rect.top() + s * 0.16,
                   s * 0.68, s * 0.68)
    _draw_mark(p, inner, glyph, weight)


# --------------------------------------------------------------------------
# styles
# --------------------------------------------------------------------------
def _paint_style(p: QPainter, style: str, rect: QRectF, color: QColor,
                 ctx: RenderCtx, st: AnimState) -> None:
    cx, cy = rect.center().x(), rect.center().y()
    r = rect.width() / 2.0
    w = max(1.0, rect.width() * 0.085 * ctx.thickness)
    p.setPen(_pen(color, w))
    p.setBrush(Qt.NoBrush)

    # ---------------------------------------------------------- the mark
    if style == "arrow_tray":
        _draw_mark(p, rect, color, ctx.thickness)
    elif style == "arrow_tile":
        tile = QColor(ACCENT)
        tile.setAlphaF(color.alphaF())
        glyph = QColor("#0d1117")
        glyph.setAlphaF(color.alphaF())
        _draw_tile(p, rect, tile, glyph, ctx.thickness)
    elif style == "arrow":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(_arrow_path(cx, cy, r, top=-0.92, bottom=0.92))
    elif style == "arrow_circle":
        p.drawEllipse(rect)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(_arrow_path(cx, cy, r * 0.62, top=-0.92, bottom=0.92))
    elif style == "arrow_up":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(_arrow_path(cx, cy, r, up=True, top=-0.92, bottom=0.92))
    elif style == "arrow_double":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for dx, up in ((-0.42, True), (0.42, False)):
            p.drawPath(_arrow_path(cx + r * dx, cy, r * 0.92, up=up,
                                   shaft=0.26, head=0.58, top=-0.90, bottom=0.90))

    # ------------------------------------------------------ refreshing
    elif style == "refresh":
        _curved_arrow(p, cx, cy, r * 0.80, color, w, 60, 260)
    elif style == "refresh_double":
        _curved_arrow(p, cx, cy, r * 0.80, color, w * 0.85, 20, 140)
        _curved_arrow(p, cx, cy, r * 0.80, color, w * 0.85, 200, 140)
    elif style == "sync":
        _curved_arrow(p, cx, cy, r * 0.80, color, w * 0.85, 100, 150)
        _curved_arrow(p, cx, cy, r * 0.80, color, w * 0.85, -80, 150)
    elif style == "clock":
        p.drawEllipse(QRectF(cx - r * 0.92, cy - r * 0.92, r * 1.84, r * 1.84))
        p.setPen(_pen(color, w * 0.8))
        p.drawLine(QPointF(cx, cy), QPointF(cx, cy - r * 0.55))
        p.drawLine(QPointF(cx, cy), QPointF(cx + r * 0.44, cy + r * 0.24))

    # -------------------------------------------------------- packages
    elif style in ("box", "box_solid"):
        # an isometric carton: lid rhombus on top, two faces below
        top = QPainterPath()
        top.moveTo(cx, cy - r * 0.92)
        top.lineTo(cx + r * 0.90, cy - r * 0.46)
        top.lineTo(cx, cy)
        top.lineTo(cx - r * 0.90, cy - r * 0.46)
        top.closeSubpath()
        left = QPainterPath()
        left.moveTo(cx - r * 0.90, cy - r * 0.46)
        left.lineTo(cx, cy)
        left.lineTo(cx, cy + r * 0.92)
        left.lineTo(cx - r * 0.90, cy + r * 0.46)
        left.closeSubpath()
        right = QPainterPath()
        right.moveTo(cx + r * 0.90, cy - r * 0.46)
        right.lineTo(cx, cy)
        right.lineTo(cx, cy + r * 0.92)
        right.lineTo(cx + r * 0.90, cy + r * 0.46)
        right.closeSubpath()
        if style == "box_solid":
            p.setPen(Qt.NoPen)
            faded = QColor(color)
            faded.setAlphaF(color.alphaF() * 0.55)
            p.setBrush(color)
            p.drawPath(top)
            p.setBrush(faded)
            p.drawPath(left)
            mid = QColor(color)
            mid.setAlphaF(color.alphaF() * 0.78)
            p.setBrush(mid)
            p.drawPath(right)
        else:
            p.setPen(_pen(color, w * 0.7))
            for path in (top, left, right):
                p.drawPath(path)
    elif style == "box_open":
        # A carton seen from the front with both flaps folded out. Drawn as an
        # outline so it reads as the same family as "box" at 22 px.
        p.setPen(_pen(color, w * 0.7))
        p.drawRect(QRectF(cx - r * 0.62, cy - r * 0.04, r * 1.24, r * 0.94))
        for side in (-1, 1):
            p.drawPath(_flap_path(cx, cy, r, side))
    elif style == "crate":
        box = QRectF(cx - r * 0.82, cy - r * 0.68, r * 1.64, r * 1.36)
        p.setPen(_pen(color, w * 0.7))
        p.drawRect(box)
        p.setPen(_pen(color, w * 0.45))
        p.drawLine(box.topLeft(), box.bottomRight())
        p.drawLine(box.topRight(), box.bottomLeft())
        p.drawLine(QPointF(box.left(), box.center().y()),
                   QPointF(box.right(), box.center().y()))
    elif style == "stack":
        p.setPen(Qt.NoPen)
        for i, dy in enumerate((0.52, 0.06, -0.40)):
            c = QColor(color)
            c.setAlphaF(color.alphaF() * (0.45 + 0.275 * i))
            p.setBrush(c)
            path = QPainterPath()
            path.moveTo(cx, cy + r * (dy - 0.36))
            path.lineTo(cx + r * 0.86, cy + r * dy)
            path.lineTo(cx, cy + r * (dy + 0.36))
            path.lineTo(cx - r * 0.86, cy + r * dy)
            path.closeSubpath()
            p.drawPath(path)
    elif style == "pile":
        p.setPen(_pen(color, w * 0.55))
        side = r * 0.62
        for px, py in ((-0.46, 0.34), (0.46, 0.34), (0.0, -0.42)):
            p.drawRect(QRectF(cx + r * px - side / 2, cy + r * py - side / 2,
                              side, side))
    elif style == "gift":
        # Box, ribbon down the middle, and two loops sitting on the lid. The
        # loops are filled rather than stroked: an outlined loop closes into a
        # dot at 22 px.
        box = QRectF(cx - r * 0.82, cy - r * 0.44, r * 1.64, r * 1.32)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(box, r * 0.10, r * 0.10)
        cut = QColor("#0d1117")
        cut.setAlphaF(0.55 * color.alphaF())
        p.setBrush(cut)
        p.drawRect(QRectF(cx - r * 0.12, box.top(), r * 0.24, box.height()))
        p.drawRect(QRectF(box.left(), cy - r * 0.12, box.width(), r * 0.20))
        p.setBrush(color)
        for side in (-1, 1):
            p.drawEllipse(QPointF(cx + side * r * 0.30, cy - r * 0.68),
                          r * 0.30, r * 0.24)
    elif style == "truck":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(cx - r * 0.92, cy - r * 0.52, r * 1.02, r * 0.98),
                          r * 0.10, r * 0.10)
        cab = QPainterPath()
        cab.moveTo(cx + r * 0.14, cy - r * 0.16)
        cab.lineTo(cx + r * 0.56, cy - r * 0.16)
        cab.lineTo(cx + r * 0.92, cy + r * 0.16)
        cab.lineTo(cx + r * 0.92, cy + r * 0.46)
        cab.lineTo(cx + r * 0.14, cy + r * 0.46)
        cab.closeSubpath()
        p.drawPath(cab)
        wheel = QColor("#000000")
        wheel.setAlphaF(0.55 * color.alphaF())
        for wx in (-0.50, 0.56):
            p.setBrush(color)
            p.drawEllipse(QPointF(cx + r * wx, cy + r * 0.60), r * 0.24, r * 0.24)
            p.setBrush(wheel)
            p.drawEllipse(QPointF(cx + r * wx, cy + r * 0.60), r * 0.10, r * 0.10)
    elif style == "disc":
        p.setPen(_pen(color, w * 0.8))
        p.drawEllipse(QRectF(cx - r * 0.92, cy - r * 0.92, r * 1.84, r * 1.84))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx, cy), r * 0.22, r * 0.22)
        faint = QColor(color)
        faint.setAlphaF(color.alphaF() * 0.35)
        p.setPen(_pen(faint, w * 0.5))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - r * 0.58, cy - r * 0.58, r * 1.16, r * 1.16),
                  40 * 16, 140 * 16)
    elif style == "cloud":
        # The cloud sits high enough that the arrow below it is a shape of its
        # own; overlapped, the two merged into one blob at tray size.
        # Cloud above, arrow below, and the gap between them cleared rather
        # than left to chance: touching, the two filled shapes merged into one
        # blob that read as a table lamp at tray size.
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(_cloud_path(cx, cy - r * 0.50, r * 0.74))
        p.drawPath(_arrow_path(cx, cy + r * 0.52, r * 0.46,
                               shaft=0.30, head=0.66, top=-1.00, bottom=1.00))
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.drawRect(QRectF(cx - r * 1.2, cy - r * 0.16, r * 2.4, r * 0.22))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

    # -------------------------------------------------------- security
    elif style in ("shield", "shield_check", "shield_alert"):
        path = _shield_path(cx, cy, r)
        if style == "shield":
            p.setPen(_pen(color, w * 0.8))
            p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawPath(_arrow_path(cx, cy + r * 0.02, r * 0.42,
                                   shaft=0.42, head=0.95, top=-0.95, bottom=1.05))
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawPath(path)
            glyph = QColor("#0d1117")
            glyph.setAlphaF(color.alphaF())
            if style == "shield_check":
                p.setPen(_pen(glyph, w * 0.9))
                p.setBrush(Qt.NoBrush)
                p.drawPolyline([QPointF(cx - r * 0.34, cy),
                                QPointF(cx - r * 0.08, cy + r * 0.26),
                                QPointF(cx + r * 0.38, cy - r * 0.32)])
            else:
                p.setBrush(glyph)
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(QRectF(cx - r * 0.10, cy - r * 0.44,
                                         r * 0.20, r * 0.58), r * 0.10, r * 0.10)
                p.drawEllipse(QPointF(cx, cy + r * 0.36), r * 0.12, r * 0.12)
    elif style == "warn":
        path = QPainterPath()
        path.moveTo(cx, cy - r * 0.92)
        path.lineTo(cx + r * 0.96, cy + r * 0.76)
        path.lineTo(cx - r * 0.96, cy + r * 0.76)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(path)
        glyph = QColor("#0d1117")
        glyph.setAlphaF(color.alphaF())
        p.setBrush(glyph)
        p.drawRoundedRect(QRectF(cx - r * 0.10, cy - r * 0.30, r * 0.20, r * 0.62),
                          r * 0.09, r * 0.09)
        p.drawEllipse(QPointF(cx, cy + r * 0.52), r * 0.11, r * 0.11)
    elif style == "check":
        p.setPen(_pen(color, w * 1.25))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline([QPointF(cx - r * 0.72, cy + r * 0.04),
                        QPointF(cx - r * 0.22, cy + r * 0.58),
                        QPointF(cx + r * 0.76, cy - r * 0.62)])

    # ---------------------------------------------------------- alerts
    elif style in ("bell", "bell_dot"):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        body = QPainterPath()
        body.moveTo(cx - r * 0.74, cy + r * 0.42)
        body.quadTo(cx - r * 0.46, cy + r * 0.30, cx - r * 0.46, cy - r * 0.10)
        body.quadTo(cx - r * 0.46, cy - r * 0.78, cx, cy - r * 0.86)
        body.quadTo(cx + r * 0.46, cy - r * 0.78, cx + r * 0.46, cy - r * 0.10)
        body.quadTo(cx + r * 0.46, cy + r * 0.30, cx + r * 0.74, cy + r * 0.42)
        body.closeSubpath()
        p.drawPath(body)
        p.drawEllipse(QPointF(cx, cy + r * 0.66), r * 0.20, r * 0.20)
        if style == "bell_dot":
            ring = QColor("#0d1117")
            ring.setAlphaF(0.8 * color.alphaF())
            p.setBrush(ring)
            p.drawEllipse(QPointF(cx + r * 0.52, cy - r * 0.56), r * 0.34, r * 0.34)
            p.setBrush(color)
            p.drawEllipse(QPointF(cx + r * 0.52, cy - r * 0.56), r * 0.24, r * 0.24)

    # ------------------------------------------------------- the machine
    elif style in ("gear", "gear_arrow"):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        teeth = QPainterPath()
        for i in range(8):
            a = math.radians(i * 45.0)
            tooth = QRectF(cx - r * 0.15, cy - r * 0.98, r * 0.30, r * 0.44)
            sub = QPainterPath()
            sub.addRoundedRect(tooth, r * 0.07, r * 0.07)
            transform_pt = QPainterPath()
            transform_pt.addPath(sub)
            p.save()
            p.translate(cx, cy)
            p.rotate(math.degrees(a))
            p.translate(-cx, -cy)
            p.drawPath(sub)
            p.restore()
        _ = teeth
        p.drawEllipse(QPointF(cx, cy), r * 0.68, r * 0.68)
        hole = QColor("#0d1117")
        hole.setAlphaF(color.alphaF())
        p.setBrush(hole)
        if style == "gear":
            p.drawEllipse(QPointF(cx, cy), r * 0.28, r * 0.28)
        else:
            p.drawPath(_arrow_path(cx, cy, r * 0.52, shaft=0.42, head=0.95,
                                   top=-0.95, bottom=0.95))
    elif style == "chip":
        core = QRectF(cx - r * 0.60, cy - r * 0.60, r * 1.20, r * 1.20)
        p.setPen(_pen(color, w * 0.75))
        p.drawRoundedRect(core, r * 0.14, r * 0.14)
        p.setPen(_pen(color, w * 0.5))
        for i in (-1, 0, 1):
            off = r * 0.34 * i
            p.drawLine(QPointF(cx + off, cy - r * 0.94), QPointF(cx + off, cy - r * 0.60))
            p.drawLine(QPointF(cx + off, cy + r * 0.60), QPointF(cx + off, cy + r * 0.94))
            p.drawLine(QPointF(cx - r * 0.94, cy + off), QPointF(cx - r * 0.60, cy + off))
            p.drawLine(QPointF(cx + r * 0.60, cy + off), QPointF(cx + r * 0.94, cy + off))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(cx - r * 0.26, cy - r * 0.26, r * 0.52, r * 0.52),
                          r * 0.08, r * 0.08)
    elif style == "terminal":
        box = QRectF(cx - r * 0.92, cy - r * 0.72, r * 1.84, r * 1.44)
        p.setPen(_pen(color, w * 0.7))
        p.drawRoundedRect(box, r * 0.14, r * 0.14)
        p.setPen(_pen(color, w * 0.62))
        p.drawPolyline([QPointF(cx - r * 0.52, cy - r * 0.28),
                        QPointF(cx - r * 0.16, cy + r * 0.04),
                        QPointF(cx - r * 0.52, cy + r * 0.36)])
        p.drawLine(QPointF(cx + r * 0.04, cy + r * 0.36),
                   QPointF(cx + r * 0.56, cy + r * 0.36))
    elif style == "rocket":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        body = QPainterPath()
        body.moveTo(cx, cy - r * 0.94)
        body.quadTo(cx + r * 0.44, cy - r * 0.30, cx + r * 0.34, cy + r * 0.42)
        body.lineTo(cx - r * 0.34, cy + r * 0.42)
        body.quadTo(cx - r * 0.44, cy - r * 0.30, cx, cy - r * 0.94)
        p.drawPath(body)
        for sign in (-1, 1):
            fin = QPainterPath()
            fin.moveTo(cx + sign * r * 0.32, cy + r * 0.04)
            fin.lineTo(cx + sign * r * 0.86, cy + r * 0.62)
            fin.lineTo(cx + sign * r * 0.32, cy + r * 0.50)
            fin.closeSubpath()
            p.drawPath(fin)
        flame = QColor(color)
        flame.setAlphaF(color.alphaF() * 0.55)
        p.setBrush(flame)
        tail = QPainterPath()
        tail.moveTo(cx - r * 0.20, cy + r * 0.44)
        tail.quadTo(cx, cy + r * 1.02, cx + r * 0.20, cy + r * 0.44)
        p.drawPath(tail)
        hole = QColor("#0d1117")
        hole.setAlphaF(color.alphaF())
        p.setBrush(hole)
        p.drawEllipse(QPointF(cx, cy - r * 0.30), r * 0.17, r * 0.17)
    elif style == "power":
        p.setPen(_pen(color, w))
        p.drawArc(QRectF(cx - r * 0.80, cy - r * 0.72, r * 1.60, r * 1.60),
                  -50 * 16, 280 * 16)
        p.drawLine(QPointF(cx, cy - r * 0.92), QPointF(cx, cy - r * 0.10))

    # -------------------------------------------------------- geometry
    elif style == "hex":
        p.drawPolygon(_poly(cx, cy, r, 6, rot=-90))
    elif style == "hex_arrow":
        p.drawPolygon(_poly(cx, cy, r, 6, rot=-90))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(_arrow_path(cx, cy, r * 0.50, shaft=0.44, head=0.98,
                               top=-0.95, bottom=0.95))
    elif style == "ring":
        frac = ctx.progress if ctx.progress >= 0.0 else \
            (min(1.0, ctx.pending / 12.0) if ctx.pending else 0.0)
        track = QColor(color)
        track.setAlphaF(color.alphaF() * 0.25)
        band = QRectF(cx - r * 0.86, cy - r * 0.86, r * 1.72, r * 1.72)
        p.setPen(_pen(track, w))
        p.drawEllipse(band)
        p.setPen(_pen(color, w))
        p.drawArc(band, 90 * 16, -int(360 * 16 * frac))
    elif style == "bar":
        n = 5
        lit = 0
        if ctx.pending > 0:
            lit = max(1, min(n, int(math.log10(max(1, ctx.pending)) * 2.2) + 1))
        bw = rect.width() / (n * 1.7)
        for i in range(n):
            h = rect.height() * (0.26 + 0.155 * i)
            x = rect.left() + i * bw * 1.7
            y = rect.bottom() - h
            c = QColor(color)
            if i >= lit:
                c.setAlphaF(color.alphaF() * 0.22)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x, y, bw, h), bw * 0.3, bw * 0.3)
    elif style == "dot":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx, cy), r * 0.62, r * 0.62)
    elif style == "dot_ring":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx, cy), r * 0.40, r * 0.40)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(color, w * 0.7))
        p.drawEllipse(QPointF(cx, cy), r * 0.84, r * 0.84)
    elif style == "led":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(rect.adjusted(r * 0.1, r * 0.1, -r * 0.1, -r * 0.1),
                          r * 0.32, r * 0.32)
    elif style == "count":
        text = _fmt_count(ctx.pending)
        f = QFont()
        f.setBold(True)
        f.setPixelSize(max(8, int(rect.height() * (0.92 if len(text) < 2 else 0.70))))
        p.setFont(f)
        p.setPen(color)
        p.drawText(rect, Qt.AlignCenter, text)
    else:
        _draw_mark(p, rect, color, ctx.thickness)


def _flap_path(cx: float, cy: float, r: float, side: int) -> QPainterPath:
    """One lid flap, hinged at a top corner of the body and folded outwards."""
    path = QPainterPath()
    path.moveTo(cx + side * r * 0.62, cy - r * 0.04)
    path.lineTo(cx + side * r * 0.26, cy - r * 0.04)
    path.lineTo(cx + side * r * 0.58, cy - r * 0.72)
    path.lineTo(cx + side * r * 0.94, cy - r * 0.72)
    path.closeSubpath()
    return path


def _cloud_path(cx: float, cy: float, r: float) -> QPainterPath:
    def blob(px, py, pr):
        q = QPainterPath()
        q.addEllipse(QPointF(px, py), pr, pr)
        return q
    path = blob(cx - r * 0.40, cy + r * 0.10, r * 0.40)
    path = path.united(blob(cx + r * 0.38, cy + r * 0.12, r * 0.36))
    path = path.united(blob(cx - r * 0.02, cy - r * 0.20, r * 0.50))
    box = QPainterPath()
    box.addRect(QRectF(cx - r * 0.80, cy + r * 0.06, r * 1.58, r * 0.44))
    return path.united(box)


def _shield_path(cx: float, cy: float, r: float) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(cx, cy - r)
    path.lineTo(cx + r * 0.82, cy - r * 0.55)
    path.lineTo(cx + r * 0.82, cy + r * 0.20)
    path.quadTo(cx + r * 0.72, cy + r * 0.82, cx, cy + r)
    path.quadTo(cx - r * 0.72, cy + r * 0.82, cx - r * 0.82, cy + r * 0.20)
    path.lineTo(cx - r * 0.82, cy - r * 0.55)
    path.closeSubpath()
    return path


# --------------------------------------------------------------------------
# badge and state dot
# --------------------------------------------------------------------------
def _paint_badge(p: QPainter, size: int, ctx: RenderCtx, state_color: QColor) -> None:
    if not ctx.badge or not ctx.badge_text:
        return
    text = ctx.badge_text
    bs = ctx.badge_style
    d = size * (0.46 if bs != "dot" else 0.30)
    wide = bs == "pill" and len(text) > 1
    bw = d * (1.55 if wide else 1.0)

    pos = ctx.badge_position
    x = size - bw if pos in ("br", "tr") else 0.0
    y = size - d if pos in ("br", "bl") else 0.0
    box = QRectF(x, y, bw, d)

    bg = QColor(ctx.badge_color)
    fg = QColor(ctx.badge_text_color)

    if bs == "dot":
        p.setPen(Qt.NoPen)
        p.setBrush(state_color)
        p.drawEllipse(box)
        return

    if bs != "plain":
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(box, d / 2, d / 2)
        ring = QPen(state_color)
        ring.setWidthF(max(1.0, size * 0.035))
        p.setPen(ring)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box, d / 2, d / 2)

    f = QFont()
    f.setBold(True)
    f.setPixelSize(max(7, int(d * (0.68 if len(text) < 3 else 0.52))))
    p.setFont(f)
    p.setPen(fg if bs != "plain" else state_color)
    p.drawText(box, Qt.AlignCenter, text)


def _paint_state_dot(p: QPainter, size: int, color: str) -> None:
    """A corner pip, so a fixed-colour icon still says what the state is."""
    if not color:
        return
    d = size * 0.34
    box = QRectF(size - d, size - d, d, d)
    ring = QColor("#0d1117")
    ring.setAlphaF(0.75)
    p.setPen(Qt.NoPen)
    p.setBrush(ring)
    p.drawEllipse(box)
    p.setBrush(QColor(color))
    p.drawEllipse(box.adjusted(d * 0.17, d * 0.17, -d * 0.17, -d * 0.17))


# --------------------------------------------------------------------------
# public entry points
# --------------------------------------------------------------------------
def render_pixmap(size: int, style: str, color: str | QColor, animation: str,
                  phase: float, ctx: RenderCtx | None = None) -> QPixmap:
    ctx = ctx or RenderCtx()
    st = anim_state(animation, phase, ctx)

    base = QColor(color)
    base = _shift_hue(base, st.hue_shift)
    base.setAlphaF(max(0.0, min(1.0, base.alphaF() * st.alpha)))

    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)

    pad = size * max(0.0, min(0.30, ctx.padding))
    inner = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)
    cx, cy = size / 2.0, size / 2.0

    # glow halo, painted underneath everything
    if st.glow > 0.01:
        halo = QRadialGradient(QPointF(cx, cy), size / 2.0)
        g = QColor(base)
        g.setAlphaF(0.55 * st.glow)
        halo.setColorAt(0.0, g)
        g2 = QColor(base)
        g2.setAlphaF(0.0)
        halo.setColorAt(1.0, g2)
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QRectF(0, 0, size, size))

    # expanding ripple ring
    if st.ripple >= 0.0:
        rc = QColor(base)
        rc.setAlphaF(base.alphaF() * max(0.0, 1.0 - st.ripple))
        pen = QPen(rc)
        pen.setWidthF(max(1.0, size * 0.05))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        rr = (size / 2.0) * (0.35 + 0.65 * st.ripple)
        p.drawEllipse(QPointF(cx, cy), rr, rr)

    p.save()
    p.translate(cx + st.dx * size, cy + st.dy * size)
    if st.rotation:
        p.rotate(st.rotation)
    fill = max(0.3, min(2.0, ctx.scale))
    if style in EDGE_TO_EDGE_STYLES:
        fill = min(fill, 1.0)
    base_scale = st.scale * fill
    p.scale(base_scale, base_scale)
    p.translate(-cx, -cy)
    _paint_style(p, style, inner, base, ctx, st)
    p.restore()

    # sparkle: a few twinkling points around the mark
    if st.sparkle > 0.02:
        sc = QColor(255, 255, 255)
        sc.setAlphaF(0.85 * st.sparkle)
        p.setPen(Qt.NoPen)
        p.setBrush(sc)
        for i in range(3):
            a = math.radians(i * 120.0 - 60.0)
            rr = size * 0.34
            p.drawEllipse(QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)),
                          size * 0.045 * st.sparkle, size * 0.045 * st.sparkle)

    # shimmer: a bright diagonal sweep
    if st.shimmer >= 0.0:
        p.save()
        p.setClipRect(QRectF(0, 0, size, size))
        sc = QColor(255, 255, 255)
        sc.setAlphaF(0.30)
        p.setPen(Qt.NoPen)
        p.setBrush(sc)
        x = -size * 0.4 + st.shimmer * size * 1.8
        p.translate(x, 0)
        p.rotate(20)
        p.drawRect(QRectF(0, -size * 0.3, size * 0.16, size * 1.6))
        p.restore()

    # scan: a horizontal line sweeping top to bottom
    if st.scan >= 0.0:
        sc = QColor(base)
        sc.setAlphaF(0.75)
        pen = QPen(sc)
        pen.setWidthF(max(1.0, size * 0.055))
        p.setPen(pen)
        y = size * st.scan
        p.drawLine(QPointF(0, y), QPointF(size, y))

    # radar: a wedge sweeping round, fading behind itself
    if st.radar >= 0.0:
        p.save()
        sweep = QColor(base)
        sweep.setAlphaF(0.30)
        p.setPen(Qt.NoPen)
        p.setBrush(sweep)
        p.drawPie(QRectF(0, 0, size, size),
                  int(-st.radar * 360 * 16), int(-55 * 16))
        p.restore()

    # marching ants: a dashed ring that rotates
    if st.march >= 0.0:
        pen = QPen(base)
        pen.setWidthF(max(1.0, size * 0.055))
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([2.0, 2.0])
        pen.setDashOffset(st.march * 8.0)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        inset = size * 0.06
        p.drawEllipse(QRectF(inset, inset, size - 2 * inset, size - 2 * inset))

    # progress / countdown: an arc round the outside
    if st.arc >= 0.0:
        track = QColor(base)
        track.setAlphaF(base.alphaF() * 0.22)
        pen = QPen(track)
        pen.setWidthF(max(1.2, size * 0.075))
        pen.setCapStyle(Qt.RoundCap)
        inset = size * 0.07
        band = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(band)
        pen.setColor(base)
        p.setPen(pen)
        p.drawArc(band, 90 * 16, -int(360 * 16 * max(0.0, min(1.0, st.arc))))

    # orbit: dots circling the mark, one per pending package up to eight
    if st.orbit >= 0.0:
        dots = max(1, min(8, ctx.pending or 1))
        p.setPen(Qt.NoPen)
        p.setBrush(base)
        for i in range(dots):
            a = math.radians(st.orbit * 360.0 + i * 360.0 / dots)
            p.drawEllipse(QPointF(cx + size * 0.42 * math.cos(a),
                                  cy + size * 0.42 * math.sin(a)),
                          size * 0.055, size * 0.055)

    if style != "count":
        _paint_badge(p, size, ctx, base)
    if ctx.state_dot and not ctx.badge:
        _paint_state_dot(p, size, ctx.state_dot)
    p.end()
    return pm


# Hand the tray a pixmap at each size it may ask for, so it never has to
# downscale a 64px one into a 22px cell and blur it.
TRAY_SIZES = (22, 24, 32, 48, 64, 128)


def render_icon(style: str, color: str | QColor, animation: str, phase: float,
                ctx: RenderCtx | None = None, sizes=TRAY_SIZES) -> QIcon:
    icon = QIcon()
    for s in sizes:
        icon.addPixmap(render_pixmap(s, style, color, animation, phase, ctx))
    return icon


def app_icon(size: int = 128) -> QIcon:
    """The window/desktop icon: the mark on its tile, still, no badge."""
    return QIcon(render_pixmap(size, "arrow_tile", ACCENT, "none", 0.0,
                               RenderCtx(padding=0.02, scale=1.0)))
