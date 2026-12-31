"""kerf_review.py - ArcRunner Cut Setup review window and QtPlasmaC controller.

Provides:
  - CutSetupDialog: PyQt5 review window matching the ArcRunner theme & mockup
  - KerfController: integrates with QtPlasmaC (auto-open when a LightBurn file is loaded,
    reopen via CUT SETUP button, live kerf/material auto-reload while idle,
    persistent lead preferences, shared state JSON for custom_filter.py).
"""

from __future__ import annotations

import json
import math
import inspect
import os
import time
from typing import Dict, List, Optional, Tuple

from PyQt5.QtCore import Qt, QPointF, QRectF, QTimer, QEvent, QObject
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QApplication,
)

import kerf_core as kc

STATE_DIR = "/tmp/qtplasmac"
STATE_PATH = os.path.join(STATE_DIR, "arcrunner_kerf_state.json")

# ArcRunner / torban.ca palette
C_BG = "#050906"
C_ALT = "#0b140d"
C_CANVAS = "#040805"
C_FG = "#5cff8d"
C_FR = "#2ee06b"
C_DIM = "#3f9a5c"
C_OUT = "#ff8c1a"
C_OUT_DASH = "#ffd29a"
C_IN = "#22d3ee"
C_IN_DASH = "#b5f3fb"
C_NK = "#ff4fd8"
C_AMB = "#ffc23d"
C_RED = "#ff4d4d"
C_METAL = "#1b2b20"
C_DIMPLE = "#f5f5f5"   # dimple (spotting) markers
C_MARK_AIR = "#ffe047"     # MARKAIR layer (yellow-gold, solid)
C_STOCK = "#8A9A90"        # STOCK layer border & void outlines (dim grey)
C_MARK_ARGON = "#a78bfa"   # MARKARGON layer (violet, solid)

_FONTS_LOADED = False

# Right-hand control column grid (CUT SETUP is full screen)
PANEL_W = 500            # column width
PANEL_LABEL_W = 104      # fixed label column (Width / Length / Style / Depth)
PANEL_COL_GAP = 16       # gap between label column and controls column
PANEL_CTRL_W = PANEL_W - PANEL_LABEL_W - PANEL_COL_GAP   # controls column width (380)
PANEL_CTL_GAP = 8        # gap inside - value + and Arc/Line pairs
PANEL_STEP_W = 64        # - and + buttons
PANEL_BTN_H = 44         # touch-friendly control height
PANEL_ROW_GAP = 6
PANEL_SECTION_GAP = 10   # extra space above each section header
PANEL_INFO_PT = 10.5     # one size for all info lines

# CUT SETUP preview zoom / pan
ZOOM_MAX = 40.0            # maximum zoom relative to FIT
ZOOM_STRIP_W = 48          # zoom strip button width
ZOOM_STRIP_H = 42          # zoom strip button height (>= 40x36 touch)
ZOOM_STRIP_GAP = 6
ZOOM_STRIP_RESERVE = ZOOM_STRIP_W + 16   # right-side room kept clear at FIT
LEFT_COL_SPACING = 6     # gap between preview and legend
FOOT_BTN_H = 50          # CANCEL / APPLY height


def ensure_fonts_loaded(extra_dirs: Optional[List[str]] = None) -> None:
    global _FONTS_LOADED
    if _FONTS_LOADED:
        return
    dirs = [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts"),
        os.path.expanduser("~/.local/share/fonts/torban-ca"),
    ]
    if extra_dirs:
        dirs.extend(extra_dirs)
    for d in dirs:
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if fn.lower().endswith((".ttf", ".otf")):
                    QFontDatabase.addApplicationFont(os.path.join(d, fn))
    _FONTS_LOADED = True


def _write_state_atomic(state: dict, path: str = STATE_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
    os.replace(tmp, path)


def _read_state(path: str = STATE_PATH) -> dict:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh) or {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Interactive Part Drawing Canvas
# ---------------------------------------------------------------------------

class CutCanvasWidget(QWidget):
    """Interactive 2D preview of contours, exaggerated torch path, arrows, and leads."""

    def __init__(self, on_flip_callback, parent=None, on_place_callback=None):
        super().__init__(parent)
        self._on_flip = on_flip_callback
        self._on_place = on_place_callback
        self._mode = "place"  # "place" (PLACE LEAD, default) | "flip" (FLIP SHAPE)
        self._result: Optional[kc.FilterResult] = None
        self._hover_id: Optional[int] = None
        self._scale = 1.0
        self._ox = 0.0
        self._oy = 0.0
        self._bx0 = 0.0
        self._by1 = 0.0
        # Zoom / pan view. _view_scale None = FIT (whole job). Otherwise the
        # absolute scale (px per mm) and the world point shown at the view centre.
        self._fit_scale = 1.0
        self._view_scale: Optional[float] = None
        self._view_cx = 0.0
        self._view_cy = 0.0
        self._fit_cx = 0.0
        self._fit_cy = 0.0
        self._mid_drag: Optional[QPointF] = None
        # Press-and-drag pan (one finger or left mouse button), like the MAIN preview.
        # A press that stays within the drag threshold is a tap (PLACE LEAD / FLIP SHAPE)
        # and acts on release; once the threshold is crossed it is a pan and never taps.
        self._press_pos: Optional[QPointF] = None   # where the left press / finger went down
        self._drag_last: Optional[QPointF] = None    # last position while panning
        self._drag_panning = False
        self._drag_from_touch = False
        self._touch_active = False                  # a touch sequence we handle directly
        self._touch_done_at = -1e9                  # time.monotonic() of the last touch end
        self._pinch_active = False
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_AcceptTouchEvents, True)
        self.grabGesture(Qt.PinchGesture)
        self._pinch_last = 1.0
        self.setMinimumSize(640, 520)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_result(self, result: kc.FilterResult) -> None:
        self._result = result
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = "place" if mode == "place" else "flip"
        self.setCursor(Qt.CrossCursor if self._mode == "place" else Qt.ArrowCursor)
        self.update()

    def _place_hit(self, pos: QPointF) -> Optional[Tuple[int, kc.Point]]:
        """PLACE LEAD: closed shape on/near the touch, plus the touched world point."""
        if not self._result or self._scale <= 0:
            return None
        wpt = self._to_world(pos)
        closed = [c for c in self._result.contours if c.is_closed and not kc.is_non_cut(c)]
        # Nearest outline within 14 px wins (works for holes and outer edges alike)
        best = None
        best_d = 14.0 / self._scale
        for c in closed:
            d = kc._point_to_poly_dist(wpt, c.points, closed=True)
            if d < best_d:
                best_d = d
                best = c.id
        if best is None:
            hits = [c for c in closed if kc.point_in_polygon(wpt, c.points)]
            if hits:
                hits.sort(key=lambda c: (-c.depth, abs(kc.signed_area(c.points))))
                best = hits[0].id
        if best is None:
            return None
        return best, wpt

    def _compute_transform(self) -> None:
        if not self._result or not self._result.contours:
            return
        all_pts: List[kc.Point] = []
        for c in self._result.contours:
            all_pts.extend(c.points)
        for p in self._result.plans:
            if p.lead_in:
                all_pts.extend(p.lead_in.preview_pts)
            if p.lead_out:
                all_pts.extend(p.lead_out.preview_pts)
        if not all_pts:
            return
        xs = [p[0] for p in all_pts]
        ys = [p[1] for p in all_pts]
        bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)
        w = max(1e-3, bx1 - bx0)
        h = max(1e-3, by1 - by0)
        pad = 36.0
        top_pad = 44.0 if self._result.warnings else pad
        right_pad = pad + ZOOM_STRIP_RESERVE
        avail_w = max(10.0, self.width() - pad - right_pad)
        avail_h = max(10.0, self.height() - top_pad - pad)
        s = min(avail_w / w, avail_h / h)
        self._fit_scale = s
        self._bx0 = bx0
        self._by1 = by1
        fit_ox = pad + (avail_w - w * s) * 0.5
        fit_oy = top_pad + (avail_h - h * s) * 0.5
        # View centre in screen px (same centre as FIT)
        scx = fit_ox + w * s * 0.5
        scy = fit_oy + h * s * 0.5
        self._view_scx = scx
        self._view_scy = scy
        self._fit_cx = bx0 + (scx - fit_ox) / s
        self._fit_cy = by1 - (scy - fit_oy) / s
        if self._view_scale is None:
            self._scale = s
            self._ox = fit_ox
            self._oy = fit_oy
            self._view_cx = self._fit_cx
            self._view_cy = self._fit_cy
        else:
            # Keep the absolute scale and centre chosen by the user, but never
            # smaller than FIT (e.g. after the window or job bounds change).
            vs = min(max(self._view_scale, s), s * ZOOM_MAX)
            self._view_scale = None if vs <= s * 1.0001 else vs
            self._scale = vs
            self._ox = scx - (self._view_cx - bx0) * vs
            self._oy = scy + (self._view_cy - by1) * vs

    # -- zoom / pan ---------------------------------------------------------
    ZOOM_STEP = 1.5
    PAN_FRACTION = 0.25

    def zoom_factor(self) -> float:
        """Current zoom relative to FIT (1.0 = FIT)."""
        self._compute_transform()
        return self._scale / max(self._fit_scale, 1e-9)

    def reset_view(self) -> None:
        """Back to FIT: whole job visible, no pan."""
        self._view_scale = None
        self.update()

    def _set_view(self, scale: float, cx: float, cy: float) -> None:
        if scale <= self._fit_scale * 1.0001:
            self._view_scale = None
        else:
            self._view_scale = min(scale, self._fit_scale * ZOOM_MAX)
            self._view_cx = cx
            self._view_cy = cy
        self.update()

    def zoom_at(self, factor: float, anchor: Optional[QPointF] = None) -> None:
        """Zoom by factor. The world point under anchor (default: view centre) stays put."""
        if not self._result or not self._result.contours:
            return
        self._compute_transform()
        if anchor is None:
            anchor = QPointF(self._view_scx, self._view_scy)
        new_scale = self._scale * factor
        new_scale = min(max(new_scale, self._fit_scale), self._fit_scale * ZOOM_MAX)
        if new_scale <= self._fit_scale * 1.0001:
            self._view_scale = None
            self.update()
            return
        wx, wy = self._to_world(anchor)
        k = self._scale / new_scale
        # keep (wx, wy) under the anchor: centre = anchor_world + (centre - anchor_world) * k
        cx = wx + (self._view_cx - wx) * k
        cy = wy + (self._view_cy - wy) * k
        # anchor offset from view centre stays fixed on screen
        cx += (self._view_scx - anchor.x()) / new_scale - (self._view_scx - anchor.x()) / self._scale
        cy -= (self._view_scy - anchor.y()) / new_scale - (self._view_scy - anchor.y()) / self._scale
        self._set_view(new_scale, cx, cy)

    def pan_view(self, dx_px: float, dy_px: float) -> None:
        """Move the view by screen pixels (positive dx shows content further right)."""
        if not self._result or not self._result.contours:
            return
        self._compute_transform()
        if self._view_scale is None:
            return  # nothing to pan at FIT
        self._view_cx += dx_px / self._scale
        self._view_cy -= dy_px / self._scale
        self.update()

    def pan_step(self, sx: int, sy: int) -> None:
        """Pan button: about 25% of the visible view. sx/sy in {-1, 0, 1} (sy: +1 = down)."""
        self.pan_view(sx * self.width() * self.PAN_FRACTION, sy * self.height() * self.PAN_FRACTION)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            return
        steps = delta / 120.0
        pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
        self.zoom_at(self.ZOOM_STEP ** steps, QPointF(pos))
        event.accept()

    # -- press / drag / tap ---------------------------------------------------
    def drag_threshold(self) -> float:
        """Movement (px) before a press becomes a pan instead of a tap."""
        return float(max(10, QApplication.startDragDistance()))

    def _drag_begin(self, pos: QPointF, from_touch: bool) -> None:
        self._press_pos = QPointF(pos)
        self._drag_last = QPointF(pos)
        self._drag_panning = False
        self._drag_from_touch = from_touch

    def _drag_move(self, pos: QPointF) -> None:
        if self._press_pos is None:
            return
        pos = QPointF(pos)
        if not self._drag_panning:
            dx = pos.x() - self._press_pos.x()
            dy = pos.y() - self._press_pos.y()
            if math.hypot(dx, dy) < self.drag_threshold():
                return
            self._drag_panning = True
            self._hover_id = None
            # Catch up from the press point so the drawing stays under the finger.
            self._pan_by_drag(pos.x() - self._press_pos.x(), pos.y() - self._press_pos.y())
        else:
            self._pan_by_drag(pos.x() - self._drag_last.x(), pos.y() - self._drag_last.y())
        self._drag_last = pos
        self.setCursor(Qt.ClosedHandCursor)
        self.update()

    def _pan_by_drag(self, dx: float, dy: float) -> None:
        """Move the drawing with the finger/mouse: 1 screen px of drag = 1 px of drawing."""
        if not self._result or not self._result.contours:
            return
        self._compute_transform()
        if self._view_scale is None:
            return  # whole job already visible at FIT: nothing to move
        self._view_cx -= dx / self._scale
        self._view_cy += dy / self._scale

    def _drag_end(self, pos: QPointF) -> None:
        press = self._press_pos
        panned = self._drag_panning
        self._drag_cancel()
        if press is None or panned:
            return
        # Released within the threshold: a tap, at the point where it went down.
        self._tap(press)

    def _drag_cancel(self) -> None:
        self._press_pos = None
        self._drag_last = None
        self._drag_panning = False
        self._drag_from_touch = False
        self.setCursor(Qt.CrossCursor if self._mode == "place" else Qt.ArrowCursor)
        self.update()

    def _tap(self, pos: QPointF) -> None:
        """A tap on the preview: PLACE LEAD or FLIP SHAPE, depending on the mode."""
        if self._on_dimple(pos):
            # Dimple markers are fixed: no flip and no lead placement.
            return
        if self._mode == "place":
            hit = self._place_hit(pos)
            if hit is not None and self._on_place:
                self._on_place(hit[0], hit[1])
            return
        hid = self._hit_test(pos)
        if hid is not None and self._on_flip:
            self._on_flip(hid)

    def _touch_points(self, ev):
        try:
            return list(ev.touchPoints())
        except Exception:
            return []

    def _handle_touch(self, ev) -> bool:
        t = ev.type()
        pts = self._touch_points(ev)
        active = [p for p in pts if p.state() != Qt.TouchPointReleased]
        if t == QEvent.TouchCancel:
            self._touch_active = False
            self._touch_done_at = time.monotonic()
            self._drag_cancel()
            return True
        if self._pinch_active or len(active) >= 2 or len(pts) >= 2:
            # Two or more fingers: pinch zoom (gesture) owns the preview; never tap.
            self._drag_cancel()
            if t == QEvent.TouchEnd or not active:
                self._touch_active = False
                self._touch_done_at = time.monotonic()
            else:
                self._touch_active = True
            return True
        if t == QEvent.TouchBegin:
            if not pts:
                return False
            self._touch_active = True
            if self._press_pos is not None and not self._drag_from_touch:
                # A mouse press made from this same touch arrived first: drop it.
                self._press_pos = None
                self._drag_panning = False
            self._drag_begin(pts[0].pos(), True)
            return True
        if not self._touch_active:
            return False
        if t == QEvent.TouchUpdate:
            if pts and self._press_pos is not None:
                self._drag_move(pts[0].pos())
            return True
        if t == QEvent.TouchEnd:
            self._touch_active = False
            self._touch_done_at = time.monotonic()
            if self._press_pos is not None:
                if pts and not self._drag_panning:
                    self._drag_move(pts[0].pos())
                self._drag_end(pts[0].pos() if pts else self._press_pos)
            return True
        return False

    def _ignore_mouse_from_touch(self, ev) -> bool:
        """True for mouse events Qt made from a touch we already handled ourselves."""
        # Any mouse event while a touch we handle is down, or just after it lifted
        # (covers mouse events Qt or the system makes from that touch).
        return self._touch_active or (time.monotonic() - self._touch_done_at) < 0.25

    def event(self, ev):
        if ev.type() in (QEvent.TouchBegin, QEvent.TouchUpdate, QEvent.TouchEnd, QEvent.TouchCancel):
            if self._handle_touch(ev):
                ev.accept()
                return True
        if ev.type() == QEvent.Gesture:
            g = ev.gesture(Qt.PinchGesture)
            if g is not None:
                if g.state() == Qt.GestureStarted:
                    self._pinch_last = 1.0
                    self._pinch_active = True
                    self._drag_cancel()
                if g.state() in (Qt.GestureFinished, Qt.GestureCanceled):
                    self._pinch_active = False
                total = g.totalScaleFactor()
                if total > 0 and self._pinch_last > 0:
                    c = g.centerPoint()
                    self.zoom_at(total / self._pinch_last, QPointF(self.mapFromGlobal(c.toPoint())))
                self._pinch_last = total
                return True
        return super().event(ev)

    def _to_screen(self, pt: kc.Point) -> QPointF:
        return QPointF(
            self._ox + (pt[0] - self._bx0) * self._scale,
            self._oy + (self._by1 - pt[1]) * self._scale,
        )

    def _to_world(self, pos: QPointF) -> kc.Point:
        return (
            self._bx0 + (pos.x() - self._ox) / self._scale,
            self._by1 - (pos.y() - self._oy) / self._scale,
        )

    def _hit_test(self, pos: QPointF) -> Optional[int]:
        if not self._result or self._scale <= 0:
            return None
        wpt = self._to_world(pos)
        closed = [c for c in self._result.contours if c.is_closed and not kc.is_non_cut(c)]
        # Prefer innermost (highest depth) containing contour, or closest outline within 10 px
        best_edge = None
        best_d = 10.0 / self._scale
        for c in closed:
            d = kc._point_to_poly_dist(wpt, c.points, closed=True)
            if d < best_d:
                best_d = d
                best_edge = c.id
        if best_edge is not None:
            return best_edge
        hits = [c for c in closed if kc.point_in_polygon(wpt, c.points)]
        if hits:
            hits.sort(key=lambda c: (-c.depth, abs(kc.signed_area(c.points))))
            return hits[0].id
        return None

    def mouseMoveEvent(self, event):
        if self._ignore_mouse_from_touch(event):
            return
        if self._press_pos is not None and not self._drag_from_touch and (event.buttons() & Qt.LeftButton):
            self._drag_move(QPointF(event.localPos()))
            return
        if self._mid_drag is not None and (event.buttons() & Qt.MiddleButton):
            pos = QPointF(event.localPos())
            dx = pos.x() - self._mid_drag.x()
            dy = pos.y() - self._mid_drag.y()
            self._mid_drag = pos
            # drag moves the content with the mouse
            if self._view_scale is not None:
                self._compute_transform()
                self._view_cx -= dx / self._scale
                self._view_cy += dy / self._scale
                self.update()
            return
        if self._on_dimple(event.localPos()):
            if self._hover_id is not None:
                self._hover_id = None
                self.update()
            self.setCursor(Qt.CrossCursor if self._mode == "place" else Qt.ArrowCursor)
            return
        if self._mode == "place":
            hit = self._place_hit(event.localPos())
            hid = hit[0] if hit else None
        else:
            hid = self._hit_test(event.localPos())
        if hid != self._hover_id:
            self._hover_id = hid
            if self._mode == "place":
                self.setCursor(Qt.CrossCursor)
            else:
                self.setCursor(Qt.PointingHandCursor if hid is not None else Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._mid_drag = None
        if event.button() == Qt.LeftButton and not self._ignore_mouse_from_touch(event):
            if self._press_pos is not None and not self._drag_from_touch:
                if not self._drag_panning:
                    self._drag_move(QPointF(event.localPos()))
                self._drag_end(QPointF(event.localPos()))
        super().mouseReleaseEvent(event)

    def _on_dimple(self, pos: QPointF) -> bool:
        """True if the touch is on a dimple marker (within 14 px of its centre)."""
        if not self._result or self._scale <= 0:
            return False
        for c in self._result.contours:
            if kc.is_dimple(c):
                q = self._to_screen(kc.dimple_center(c))
                if math.hypot(q.x() - pos.x(), q.y() - pos.y()) <= 14.0:
                    return True
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._mid_drag = QPointF(event.localPos())
            return
        if event.button() != Qt.LeftButton:
            return
        if self._ignore_mouse_from_touch(event):
            return
        # Only remember the press; tap or pan is decided by the movement that follows.
        self._drag_begin(QPointF(event.localPos()), False)

    def _exaggerated_offset(self, pts: List[kc.Point], cut_type: str) -> List[kc.Point]:
        """Compute visually readable dashed torch path (~7 px off the outline)."""
        vis_dist = self._visual_offset_dist()
        d = vis_dist if cut_type == "outside" else -vis_dist
        off = kc.offset_polygon(pts, d)
        if off is None:
            return list(pts)
        return kc.enforce_direction(off, cut_type)

    def _visual_offset_dist(self) -> float:
        """World distance used to draw the dashed torch path (at least ~7 px off the outline)."""
        return max(self._result.kerf_width * 0.5, 7.0 / max(self._scale, 1e-4))

    @staticmethod
    def _nearest_on_outline(pt: kc.Point, poly: List[kc.Point]) -> Tuple[kc.Point, int]:
        """Nearest point on a closed outline, plus the index of the segment it lies on."""
        n = len(poly)
        best_q, best_i, best_d = poly[0], 0, float("inf")
        for i in range(n):
            a = poly[i]
            b = poly[(i + 1) % n]
            dx, dy = b[0] - a[0], b[1] - a[1]
            l2 = dx * dx + dy * dy
            if l2 <= 1e-18:
                continue
            f = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / l2))
            q = (a[0] + f * dx, a[1] + f * dy)
            d = math.hypot(pt[0] - q[0], pt[1] - q[1])
            if d < best_d:
                best_q, best_i, best_d = q, i, d
        return best_q, best_i

    def _scrap_side_normal(self, q: kc.Point, seg_i: int, c: kc.Contour) -> Tuple[float, float]:
        """Unit normal at outline point q pointing to the scrap side (outside for outside cuts, into the hole for inside cuts)."""
        poly = c.points
        a = poly[seg_i]
        b = poly[(seg_i + 1) % len(poly)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L <= 1e-12:
            return 0.0, 0.0
        lx, ly = -dy / L, dx / L
        eps = 1e-3
        left_outside = not kc.point_in_polygon((q[0] + lx * eps, q[1] + ly * eps), poly)
        ox, oy = (lx, ly) if left_outside else (-lx, -ly)
        if c.cut_type == "inside":
            ox, oy = -ox, -oy
        return ox, oy

    def _lead_anchor_on_visual_path(self, anchor: kc.Point, c: kc.Contour,
                                    vis_ring: List[kc.Point]) -> kc.Point:
        """Map a lead's contour-side end (on the true offset path) onto the exaggerated dashed torch path.

        The dashed path is drawn further from the outline than the real kerf offset
        whenever half the kerf is under ~7 px, so a lead drawn at its true end would
        stop on the solid outline. The end is moved out along the same normal, from
        the outline, to the dashed path's distance.
        """
        if not c.points or len(c.points) < 3 or not vis_ring:
            return anchor
        q, seg_i = self._nearest_on_outline(anchor, c.points)
        vx, vy = anchor[0] - q[0], anchor[1] - q[1]
        d = math.hypot(vx, vy)
        if d > 1e-6:
            ux, uy = vx / d, vy / d
        else:
            ux, uy = self._scrap_side_normal(q, seg_i, c)
        vis = self._visual_offset_dist()
        cand = (q[0] + ux * vis, q[1] + uy * vis)
        # Snap onto the dashed ring so corner arcs and pruned offsets still line up.
        _, _, snapped = kc.nearest_point_on_path(vis_ring, cand)
        return snapped

    def _exaggerated_lead(self, lead: kc.LeadMove, at_start: bool, contour: Optional[kc.Contour] = None,
                          vis_ring: Optional[List[kc.Point]] = None, px_len: float = 18.0) -> List[QPointF]:
        """Lead drawn ~18 px long, anchored on the dashed torch path at its entry/exit, keeping its shape and side."""
        pts = [self._to_screen(pt) for pt in lead.preview_pts]
        if len(pts) < 2:
            return []
        anchor = pts[0] if at_start else pts[-1]
        far = pts[-1] if at_start else pts[0]
        chord = math.hypot(far.x() - anchor.x(), far.y() - anchor.y())
        if chord < 1e-6:
            return []
        k = max(1.0, px_len / chord)
        drawn = [
            QPointF(anchor.x() + (q.x() - anchor.x()) * k, anchor.y() + (q.y() - anchor.y()) * k)
            for q in pts
        ]
        if contour is not None and vis_ring:
            end_world = lead.start if at_start else lead.end
            target = self._to_screen(self._lead_anchor_on_visual_path(end_world, contour, vis_ring))
            dx, dy = target.x() - anchor.x(), target.y() - anchor.y()
            drawn = [QPointF(q.x() + dx, q.y() + dy) for q in drawn]
        return drawn

    def _draw_arrow(self, p: QPainter, a: QPointF, b: QPointF, col: QColor, sz: float = 8.0) -> None:
        dx, dy = b.x() - a.x(), b.y() - a.y()
        if math.hypot(dx, dy) < 1e-3:
            return
        ang = math.atan2(dy, dx)
        poly = QPolygonF([
            QPointF(b.x() + sz * math.cos(ang), b.y() + sz * math.sin(ang)),
            QPointF(b.x() + sz * math.cos(ang + 2.5), b.y() + sz * math.sin(ang + 2.5)),
            QPointF(b.x() + sz * math.cos(ang - 2.5), b.y() + sz * math.sin(ang - 2.5)),
        ])
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(col))
        p.drawPolygon(poly)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # Frame
        p.fillRect(self.rect(), QColor(C_CANVAS))
        p.setPen(QPen(QColor(C_FR), 2))
        p.drawRect(self.rect().adjusted(1, 1, -1, -1))

        if not self._result or not self._result.contours:
            p.setPen(QColor(C_DIM))
            p.drawText(self.rect(), Qt.AlignCenter, "No geometry found")
            return

        self._compute_transform()

        # 0. Draw LightBurn STOCK layer (display-only: borders = grey outline,
        #    used/void shapes = subtle dark fill + 45-deg hatch + grey outline).
        #    Never selectable, flippable, or counted as cuts.
        stocks = [c for c in self._result.contours if kc.is_stock(c)]
        if stocks:
            stock_borders = [c for c in stocks if not kc.is_stock_void(c)]
            stock_voids = [c for c in stocks if kc.is_stock_void(c)]
            for c in stock_borders:
                if len(c.points) < 2:
                    continue
                spts = [self._to_screen(pt) for pt in c.points]
                if c.is_closed:
                    spts.append(spts[0])
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(C_STOCK), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPolyline(QPolygonF(spts))
            for c in stock_voids:
                if len(c.points) < 3:
                    continue
                poly = QPolygonF([self._to_screen(pt) for pt in c.points])
                # Subtle dark fill + diagonal hatch so voids clearly read as "no material"
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(QColor(138, 154, 144, 24)))
                p.drawPolygon(poly)
                hatch_brush = QBrush(QColor(138, 154, 144, 95), Qt.BDiagPattern)
                p.setBrush(hatch_brush)
                p.drawPolygon(poly)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(C_STOCK), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPolygon(poly)

        # 1. Shade kept metal (sorted by nesting depth)
        closed = [c for c in self._result.contours if c.is_closed and not kc.is_non_cut(c)]
        for c in sorted(closed, key=lambda x: x.depth):
            fill_col = QColor(C_METAL) if c.cut_type == "outside" else QColor(C_CANVAS)
            poly = QPolygonF([self._to_screen(pt) for pt in c.points])
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(fill_col))
            p.drawPolygon(poly)

        # 2. Draw contours, exaggerated dashed torch path, arrows, leads, and badges
        badge_font = QFont("IBM Plex Mono", 10, QFont.Medium)
        shape_nums = kc.shape_numbers(self._result.contours)
        for plan in self._result.plans:
            c = plan.contour
            if c.cut_type == "outside":
                col = QColor(C_OUT)
                dash_col = QColor(C_OUT_DASH)
            elif c.cut_type == "inside":
                col = QColor(C_IN)
                dash_col = QColor(C_IN_DASH)
            else:
                col = QColor(C_NK)
                dash_col = QColor(C_NK)

            if c.has_overlap or c.too_small:
                col = QColor(C_AMB)

            spts = [self._to_screen(pt) for pt in c.points]
            if c.is_closed and spts:
                spts.append(spts[0])

            # Dashed torch path as drawn (exaggerated), used to anchor the leads on it
            vis_ring: List[kc.Point] = []
            if c.is_closed and not c.too_small and plan.torch_path:
                vis_ring = self._exaggerated_offset(c.points, c.cut_type)

            # Hover glow
            if c.id == self._hover_id and c.is_closed:
                p.setPen(QPen(QColor("#ffffff"), 6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(Qt.NoBrush)
                p.drawPolyline(QPolygonF(spts))

            # Part outline
            p.setPen(QPen(col, 3.0 if c.is_closed else 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF(spts))

            if c.is_closed:
                closed_num = shape_nums.get(c.id, 0)
                # Exaggerated dashed torch path + direction arrows
                if not c.too_small and plan.torch_path:
                    vpts = [self._to_screen(pt) for pt in vis_ring]
                    if vpts:
                        vpts.append(vpts[0])
                        pen = QPen(dash_col, 1.5, Qt.DashLine)
                        pen.setDashPattern([6, 4])
                        p.setPen(pen)
                        p.drawPolyline(QPolygonF(vpts))

                        # Draw 2-5 evenly spaced arrows along vpts
                        per = sum(
                            math.hypot(vpts[k + 1].x() - vpts[k].x(), vpts[k + 1].y() - vpts[k].y())
                            for k in range(len(vpts) - 1)
                        )
                        n_arr = max(2, min(5, int(per / 150)))
                        if per > 20:
                            step = per / n_arr
                            target = step * 0.5
                            acc = 0.0
                            for k in range(len(vpts) - 1):
                                seg_l = math.hypot(vpts[k + 1].x() - vpts[k].x(), vpts[k + 1].y() - vpts[k].y())
                                while target <= acc + seg_l and seg_l > 1e-3:
                                    f = (target - acc) / seg_l
                                    mid = QPointF(
                                        vpts[k].x() + (vpts[k + 1].x() - vpts[k].x()) * f,
                                        vpts[k].y() + (vpts[k + 1].y() - vpts[k].y()) * f,
                                    )
                                    self._draw_arrow(p, vpts[k], mid, dash_col, sz=7.5)
                                    target += step
                                acc += seg_l

                # Lead-in (white) + Pierce dot (red), drawn exaggerated for visibility
                if plan.lead_in and plan.lead_in.kind != "none":
                    lpts = self._exaggerated_lead(plan.lead_in, at_start=False, contour=c, vis_ring=vis_ring)
                    if lpts:
                        p.setPen(QPen(QColor("#ffffff"), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                        p.setBrush(Qt.NoBrush)
                        p.drawPolyline(QPolygonF(lpts))
                        pr = lpts[0]
                        p.setPen(Qt.NoPen)
                        p.setBrush(QBrush(QColor(C_RED)))
                        p.drawEllipse(pr, 4.0, 4.0)

                # Lead-out (green) if enabled
                if plan.lead_out and plan.lead_out.kind != "none":
                    lpts = self._exaggerated_lead(plan.lead_out, at_start=True, contour=c, vis_ring=vis_ring)
                    if lpts:
                        p.setPen(QPen(QColor(C_FG), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                        p.setBrush(Qt.NoBrush)
                        p.drawPolyline(QPolygonF(lpts))

                # Numbered circle badge
                xs = [q.x() for q in spts[:-1]]
                ys = [q.y() for q in spts[:-1]]
                cx = (min(xs) + max(xs)) * 0.5
                cy = (min(ys) + max(ys)) * 0.5
                # If another closed shape sits at (cx, cy), shift badge toward bottom edge
                if any(
                    oc.id != c.id and c.id in oc.enclosing_ids
                    for oc in closed
                ):
                    cy = max(ys) - 18.0
                p.setPen(QPen(col, 2.0))
                p.setBrush(QBrush(QColor(C_BG)))
                p.drawEllipse(QPointF(cx, cy), 11.0, 11.0)
                p.setFont(badge_font)
                p.setPen(col)
                p.drawText(QRectF(cx - 12, cy - 12, 24, 24), Qt.AlignCenter, str(closed_num))

        # 2b. Dimple markers (DIMPLE layer): crosshair + ring at the spot centre.
        # These are not clickable and cannot be flipped.
        dimples = [c for c in self._result.contours if kc.is_dimple(c)]
        if dimples:
            dcol = QColor(C_DIMPLE)
            for c in dimples:
                q = self._to_screen(kc.dimple_center(c))
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(dcol, 2.0))
                p.drawEllipse(q, 7.0, 7.0)
                p.setPen(QPen(dcol, 1.5))
                p.drawLine(QPointF(q.x() - 12, q.y()), QPointF(q.x() - 3, q.y()))
                p.drawLine(QPointF(q.x() + 3, q.y()), QPointF(q.x() + 12, q.y()))
                p.drawLine(QPointF(q.x(), q.y() - 12), QPointF(q.x(), q.y() - 3))
                p.drawLine(QPointF(q.x(), q.y() + 3), QPointF(q.x(), q.y() + 12))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(dcol))
                p.drawEllipse(q, 2.0, 2.0)

        # 2c. Marking paths (MARKAIR & MARKARGON): exact drawn path, solid line, distinct color.
        # Not clickable, not flippable, no leads.
        marks = [c for c in self._result.contours if kc.is_mark(c)]
        if marks:
            for c in marks:
                if len(c.points) < 2:
                    continue
                if c.role == "mark_argon":
                    pen = QPen(QColor(C_MARK_ARGON), 2.4, Qt.SolidLine)
                    pen.setCapStyle(Qt.RoundCap)
                else:
                    pen = QPen(QColor(C_MARK_AIR), 2.4, Qt.SolidLine)
                    pen.setCapStyle(Qt.RoundCap)
                p.setBrush(Qt.NoBrush)
                p.setPen(pen)
                path_q = QPainterPath()
                path_q.moveTo(self._to_screen(c.points[0]))
                for pt in c.points[1:]:
                    path_q.lineTo(self._to_screen(pt))
                if c.is_closed:
                    path_q.closeSubpath()
                p.drawPath(path_q)

                # 3. Warning banner if overlaps or tiny holes exist
        if self._result.warnings:
            banner = QRectF(10, 10, self.width() - 20, 28)
            p.setPen(QPen(QColor(C_AMB), 1.5))
            p.setBrush(QBrush(QColor("#1c1608")))
            p.drawRoundedRect(banner, 4, 4)
            p.setFont(QFont("IBM Plex Sans", 10, QFont.DemiBold))
            p.setPen(QColor(C_AMB))
            msg = self._result.warnings[0]
            if len(self._result.warnings) > 1:
                msg += f"  (+{len(self._result.warnings) - 1} more)"
            p.drawText(banner.adjusted(10, 0, -10, 0), Qt.AlignVCenter | Qt.AlignLeft, "WARNING: " + msg)


# ---------------------------------------------------------------------------
# Legend bar below the canvas
# ---------------------------------------------------------------------------

class LegendWidget(QWidget):
    """Colour legend under the preview.

    1.5x the original 9 pt / 26 px bar, always drawn on one row.
    CUT SETUP is designed for the 1920x1080 touchscreen only.
    """

    BASE_PT = 9.0
    SCALE = 1.5
    ITEMS = [
        ("line", C_OUT, "Outside", None),
        ("line", C_IN, "Inside", None),
        ("line", C_NK, "No kerf", None),
        ("line", C_OUT_DASH, "Torch path", [5, 3]),
        ("line", "#ffffff", "Lead-in", None),
        ("pierce", "#ff8080", "Pierce", None),
        ("dimple", C_DIMPLE, "Dimple", None),
        ("line", C_MARK_AIR, "Mark Air", None),
        ("line", C_MARK_ARGON, "Mark Argon", None),
        ("line", C_STOCK, "Stock", None),
        ("used", C_STOCK, "Used", None),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._measure()

    def _font(self) -> QFont:
        f = QFont("IBM Plex Sans")
        f.setPointSizeF(self.BASE_PT * self.SCALE)
        return f

    def _item_w(self, fm, item, s: float) -> float:
        kind, _col, label, _dash = item
        sym = {"line": 22 * s + 5 * s, "pierce": 13 * s, "dimple": 17 * s, "used": 18 * s}[kind]
        return sym + fm.horizontalAdvance(label)

    def content_right(self) -> float:
        """Right edge (px) of the legend row."""
        from PyQt5.QtGui import QFontMetricsF
        s = self.SCALE
        fm = QFontMetricsF(self._font())
        return 6 * s + sum(self._item_w(fm, it, s) for it in self.ITEMS) + 13 * s * (len(self.ITEMS) - 1) + 4

    def _measure(self) -> None:
        from PyQt5.QtGui import QFontMetricsF
        fm = QFontMetricsF(self._font())
        self._row_h = max(26 * self.SCALE, fm.height() + 8 * self.SCALE)
        self.setFixedHeight(int(round(self._row_h + 4)))

    def paintEvent(self, event):
        s = self.SCALE
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setFont(self._font())
        fm = p.fontMetrics()
        gap = 13 * s
        line_w = 22 * s
        for row in (self.ITEMS,):
            y = 2 + self._row_h / 2.0
            base = y + (fm.ascent() - fm.descent()) / 2.0
            for_x = 6 * s
            x = for_x
            for kind, col, label, dash in row:
                if kind == "line":
                    if dash:
                        pen = QPen(QColor(col), 2.2 * s, Qt.CustomDashLine)
                        pen.setDashPattern(dash)
                    else:
                        pen = QPen(QColor(col), (2.4 if col == C_MARK_ARGON else 2.2) * s, Qt.SolidLine)
                    pen.setCapStyle(Qt.RoundCap)
                    p.setPen(pen)
                    p.drawLine(QPointF(x, y), QPointF(x + line_w, y))
                    p.setPen(QColor(col))
                    p.drawText(QPointF(x + line_w + 5 * s, base), label)
                    x += line_w + 5 * s + fm.horizontalAdvance(label) + gap
                elif kind == "used":
                    rect = QRectF(x, y - 5.5 * s, 12 * s, 11 * s)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QBrush(QColor(138, 154, 144, 28)))
                    p.drawRect(rect)
                    p.setBrush(QBrush(QColor(138, 154, 144, 115), Qt.BDiagPattern))
                    p.drawRect(rect)
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(col), 1.4 * s))
                    p.drawRect(rect)
                    p.setPen(QColor(col))
                    p.drawText(QPointF(x + 17 * s, base), label)
                    x += 18 * s + fm.horizontalAdvance(label) + gap
                elif kind == "pierce":
                    p.setPen(Qt.NoPen)
                    p.setBrush(QBrush(QColor(C_RED)))
                    p.drawEllipse(QPointF(x + 4 * s, y), 4.0 * s, 4.0 * s)
                    p.setPen(QColor("#ff8080"))
                    p.drawText(QPointF(x + 13 * s, base), label)
                    x += 13 * s + fm.horizontalAdvance(label) + gap
                else:
                    dcol = QColor(C_DIMPLE)
                    cx = x + 6 * s
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(dcol, 1.6 * s))
                    p.drawEllipse(QPointF(cx, y), 4.0 * s, 4.0 * s)
                    p.drawLine(QPointF(cx - 7 * s, y), QPointF(cx + 7 * s, y))
                    p.drawLine(QPointF(cx, y - 7 * s), QPointF(cx, y + 7 * s))
                    p.setPen(dcol)
                    p.drawText(QPointF(x + 17 * s, base), label)
                    x += 17 * s + fm.horizontalAdvance(label) + gap
        p.end()


# ---------------------------------------------------------------------------
# Cut Setup Review Dialog
# ---------------------------------------------------------------------------

class _ButtonSizeFilter(QObject):
    """Keeps CUT SETUP button sizes when a single button is re-polished.

    A click that changes a button's checked state or its "active" property
    makes Qt re-apply the application stylesheet to that button only, which
    resets its min/max size to the app's 80 px dialog-button width. The
    restore runs after the event has been handled (deferred to the next
    event-loop pass), so the stylesheet cannot override it again.
    """

    _WATCH = frozenset((
        QEvent.StyleChange, QEvent.Polish, QEvent.PolishRequest,
        QEvent.DynamicPropertyChange, QEvent.Resize, QEvent.FontChange,
        QEvent.PaletteChange, QEvent.EnabledChange, QEvent.Show,
        QEvent.LayoutRequest,
    ))

    def __init__(self, dlg):
        super().__init__(dlg)
        self._dlg = dlg

    def eventFilter(self, obj, event):
        if event.type() in self._WATCH:
            try:
                self._dlg._schedule_button_size_restore()
            except RuntimeError:
                pass
        return False


class CutSetupDialog(QDialog):
    """ArcRunner CUT SETUP modal dialog matching d_with_text.png."""

    def __init__(
        self,
        filename: str,
        raw_gcode: str,
        materials: List[Tuple[int, str, float, float]],  # (num, name, kerf, speed)
        current_mat_num: int,
        kerf_width: float,
        lead_in_len: Optional[float] = None,
        lead_in_style: str = "arc",
        lead_out_len: float = 0.0,
        lead_out_style: str = "line",
        overrides: Optional[Dict[int, str]] = None,
        parent=None,
        lead_in_manual: bool = False,
        placements: Optional[Dict[int, kc.Point]] = None,
        marking_style: str = "light",
        kerf_override: Optional[float] = None,
    ):
        super().__init__(parent)
        ensure_fonts_loaded()
        # Object name lets the dialog stylesheet out-specify the QtPlasmaC app
        # stylesheet (e.g. "QDialog QPushButton { margin: 4 }"), which otherwise
        # leaks into this dialog when it opens inside QtPlasmaC.
        self.setObjectName("CutSetupDialog")
        self.setWindowTitle("ArcRunner — Cut Setup")
        self.setModal(True)
        self.setWindowModality(Qt.ApplicationModal)
        # Full screen on the screen QtPlasmaC is on (1920x1080 touchscreen),
        # frameless, and kept above the QtPlasmaC window. Modal, so QtPlasmaC
        # cannot be operated until CANCEL or APPLY closes it.
        self.setWindowFlags(
            (self.windowFlags() | Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
            & ~Qt.WindowContextHelpButtonHint
        )
        self.resize(1180, 780)

        self._filename = filename
        self._raw_gcode = raw_gcode
        self._materials = materials or [(0, "Default Material", kerf_width, 0.0)]
        self._selected_mat_num = current_mat_num
        self._material_kerf = float(kerf_width)
        self._kerf_override_on = kerf_override is not None
        self._kerf_override = (
            max(0.0, min(kc.KERF_OVERRIDE_MAX, round(float(kerf_override) / kc.KERF_OVERRIDE_STEP) * kc.KERF_OVERRIDE_STEP))
            if kerf_override is not None else float(kerf_width)
        )
        self._kerf_width = self._kerf_override if self._kerf_override_on else self._material_kerf
        self._inch_file = kc.gcode_units_inch(raw_gcode) if hasattr(kc, "gcode_units_inch") else False
        self._lead_in_manual = bool(lead_in_manual) and lead_in_len is not None
        self._lead_in_len = float(lead_in_len) if lead_in_len is not None else 5.0
        self._lead_in_style = lead_in_style.lower()
        self._lead_out_len = float(lead_out_len)
        self._lead_out_style = lead_out_style.lower()
        self._overrides: Dict[int, str] = dict(overrides or {})
        self._placements: Dict[int, kc.Point] = {
            int(k): (float(v[0]), float(v[1])) for k, v in (placements or {}).items()
        }
        self._marking_style = "heavy" if str(marking_style or "light").strip().lower() == "heavy" else "light"
        self._mode = "place"  # PLACE LEAD is the default mode
        self._result: Optional[kc.FilterResult] = None

        self._apply_style()
        self._build_ui()
        # Remember the sizes the layout asked for. QtPlasmaC's application
        # stylesheet sets "QDialog QPushButton { width: 80px; height: 30px }",
        # and a widget stylesheet cannot override those width/height values, so
        # they are re-applied whenever the style is (re)applied.
        self._fixed_btns = [
            (b, b.minimumSize(), b.maximumSize()) for b in self.findChildren(QPushButton)
        ]
        self._restoring_sizes = False
        self._size_restore_pending = False
        # Clicking a toggle re-polishes that one button (the "active" property
        # is set and style().unpolish/polish is called), and QtPlasmaC's app
        # stylesheet then puts "QDialog QPushButton { width: 80px }" back on it.
        # The dialog itself gets no event for that, so watch every button.
        self._btn_size_filter = _ButtonSizeFilter(self)
        for b, _mn, _mx in self._fixed_btns:
            b.installEventFilter(self._btn_size_filter)
        # Lead-in default: greater of 5 mm and the selected material's thickness,
        # unless this file already has a manually adjusted lead-in.
        if self._lead_in_manual:
            self._lead_in_len = float(lead_in_len)
        else:
            self._lead_in_len = self._default_lead_in()
        self.li_val_lbl.setText(f"{self._lead_in_len:.1f} mm")
        self._recompute()

    def _apply_style(self) -> None:
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {C_BG};
                border: 2px solid {C_FR};
                color: {C_FG};
                font-family: "IBM Plex Sans";
            }}
            QLabel#HeaderTitle {{
                font-family: "Oxanium";
                font-size: 20pt;
                font-weight: 700;
                color: {C_FG};
            }}
            QLabel#HeaderFile {{
                font-family: "IBM Plex Mono";
                font-size: 10pt;
                color: {C_DIM};
            }}
            QLabel#SectionTitle {{
                font-family: "Oxanium";
                font-size: 12pt;
                font-weight: 600;
                color: {C_FG};
            }}
            QLabel#SectionTitleMagenta {{
                font-family: "Oxanium";
                font-size: 12pt;
                font-weight: 600;
                color: {C_NK};
            }}
            QLabel#SectionTitleMark {{
                font-family: "Oxanium";
                font-size: 12pt;
                font-weight: 600;
                color: {C_MARK_AIR};
            }}
            QLabel#DimText {{
                font-family: "IBM Plex Sans";
                font-size: 10pt;
                color: {C_DIM};
            }}
            QLabel#MonoInfo {{
                font-family: "IBM Plex Mono";
                font-size: 11pt;
                color: {C_FG};
            }}
            QLabel#SpinValue {{
                background-color: {C_BG};
                border: 2px solid {C_FR};
                border-radius: 4px;
                font-family: "IBM Plex Mono";
                font-size: 11pt;
                font-weight: 500;
                color: {C_FG};
                padding: 4px 8px;
            }}
            QComboBox {{
                background-color: {C_ALT};
                border: 2px solid {C_FR};
                border-radius: 4px;
                color: {C_FG};
                padding: 6px 10px;
                font-size: 11pt;
            }}
            QComboBox QAbstractItemView {{
                background-color: {C_ALT};
                color: {C_FG};
                selection-background-color: {C_FR};
                selection-color: {C_BG};
            }}
            QPushButton {{
                background-color: {C_ALT};
                border: 2px solid {C_FG};
                border-radius: 5px;
                color: {C_FG};
                font-family: "IBM Plex Sans";
                font-size: 11pt;
                font-weight: 600;
                padding: 5px 10px;
            }}
            QPushButton:hover {{
                background-color: #132618;
            }}
            QPushButton:disabled {{
                border: 2px solid #2d5a3c;
                color: #2d5a3c;
            }}
            QPushButton[active="true"] {{
                background-color: {C_FG};
                color: {C_BG};
            }}
            QPushButton#ApplyBtn {{
                background-color: {C_FG};
                border: 2px solid {C_FG};
                color: {C_BG};
                font-size: 12pt;
                font-weight: 700;
                min-width: 190px;
                min-height: 40px;
            }}
            QPushButton#CancelBtn {{
                background-color: {C_ALT};
                border: 2px solid {C_FG};
                color: {C_FG};
                font-size: 12pt;
                font-weight: 700;
                min-width: 150px;
                min-height: 40px;
            }}
            /* ---- Immunity to the QtPlasmaC application stylesheet ----
               QtPlasmaC's qtplasmac.qss styles every QDialog child, e.g.
               "QDialog QPushButton {{ height: 30px; width: 80px; margin: 4 }}"
               and "QDialog {{ margin: 4px }}". ID selectors beat those type
               selectors, so pin every box-model value the dialog relies on. */
            QDialog#CutSetupDialog {{
                margin: 0px;
                padding: 0px;
            }}
            QDialog#CutSetupDialog QLabel {{
                margin: 0px;
                padding: 0px;
                border: none;
            }}
            QDialog#CutSetupDialog QPushButton {{
                margin: 0px;
                min-width: 0px;
                max-width: 16777215px;
                min-height: 0px;
                max-height: 16777215px;
            }}
            QDialog#CutSetupDialog QComboBox {{
                margin: 0px;
            }}
            QDialog#CutSetupDialog QFrame {{
                margin: 0px;
            }}
            QDialog#CutSetupDialog QPushButton#ApplyBtn {{
                min-height: 50px;
            }}
            QDialog#CutSetupDialog QPushButton#CancelBtn {{
                min-height: 50px;
            }}
            QDialog#CutSetupDialog QPushButton[zoomBtn="true"] {{
                background-color: {C_ALT};
                border: 2px solid {C_FR};
                border-radius: 5px;
                color: {C_FG};
                font-family: "IBM Plex Sans";
                font-size: 13pt;
                font-weight: 700;
                padding: 0px;
            }}
            QDialog#CutSetupDialog QPushButton#ZoomFit {{
                font-size: 10pt;
            }}
            QDialog#CutSetupDialog QPushButton[zoomBtn="true"]:pressed {{
                background-color: {C_FG};
                color: {C_BG};
            }}
        """)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 14)
        root.setSpacing(10)

        # Header bar
        hdr = QFrame()
        hdr.setStyleSheet(f"background-color: {C_ALT}; border-bottom: 1px solid #163621;")
        hdr_l = QHBoxLayout(hdr)
        hdr_l.setContentsMargins(20, 10, 20, 10)
        t_lbl = QLabel("CUT SETUP")
        t_lbl.setObjectName("HeaderTitle")
        f_lbl = QLabel(os.path.basename(self._filename))
        f_lbl.setObjectName("HeaderFile")
        hdr_l.addWidget(t_lbl)
        hdr_l.addStretch(1)
        hdr_l.addWidget(f_lbl)
        root.addWidget(hdr)

        # Body: left canvas + legend, right side panel
        body = QHBoxLayout()
        body.setContentsMargins(18, 4, 18, 4)
        body.setSpacing(20)

        left = QVBoxLayout()
        left.setSpacing(LEFT_COL_SPACING)
        self.canvas = CutCanvasWidget(self._flip_shape, on_place_callback=self._place_lead)
        self.legend = LegendWidget()
        self._build_zoom_strip()
        left.addWidget(self.canvas, 1)
        left.addWidget(self.legend, 0)

        body.addLayout(left, 1)

        # Right panel: one grid for the whole column.
        #   column 0 = fixed-width label column, column 1 = controls column.
        #   Headers, info lines, the material combo and the SHAPES buttons span both.
        panel = QGridLayout()
        panel.setContentsMargins(0, 0, 0, 0)
        panel.setHorizontalSpacing(PANEL_COL_GAP)
        panel.setVerticalSpacing(PANEL_ROW_GAP)
        panel.setColumnMinimumWidth(0, PANEL_LABEL_W)
        panel.setColumnStretch(0, 0)
        panel.setColumnStretch(1, 1)
        panel_w = QWidget()
        panel_w.setObjectName("ControlPanel")
        panel_w.setFixedWidth(PANEL_W)
        panel_w.setLayout(panel)
        self.control_panel = panel_w
        self._panel_row = 0
        self._row_labels: List[QLabel] = []
        self._step_btns: List[QPushButton] = []
        self._val_lbls: List[QLabel] = []
        self._pair_btns: List[QPushButton] = []
        self._panel_btns: List[QPushButton] = []
        self._headers: List[QLabel] = []
        self._ctl_boxes: List[QWidget] = []
        self._panel_grid = panel

        def add_full(w):
            panel.addWidget(w, self._panel_row, 0, 1, 2)
            self._panel_row += 1

        def add_header(text, obj="SectionTitle"):
            t = QLabel(text)
            t.setObjectName(obj)
            t.setContentsMargins(0, PANEL_SECTION_GAP, 0, 0)
            t.setIndent(0)
            t.setMargin(0)
            self._headers.append(t)
            add_full(t)
            return t

        def row_label(text):
            lbl = QLabel(text)
            lbl.setFixedWidth(PANEL_LABEL_W)
            lbl.setStyleSheet(f"color: {C_FG}; font-family: 'IBM Plex Sans'; font-size: 11pt;")
            lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            lbl.setIndent(0)
            lbl.setMargin(0)
            self._row_labels.append(lbl)
            return lbl

        def stepper(minus, val, plus):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(PANEL_CTL_GAP)
            for b in (minus, plus):
                b.setFixedSize(PANEL_STEP_W, PANEL_BTN_H)
                self._step_btns.append(b)
                self._panel_btns.append(b)
            val.setFixedSize(PANEL_CTRL_W - 2 * PANEL_STEP_W - 2 * PANEL_CTL_GAP, PANEL_BTN_H)
            self._val_lbls.append(val)
            h.addWidget(minus)
            h.addWidget(val)
            h.addWidget(plus)
            box.setFixedWidth(PANEL_CTRL_W)
            box.setFixedHeight(PANEL_BTN_H)
            self._ctl_boxes.append(box)
            return box

        def pair(a, b):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(PANEL_CTL_GAP)
            pw = (PANEL_CTRL_W - PANEL_CTL_GAP) // 2
            for btn in (a, b):
                btn.setFixedSize(pw, PANEL_BTN_H)
                self._pair_btns.append(btn)
                self._panel_btns.append(btn)
            h.addWidget(a)
            h.addWidget(b)
            h.addStretch(1)
            box.setFixedWidth(PANEL_CTRL_W)
            box.setFixedHeight(PANEL_BTN_H)
            self._ctl_boxes.append(box)
            return box

        def add_row(label_text, ctl):
            r = self._panel_row
            if label_text is not None:
                panel.addWidget(row_label(label_text), r, 0, Qt.AlignLeft | Qt.AlignVCenter)
            panel.addWidget(ctl, r, 1, Qt.AlignLeft | Qt.AlignVCenter)
            self._panel_row += 1

        info_css = f"color: {C_DIM}; font-family: 'IBM Plex Sans'; font-size: {PANEL_INFO_PT}pt;"

        # MATERIAL
        add_header("MATERIAL")
        self.mat_combo = QComboBox()
        sel_idx = 0
        for idx, (mnum, mname, mkerf, mspd) in enumerate(self._materials):
            self.mat_combo.addItem(mname, (mnum, mkerf, mspd))
            if mnum == self._selected_mat_num:
                sel_idx = idx
        self.mat_combo.setCurrentIndex(sel_idx)
        self.mat_combo.currentIndexChanged.connect(self._on_material_changed)
        self.mat_combo.setMinimumHeight(PANEL_BTN_H)
        add_full(self.mat_combo)

        self.mat_meta = QLabel("")
        self.mat_meta.setObjectName("DimText")
        self.mat_meta.setStyleSheet(info_css)
        add_full(self.mat_meta)
        self._refresh_mat_meta()

        # KERF (material value by default; OVERRIDE unlocks - / value / +)
        add_header("KERF")
        self.kf_minus_btn = QPushButton("−")
        self.kf_minus_btn.clicked.connect(lambda: self._step_kerf(-kc.KERF_OVERRIDE_STEP))
        self.kf_val_lbl = QLabel("")
        self.kf_val_lbl.setObjectName("SpinValue")
        self.kf_val_lbl.setAlignment(Qt.AlignCenter)
        self.kf_plus_btn = QPushButton("+")
        self.kf_plus_btn.clicked.connect(lambda: self._step_kerf(+kc.KERF_OVERRIDE_STEP))
        add_row("Width", stepper(self.kf_minus_btn, self.kf_val_lbl, self.kf_plus_btn))
        self.kf_override_btn = QPushButton("OVERRIDE")
        self.kf_override_btn.setCheckable(True)
        self.kf_override_btn.clicked.connect(self._toggle_kerf_override)
        self.kf_override_btn.setFixedSize(PANEL_CTRL_W, PANEL_BTN_H)
        self._panel_btns.append(self.kf_override_btn)
        add_row(None, self.kf_override_btn)
        self._refresh_kerf_ui()

        # LEAD-IN
        add_header("LEAD-IN")
        self.li_minus_btn = QPushButton("−")
        self.li_minus_btn.clicked.connect(lambda: self._step_lead_in(-0.5))
        self.li_val_lbl = QLabel(f"{self._lead_in_len:.1f} mm")
        self.li_val_lbl.setObjectName("SpinValue")
        self.li_val_lbl.setAlignment(Qt.AlignCenter)
        self.li_plus_btn = QPushButton("+")
        self.li_plus_btn.clicked.connect(lambda: self._step_lead_in(+0.5))
        add_row("Length", stepper(self.li_minus_btn, self.li_val_lbl, self.li_plus_btn))
        self.li_arc_btn = QPushButton("Arc")
        self.li_line_btn = QPushButton("Line")
        self.li_arc_btn.clicked.connect(lambda: self._set_lead_in_style("arc"))
        self.li_line_btn.clicked.connect(lambda: self._set_lead_in_style("line"))
        add_row("Style", pair(self.li_arc_btn, self.li_line_btn))
        self._style_toggle(self.li_arc_btn, self.li_line_btn, self._lead_in_style)

        # LEAD-OUT
        add_header("LEAD-OUT")
        self.lo_minus_btn = QPushButton("−")
        self.lo_minus_btn.clicked.connect(lambda: self._step_lead_out(-0.5))
        self.lo_val_lbl = QLabel(f"{self._lead_out_len:.1f} mm")
        self.lo_val_lbl.setObjectName("SpinValue")
        self.lo_val_lbl.setAlignment(Qt.AlignCenter)
        self.lo_plus_btn = QPushButton("+")
        self.lo_plus_btn.clicked.connect(lambda: self._step_lead_out(+0.5))
        add_row("Length", stepper(self.lo_minus_btn, self.lo_val_lbl, self.lo_plus_btn))
        self.lo_arc_btn = QPushButton("Arc")
        self.lo_line_btn = QPushButton("Line")
        self.lo_arc_btn.clicked.connect(lambda: self._set_lead_out_style("arc"))
        self.lo_line_btn.clicked.connect(lambda: self._set_lead_out_style("line"))
        add_row("Style", pair(self.lo_arc_btn, self.lo_line_btn))
        self._style_toggle(self.lo_arc_btn, self.lo_line_btn, self._lead_out_style)

        # MARKING
        add_header("MARKING", "SectionTitleMark")
        self.mk_light_btn = QPushButton("Light")
        self.mk_heavy_btn = QPushButton("Heavy")
        self.mk_light_btn.clicked.connect(lambda: self._set_marking_style("light"))
        self.mk_heavy_btn.clicked.connect(lambda: self._set_marking_style("heavy"))
        add_row("Depth", pair(self.mk_light_btn, self.mk_heavy_btn))
        self._style_toggle_pair(self.mk_light_btn, self.mk_heavy_btn, self._marking_style == "light")

        self.mk_info_lbl = QLabel("")
        self.mk_info_lbl.setWordWrap(True)
        # Monospace so the Air/Argon columns line up as a table; same size as the other info text.
        self.mk_info_lbl.setStyleSheet(
            f"color: {C_DIM}; font-family: 'IBM Plex Mono'; font-size: {PANEL_INFO_PT}pt;"
        )
        add_full(self.mk_info_lbl)

        # NO-KERF CUTS
        add_header("NO-KERF CUTS", "SectionTitleMagenta")
        nk_note = QLabel("Open paths: no offset, no lead-in.")
        nk_note.setObjectName("DimText")
        nk_note.setStyleSheet(info_css)
        add_full(nk_note)

        # SHAPES
        add_header("SHAPES")
        mode_box = QWidget()
        mode_row = QHBoxLayout(mode_box)
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(PANEL_CTL_GAP)
        self.flip_mode_btn = QPushButton("FLIP SHAPE")
        self.place_mode_btn = QPushButton("PLACE LEAD")
        for b in (self.flip_mode_btn, self.place_mode_btn):
            b.setFixedHeight(PANEL_BTN_H)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self._panel_btns.append(b)
        self.flip_mode_btn.clicked.connect(lambda: self._set_mode("flip"))
        self.place_mode_btn.clicked.connect(lambda: self._set_mode("place"))
        mode_row.addWidget(self.place_mode_btn)
        mode_row.addWidget(self.flip_mode_btn)
        mode_box.setFixedHeight(PANEL_BTN_H)
        self._ctl_boxes.append(mode_box)
        add_full(mode_box)

        self.sh_help = QLabel("")
        self.canvas.set_mode(self._mode)
        self.sh_help.setStyleSheet(f"color: {C_FG}; font-family: 'IBM Plex Sans'; font-size: {PANEL_INFO_PT}pt;")
        add_full(self.sh_help)
        self._refresh_mode_ui()

        self.counts_lbl = QLabel("")
        self.counts_lbl.setWordWrap(True)
        self.counts_lbl.setStyleSheet(f"color: {C_FG}; font-family: 'IBM Plex Sans'; font-size: {PANEL_INFO_PT}pt;")
        add_full(self.counts_lbl)

        panel.setRowStretch(self._panel_row, 1)
        self._panel_row += 1
        # CANCEL (left) and APPLY (right) side by side at the bottom of the right
        # control column, filling the column width, so a right-handed operator can
        # rest a hand on the right edge of the touchscreen. Nothing sits under the
        # preview except the legend, so the preview grows down into that space.
        btn_box = QWidget()
        btn_row = QHBoxLayout(btn_box)
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(PANEL_CTL_GAP + 8)
        cancel_btn = QPushButton("CANCEL")
        cancel_btn.setObjectName("CancelBtn")
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QPushButton("APPLY")
        apply_btn.setObjectName("ApplyBtn")
        apply_btn.clicked.connect(self.accept)
        for b in (cancel_btn, apply_btn):
            b.setFixedHeight(FOOT_BTN_H)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        btn_row.addWidget(cancel_btn, 1)
        btn_row.addWidget(apply_btn, 1)
        btn_box.setFixedHeight(FOOT_BTN_H)
        panel.addWidget(btn_box, self._panel_row, 0, 1, 2)
        # Spacer under the buttons: legend height + gap above the legend, so the
        # CANCEL/APPLY bottom edge lines up with the bottom of the preview frame.
        self._panel_row += 1
        spacer = QWidget()
        # The grid's own row spacing already matches the gap between the canvas
        # and the legend, so the spacer is exactly the legend height.
        spacer.setFixedHeight(self.legend.height())
        panel.addWidget(spacer, self._panel_row, 0, 1, 2)
        self._foot_spacer = spacer
        body.addWidget(panel_w, 0)
        root.addLayout(body, 1)


    def _build_zoom_strip(self) -> None:
        """Narrow vertical zoom/pan strip on the right edge of the preview."""
        strip = QWidget(self.canvas)
        strip.setObjectName("ZoomStrip")
        lay = QVBoxLayout(strip)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(ZOOM_STRIP_GAP)
        c = self.canvas
        specs = [
            ("+", "ZoomIn", lambda: c.zoom_at(c.ZOOM_STEP)),
            ("\u2212", "ZoomOut", lambda: c.zoom_at(1.0 / c.ZOOM_STEP)),
            ("\u2191", "PanUp", lambda: c.pan_step(0, -1)),
            ("\u2190", "PanLeft", lambda: c.pan_step(-1, 0)),
            ("\u2192", "PanRight", lambda: c.pan_step(1, 0)),
            ("\u2193", "PanDown", lambda: c.pan_step(0, 1)),
            ("FIT", "ZoomFit", lambda: c.reset_view()),
        ]
        self.zoom_buttons = {}
        for text, name, fn in specs:
            b = QPushButton(text, strip)
            b.setObjectName(name)
            b.setProperty("zoomBtn", "true")
            b.setFixedSize(ZOOM_STRIP_W, ZOOM_STRIP_H)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _checked=False, f=fn: f())
            lay.addWidget(b)
            self.zoom_buttons[name] = b
        strip.setFixedSize(ZOOM_STRIP_W, 7 * ZOOM_STRIP_H + 6 * ZOOM_STRIP_GAP)
        self.zoom_strip = strip
        self.canvas.installEventFilter(self)
        self._place_zoom_strip()

    def _place_zoom_strip(self) -> None:
        st = self.zoom_strip
        x = self.canvas.width() - st.width() - 10
        y = (self.canvas.height() - st.height()) // 2
        st.move(max(0, x), max(0, y))
        st.raise_()

    def eventFilter(self, obj, event):
        if obj is self.canvas and event.type() == QEvent.Resize and hasattr(self, "zoom_strip"):
            self._place_zoom_strip()
        return super().eventFilter(obj, event)

    def _add_length_row(self, parent_layout, label_text: str, value: float, step_cb) -> QLabel:
        row = QHBoxLayout()
        lbl = QLabel(label_text)
        lbl.setFixedWidth(120)
        lbl.setStyleSheet(f"color: {C_FG}; font-size: 11pt;")
        minus = QPushButton("−")
        minus.setFixedSize(36, 34)
        minus.clicked.connect(lambda: step_cb(-0.5))
        val = QLabel(f"{value:.1f} mm")
        val.setObjectName("SpinValue")
        val.setAlignment(Qt.AlignCenter)
        val.setFixedSize(102, 34)
        plus = QPushButton("+")
        plus.setFixedSize(36, 34)
        plus.clicked.connect(lambda: step_cb(+0.5))
        row.addWidget(lbl)
        row.addWidget(minus)
        row.addWidget(val)
        row.addWidget(plus)
        row.addStretch(1)
        parent_layout.addLayout(row)
        return val

    def _add_style_row(self, parent_layout, label_text: str, current: str, set_cb):
        row = QHBoxLayout()
        lbl = QLabel(label_text)
        lbl.setFixedWidth(120)
        lbl.setStyleSheet(f"color: {C_FG}; font-size: 11pt;")
        arc_b = QPushButton("Arc")
        arc_b.setFixedSize(88, 34)
        line_b = QPushButton("Line")
        line_b.setFixedSize(88, 34)
        arc_b.clicked.connect(lambda: set_cb("arc"))
        line_b.clicked.connect(lambda: set_cb("line"))
        row.addWidget(lbl)
        row.addWidget(arc_b)
        row.addWidget(line_b)
        row.addStretch(1)
        parent_layout.addLayout(row)
        self._style_toggle(arc_b, line_b, current)
        return arc_b, line_b

    def _style_toggle(self, arc_b: QPushButton, line_b: QPushButton, active: str) -> None:
        arc_b.setProperty("active", "true" if active == "arc" else "false")
        line_b.setProperty("active", "true" if active == "line" else "false")
        for b in (arc_b, line_b):
            b.style().unpolish(b)
            b.style().polish(b)
        # Re-polishing lets the app stylesheet reset the button size; undo it now,
        # before the next repaint, so the button never shows the smaller size.
        self._restore_button_sizes()

    def _selected_material_name(self) -> str:
        return self.mat_combo.currentText()

    def _default_lead_in(self) -> float:
        return kc.default_lead_in_len(self._selected_material_name())

    def _set_mode(self, mode: str) -> None:
        self._mode = "place" if mode == "place" else "flip"
        self.canvas.set_mode(self._mode)
        self._refresh_mode_ui()

    def _refresh_mode_ui(self) -> None:
        self._style_toggle_pair(self.flip_mode_btn, self.place_mode_btn, self._mode == "flip")
        if self._mode == "place":
            self.sh_help.setText("Touch a closed shape where you want\nits lead-in and lead-out."
                                 "\nDrag to move the view when zoomed in.")
        else:
            self.sh_help.setText("Touch a closed shape to switch it\nbetween outside and inside."
                                 "\nDrag to move the view when zoomed in.")

    def _style_toggle_pair(self, first: QPushButton, second: QPushButton, first_active: bool) -> None:
        first.setProperty("active", "true" if first_active else "false")
        second.setProperty("active", "false" if first_active else "true")
        for b in (first, second):
            b.style().unpolish(b)
            b.style().polish(b)
        # Re-polishing lets the app stylesheet reset the button size; undo it now,
        # before the next repaint, so the button never shows the smaller size.
        self._restore_button_sizes()

    def _place_lead(self, contour_id: int, world_pt: kc.Point) -> None:
        if not self._result:
            return
        target = next((c for c in self._result.contours if c.id == contour_id and c.is_closed), None)
        if target is None or target.cut_type == "no_kerf" or kc.is_non_cut(target):
            return
        plan = next((pl for pl in self._result.plans if pl.contour.id == contour_id), None)
        if plan is None or len(plan.torch_path) < 2:
            return
        # Store the nearest point on the current torch path
        _, _, q = kc.nearest_point_on_path(plan.torch_path, world_pt)
        self._placements[contour_id] = (q[0], q[1])
        self._recompute()

    def _fmt_kerf(self, mm: float) -> str:
        """Kerf text in the file's units: mm (2 decimals) or inch (4 decimals) for G20 files."""
        if self._inch_file:
            return f"{mm / 25.4:.4f} in"
        return f"{mm:.2f} mm"

    def _refresh_kerf_ui(self) -> None:
        on = self._kerf_override_on
        self.kf_val_lbl.setText(self._fmt_kerf(self._kerf_width))
        for b in (self.kf_minus_btn, self.kf_plus_btn):
            b.setEnabled(on)
        self.kf_override_btn.setChecked(on)
        self.kf_override_btn.setProperty("active", "true" if on else "false")
        self.kf_override_btn.style().unpolish(self.kf_override_btn)
        self.kf_override_btn.style().polish(self.kf_override_btn)
        self._restore_button_sizes()
        # Read-only look while the material value is shown
        self.kf_val_lbl.setStyleSheet("" if on else f"color: {C_DIM};")

    def _toggle_kerf_override(self) -> None:
        self._kerf_override_on = not self._kerf_override_on
        if self._kerf_override_on:
            # Start from the material value so the first +/- moves from there
            self._kerf_override = max(0.0, min(kc.KERF_OVERRIDE_MAX, self._material_kerf))
            self._kerf_width = self._kerf_override
        else:
            self._kerf_width = self._material_kerf
        self._refresh_kerf_ui()
        self._refresh_mat_meta()
        self._recompute()

    def _step_kerf(self, delta: float) -> None:
        if not self._kerf_override_on:
            return
        step = kc.KERF_OVERRIDE_STEP
        v = round((self._kerf_override + delta) / step) * step
        self._kerf_override = max(0.0, min(kc.KERF_OVERRIDE_MAX, round(v, 4)))
        self._kerf_width = self._kerf_override
        self._refresh_kerf_ui()
        self._refresh_mat_meta()
        self._recompute()

    def _refresh_mat_meta(self) -> None:
        data = self.mat_combo.currentData()
        kerf_txt = f"Kerf {self._fmt_kerf(self._kerf_width)}"
        if self._kerf_override_on:
            kerf_txt += " (override)"
        if data:
            _, _, spd = data
            if spd > 0:
                spd_txt = f"   Speed {spd / 25.4:.1f} in/min" if self._inch_file else f"   Speed {int(round(spd))} mm/min"
            else:
                spd_txt = ""
            self.mat_meta.setText(f"{kerf_txt}{spd_txt}")
        else:
            self.mat_meta.setText(kerf_txt)

    def _on_material_changed(self, idx: int) -> None:
        data = self.mat_combo.itemData(idx)
        if not data:
            return
        mnum, mkerf, _ = data
        self._selected_mat_num = mnum
        self._material_kerf = float(mkerf)
        self._kerf_override_on = False
        self._kerf_override = float(mkerf)
        self._kerf_width = float(mkerf)
        self._refresh_kerf_ui()
        if not self._lead_in_manual:
            self._lead_in_len = self._default_lead_in()
            self.li_val_lbl.setText(f"{self._lead_in_len:.1f} mm")
        self._refresh_mat_meta()
        self._recompute()

    def _step_lead_in(self, delta: float) -> None:
        self._lead_in_manual = True
        self._lead_in_len = max(0.0, min(25.0, round((self._lead_in_len + delta) * 2) / 2.0))
        self.li_val_lbl.setText(f"{self._lead_in_len:.1f} mm")
        self._recompute()

    def _step_lead_out(self, delta: float) -> None:
        self._lead_out_len = max(0.0, min(15.0, round((self._lead_out_len + delta) * 2) / 2.0))
        self.lo_val_lbl.setText(f"{self._lead_out_len:.1f} mm")
        self._recompute()

    def _set_lead_in_style(self, st: str) -> None:
        self._lead_in_style = st
        self._style_toggle(self.li_arc_btn, self.li_line_btn, st)
        self._recompute()

    def _set_lead_out_style(self, st: str) -> None:
        self._lead_out_style = st
        self._style_toggle(self.lo_arc_btn, self.lo_line_btn, st)
        self._recompute()

    def _set_marking_style(self, st: str) -> None:
        self._marking_style = "heavy" if st == "heavy" else "light"
        self._style_toggle_pair(self.mk_light_btn, self.mk_heavy_btn, self._marking_style == "light")
        self._recompute()

    def _refresh_marking_info(self) -> None:
        mat_name = self.mat_combo.currentText()
        air_cfg = kc.marking_settings_for_material(mat_name, gas="air", style=self._marking_style)
        arg_cfg = kc.marking_settings_for_material(mat_name, gas="argon", style=self._marking_style)
        if air_cfg is None and arg_cfg is None:
            self.mk_light_btn.setEnabled(False)
            self.mk_heavy_btn.setEnabled(False)
            self.mk_info_lbl.setText("Not supported by active plasma profile.")
            return
        self.mk_light_btn.setEnabled(True)
        self.mk_heavy_btn.setEnabled(True)
        has_air = bool(self._result and any(c.role == "mark_air" for c in self._result.contours))
        has_arg = bool(self._result and any(c.role == "mark_argon" for c in self._result.contours))
        lines = []
        if air_cfg is not None and (has_air or not has_arg):
            lines.append(
                f"Air:   {air_cfg['amps']} A | {int(round(air_cfg['speed_mm_min']))} mm/min | {air_cfg['cut_height_mm']:.1f} mm"
            )
        if arg_cfg is not None and (has_arg or not has_air):
            lines.append(
                f"Argon: {arg_cfg['amps']} A | {int(round(arg_cfg['speed_mm_min']))} mm/min | {arg_cfg['cut_height_mm']:.1f} mm"
            )
        if (air_cfg and air_cfg.get("single_style")) or (arg_cfg and arg_cfg.get("single_style")):
            lines.append("Aluminum uses one marking setting.")
        self.mk_info_lbl.setText("\n".join(lines))

    def _flip_shape(self, contour_id: int) -> None:
        if not self._result:
            return
        target = next((c for c in self._result.contours if c.id == contour_id and c.is_closed), None)
        if target is None or kc.is_non_cut(target):
            return
        # Flip ONLY this shape; nested shapes stay untouched
        self._overrides[contour_id] = "inside" if target.cut_type == "outside" else "outside"
        self._recompute()

    def _recompute(self) -> None:
        self._result = kc.process_gcode(
            self._raw_gcode,
            # Material kerf; an active override is passed separately so the
            # output comment can name the material value.
            kerf_width=self._material_kerf,
            lead_in_len=self._lead_in_len,
            lead_in_style=self._lead_in_style,
            lead_out_len=self._lead_out_len,
            lead_out_style=self._lead_out_style,
            overrides=self._overrides,
            material_name=self.mat_combo.currentText(),
            require_marker=False,
            placements=self._placements,
            marking_style=self._marking_style,
            material_num=self._selected_mat_num,
            **({"kerf_override": self._kerf_override} if self._kerf_override_on else {}),
        )
        self.canvas.set_result(self._result)
        self._refresh_marking_info()
        out_c = sum(1 for c in self._result.contours if c.cut_type == "outside")
        in_c = sum(1 for c in self._result.contours if c.cut_type == "inside")
        nk_c = sum(1 for c in self._result.contours if c.cut_type == "no_kerf" and not kc.is_non_cut(c))
        dm_c = sum(1 for c in self._result.contours if kc.is_dimple(c))
        ma_c = sum(1 for c in self._result.contours if c.role == "mark_air")
        mg_c = sum(1 for c in self._result.contours if c.role == "mark_argon")
        parts = [f"{out_c} outside", f"{in_c} inside"]
        if nk_c:
            parts.append(f"{nk_c} no kerf")
        if dm_c:
            parts.append(f"{dm_c} dimple" + ("s" if dm_c != 1 else ""))
        if ma_c:
            parts.append(f"{ma_c} mark air")
        if mg_c:
            parts.append(f"{mg_c} mark argon")
        stock_warns = [w for w in self._result.warnings if w.startswith("Stock:")]
        if stock_warns:
            parts.append("⚠ " + " ".join(stock_warns))
        self.counts_lbl.setText("  ".join(parts))

    def _target_screen(self):
        """Screen QtPlasmaC is on (parent window), else this window's screen."""
        scr = None
        try:
            pw = self.parentWidget()
            if pw is not None:
                top = pw.window()
                hnd = top.windowHandle()
                scr = hnd.screen() if hnd is not None else None
                if scr is None and hasattr(top, "screen"):
                    scr = top.screen()
        except Exception:
            scr = None
        if scr is None:
            try:
                scr = self.screen()
            except Exception:
                scr = None
        if scr is None:
            scr = QApplication.primaryScreen()
        return scr

    def show_full_screen_on_parent(self) -> None:
        scr = self._target_screen()
        if scr is not None:
            self.setGeometry(scr.geometry())
            hnd = self.windowHandle()
            if hnd is not None:
                try:
                    hnd.setScreen(scr)
                except Exception:
                    pass
        self.showFullScreen()

    def showEvent(self, event):
        super().showEvent(event)
        self.show_full_screen_on_parent()
        self._restore_button_sizes()

    def event(self, ev):
        handled = super().event(ev)
        if ev.type() in (QEvent.StyleChange, QEvent.Polish, QEvent.Show, QEvent.Resize):
            self._restore_button_sizes()
        return handled

    def _restore_button_sizes(self) -> None:
        """Put back button sizes that the QtPlasmaC app stylesheet overrode."""
        if getattr(self, "_restoring_sizes", True) or not hasattr(self, "_fixed_btns"):
            return
        self._restoring_sizes = True
        try:
            for b, mn, mx in self._fixed_btns:
                try:
                    if b.minimumSize() != mn or b.maximumSize() != mx:
                        b.setMinimumSize(mn)
                        b.setMaximumSize(mx)
                    # A button that is not fixed-width (PLACE LEAD / FLIP SHAPE,
                    # CANCEL / APPLY) is stretched by its layout. Putting its
                    # limits back does not resize it until the layout runs, so
                    # re-run the parent layout now, before the next repaint.
                    if mn != mx:
                        pw = b.parentWidget()
                        lay = pw.layout() if pw is not None else None
                        if lay is not None:
                            lay.invalidate()
                            lay.activate()
                except RuntimeError:
                    # Button already deleted while the dialog is closing.
                    continue
        finally:
            self._restoring_sizes = False

    def _schedule_button_size_restore(self) -> None:
        """Restore button sizes once the current event (polish) has finished."""
        if getattr(self, "_size_restore_pending", False):
            return
        self._size_restore_pending = True

        def _run():
            self._size_restore_pending = False
            try:
                self._restore_button_sizes()
            except RuntimeError:
                pass
        QTimer.singleShot(0, _run)

    def _return_focus(self) -> None:
        pw = self.parentWidget()
        if pw is None:
            return
        try:
            top = pw.window()
            top.activateWindow()
            top.raise_()
        except Exception:
            pass

    def done(self, result: int) -> None:
        super().done(result)
        self._return_focus()

    def get_settings(self) -> dict:
        return {
            "material_num": self._selected_mat_num,
            "material_name": self.mat_combo.currentText(),
            "kerf_width": self._kerf_width,
            "material_kerf": self._material_kerf,
            "kerf_override": self._kerf_override if self._kerf_override_on else None,
            "lead_in_len": self._lead_in_len,
            "lead_in_manual": self._lead_in_manual,
            "lead_in_style": self._lead_in_style,
            "lead_out_len": self._lead_out_len,
            "lead_out_style": self._lead_out_style,
            "marking_style": self._marking_style,
            "overrides": dict(self._overrides),
            "placements": {k: [v[0], v[1]] for k, v in self._placements.items()},
        }


# ---------------------------------------------------------------------------
# QtPlasmaC Runtime Controller
# ---------------------------------------------------------------------------

class KerfController:
    """Wires CutSetupDialog + custom_filter.py state into QtPlasmaC."""

    PREF_SECTION = "ARCRUNNER_KERF"

    def __init__(self, handler, hal_mod, status_mod, linuxcnc_mod, action_mod):
        self.h = handler
        self.hal = hal_mod
        self.STATUS = status_mod
        self.linuxcnc = linuxcnc_mod
        self.ACTION = action_mod

        self._active_file: Optional[str] = None
        self._overrides_by_file: Dict[str, Dict[int, str]] = {}
        self._placements_by_file: Dict[str, Dict[int, kc.Point]] = {}
        # Per-file lead-in the operator set by hand in CUT SETUP (APPLY). Files not
        # listed use the material rule: greater of 5 mm and material thickness.
        self._lead_in_by_file: Dict[str, float] = {}
        # Kerf override from CUT SETUP, this job only: kept in memory and in the
        # /tmp state file for custom_filter.py. Never written to prefs or materials.
        self._kerf_override_by_file: Dict[str, float] = {}
        self._kerf_override_mat: Optional[int] = None
        self._suppress_next_dialog = False
        self._user_open = False
        self._internal_reload = False
        self._prompted_file: Optional[str] = None
        self._dialog_open = False
        self._last_kerf: Optional[float] = None
        self._pending_reload_at: Optional[float] = None
        self._btn_hooked = False
        # Reload bookkeeping: open_filter_program is asynchronous, so a reload we
        # started finishes later. _reload_started_at is when we asked for it.
        self._reload_started_at: Optional[float] = None
        self._reload_when_idle = False

        # Load saved lead preferences
        prefs = getattr(self.h, "PREFS", None)
        self._last_real_mat_num: Optional[int] = None
        self._synced_mat_num: Optional[int] = None
        self._active_has_marks = False
        self._last_real_mat_name: str = ""
        if prefs is not None:
            self.lead_in_style = str(prefs.getpref("Lead in style", "arc", str, self.PREF_SECTION))
            self.lead_out_len = float(prefs.getpref("Lead out length", 0.0, float, self.PREF_SECTION))
            self.lead_out_style = str(prefs.getpref("Lead out style", "line", str, self.PREF_SECTION))
            _mk = str(prefs.getpref("Marking style", "light", str, self.PREF_SECTION) or "light").strip().lower()
            self.marking_style = "heavy" if _mk == "heavy" else "light"
        else:
            self.lead_in_style = "arc"
            self.lead_out_len = 0.0
            self.lead_out_style = "line"
            self.marking_style = "light"

        self._sync_state_file()
        self.STATUS.connect("file-loaded", self._on_file_loaded)
        self._hook_load_paths()

    def _live_kerf(self) -> float:
        try:
            return float(self.h.w.kerf_width.value())
        except Exception:
            try:
                return float(self.hal.get_value("plasmac.kerf-width"))
            except Exception:
                return 1.35

    def _current_material_num(self) -> int:
        try:
            txt = self.h.w.materials_box.currentText()
            if ": " in txt:
                return int(txt.split(": ", 1)[0])
        except Exception:
            pass
        return 0

    def _current_material_name(self) -> str:
        try:
            txt = self.h.w.materials_box.currentText()
            return txt.split(": ", 1)[1] if ": " in txt else txt
        except Exception:
            return ""

    def _material_list(self) -> List[Tuple[int, str, float, float]]:
        out: List[Tuple[int, str, float, float]] = []
        md = getattr(self.h, "materialDict", None) or {}
        for k in sorted(md.keys()):
            try:
                if int(k) >= 1000000:
                    continue
            except Exception:
                continue
            v = md[k]
            try:
                # QtPlasmaC materialDict: [name, kerf, pierceH, pierceD, pjH, pjD, cutH, cutSpeed, ...]
                out.append((int(k), str(v[0]), float(v[1]), float(v[7])))
            except Exception:
                pass
        return out

    def _select_material_num(self, mat_num: int) -> bool:
        try:
            prefix = f"{int(mat_num):05d}: "
            for i in range(self.h.w.materials_box.count()):
                if self.h.w.materials_box.itemText(i).startswith(prefix):
                    self.h.w.materials_box.setCurrentIndex(i)
                    return True
        except Exception:
            pass
        return False

    def _sync_state_file(self) -> None:
        cur_num = self._current_material_num()
        if cur_num >= 1000000:
            # Never overwrite cutting kerf/material state with a temporary marking material.
            return
        cur_name = self._current_material_name()
        self._last_real_mat_num = cur_num
        self._synced_mat_num = cur_num
        if cur_name:
            self._last_real_mat_name = cur_name
        kerf = self._live_kerf()
        self._last_kerf = kerf
        ov_serialized = {
            fpath: {str(k): v for k, v in d.items()}
            for fpath, d in self._overrides_by_file.items()
        }
        active_mid = ""
        try:
            import plasma_machine as _kr_pm
            active_mid = str(_kr_pm.load_machine_profile().get("id") or "")
        except Exception:
            active_mid = ""
        state = {
            "kerf_override_by_file": {f: float(v) for f, v in self._kerf_override_by_file.items()},
            "machine_id": active_mid,
            "kerf_width": kerf,
            "material_num": cur_num,
            "material_name": cur_name,
            "marking_style": self.marking_style,
            "lead_in_by_file": dict(self._lead_in_by_file),
            "lead_in_style": self.lead_in_style,
            "lead_out_len": self.lead_out_len,
            "lead_out_style": self.lead_out_style,
            "overrides": ov_serialized,
            "placements": {
                fpath: {str(k): [float(v[0]), float(v[1])] for k, v in d.items()}
                for fpath, d in self._placements_by_file.items()
            },
        }
        try:
            _write_state_atomic(state)
        except Exception:
            pass

    def _save_prefs(self) -> None:
        prefs = getattr(self.h, "PREFS", None)
        if prefs is None:
            return
        try:
            prefs.putpref("Lead in style", self.lead_in_style, str, self.PREF_SECTION)
            prefs.putpref("Lead out length", self.lead_out_len, float, self.PREF_SECTION)
            prefs.putpref("Lead out style", self.lead_out_style, str, self.PREF_SECTION)
            prefs.putpref("Marking style", self.marking_style, str, self.PREF_SECTION)
        except Exception:
            pass

    def reload_profile(self, profile=None) -> None:
        """Sync kerf state file with the newly selected machine and reload loaded G-code."""
        self._sync_state_file()
        self._pending_reload_at = None
        self._reload_when_idle = False
        if self._active_file and self._is_idle():
            self._reload_program(suppress_dialog=True)

    def _reload_program(self, suppress_dialog: bool) -> None:
        """Reload the loaded program through QtPlasmaC without reopening CUT SETUP."""
        if suppress_dialog:
            self._suppress_next_dialog = True
        self._reload_started_at = time.monotonic()
        try:
            self.h.file_reload_clicked()
        except Exception:
            self._reload_started_at = None
            if suppress_dialog:
                self._suppress_next_dialog = False

    def _hook_load_paths(self) -> None:
        """Tell a user file open apart from an internal reload.

        QtPlasmaC reloads the program (ACTION.OPEN_PROGRAM of the same file, which
        fires file-loaded again) after X0 Y0 (touch_xy_clicked -> touch_off_xy ->
        file_reload_clicked), WCS changes, cut-type toggles, camera alignment,
        editor exit, the RELOAD button and our own reloads. All of those go
        through handler.file_reload_clicked. A user open goes through the file
        manager (handler.new_load) or the editor's open (handler.new_openReturn).
        """
        h = self.h
        try:
            orig_reload = h.file_reload_clicked

            def reload_wrapper(*_a, _orig=orig_reload, **_kw):
                # The RELOAD button's clicked signal passes a bool that
                # file_reload_clicked() does not accept, so drop it.
                self._user_open = False
                self._internal_reload = True
                try:
                    return _orig()
                finally:
                    # file-loaded is emitted while the program is opened; if the
                    # reload did not load anything, drop the flag shortly after.
                    QTimer.singleShot(3000, self._clear_internal_reload)

            h.file_reload_clicked = reload_wrapper
        except Exception:
            pass
        # The file manager and editor classes were patched (class_patch__) before
        # qtplasmac_custom.py runs, so wrap the class methods that are actually called.
        targets = []
        try:
            targets.append((type(h.w.filemanager), "load"))
        except Exception:
            pass
        try:
            targets.append((type(h.w.gcode_editor), "openReturn"))
        except Exception:
            pass
        for cls, name in targets:
            try:
                orig = getattr(cls, name)
                if getattr(orig, "_arcrunner_kerf_wrapped", False):
                    continue

                def open_wrapper(widget, fname=None, *a, _orig=orig, **kw):
                    if fname is not None:
                        self._internal_reload = False
                        self._user_open = True
                        # A deliberate open always gets CUT SETUP, even if an
                        # earlier reload of ours never finished.
                        self._suppress_next_dialog = False
                    return _orig(widget, fname, *a, **kw)

                open_wrapper._arcrunner_kerf_wrapped = True
                if inspect.ismethod(orig):
                    # QtPlasmaC stores bound handler methods (self.new_load) on these
                    # classes, so the widget instance is not passed as an argument.
                    def bound_wrapper(fname=None, *a, _orig=orig, **kw):
                        if fname is not None:
                            self._internal_reload = False
                            self._user_open = True
                            self._suppress_next_dialog = False
                        return _orig(fname, *a, **kw)

                    bound_wrapper._arcrunner_kerf_wrapped = True
                    setattr(cls, name, staticmethod(bound_wrapper))
                else:
                    setattr(cls, name, open_wrapper)
            except Exception:
                pass

    def _clear_internal_reload(self) -> None:
        # Only drop the flag if the reload we marked has already reported back;
        # a slow filter program may still be running.
        if self._reload_started_at is None:
            self._internal_reload = False

    def _clear_load_flags(self) -> None:
        self._user_open = False
        self._internal_reload = False
        self._suppress_next_dialog = False

    def _on_file_loaded(self, _obj, _filename) -> None:
        src = getattr(self.ACTION, "prefilter_path", None) or ""
        self._reload_started_at = None
        if not src or not os.path.isfile(src):
            self._active_file = None
            self._clear_load_flags()
            return
        try:
            with open(src, "r", encoding="utf-8", errors="replace") as fh:
                raw = fh.read()
        except Exception:
            self._active_file = None
            self._clear_load_flags()
            return

        if not kc.has_marker(raw):
            self._active_file = None
            self._clear_load_flags()
            return

        path = os.path.abspath(src)
        prev_active = self._active_file
        self._active_file = path
        self._last_kerf = self._live_kerf()
        self._active_has_marks = any(
            (m := kc.LAYER_COMMENT_RE.match(ln)) and m.group(1).strip().upper() in kc.LAYER_ROLES
            for ln in raw.splitlines()
        )

        user_open = self._user_open
        internal = self._internal_reload
        self._user_open = False
        self._internal_reload = False

        if user_open:
            self._suppress_next_dialog = False
            show = True
            # A deliberate open starts a new job: drop any kerf override.
            if self._kerf_override_by_file:
                self._kerf_override_by_file.clear()
                self._kerf_override_mat = None
                self._sync_state_file()
        elif self._suppress_next_dialog:
            self._suppress_next_dialog = False
            return
        elif internal:
            show = False
        else:
            # Unknown origin: only prompt when a different file became active.
            show = path != self._prompted_file and path != prev_active
        if not show:
            return
        self._prompted_file = path
        QTimer.singleShot(60, lambda p=path: self.open_dialog(p))

    def _is_idle(self) -> bool:
        try:
            st = self.linuxcnc.stat()
            st.poll()
            return st.interp_state == self.linuxcnc.INTERP_IDLE and not st.paused
        except Exception:
            return False

    def open_dialog(self, filepath: Optional[str] = None) -> None:
        if self._dialog_open:
            return
        if filepath is None and not self._is_idle():
            try:
                self.STATUS.emit("update-machine-log", "Cut Setup: stop the job before changing cut settings.", "TIME")
            except Exception:
                pass
            return
        path = filepath or self._active_file
        if not path or not os.path.isfile(path):
            try:
                self.STATUS.emit("update-machine-log", "Cut Setup: no LightBurn file loaded.", "TIME")
            except Exception:
                pass
            return

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                raw = fh.read()
        except Exception as err:
            try:
                self.STATUS.emit("update-machine-log", f"Cut Setup read error: {err}", "TIME")
            except Exception:
                pass
            return

        self._dialog_open = True
        try:
            dlg = CutSetupDialog(
                filename=path,
                raw_gcode=raw,
                materials=self._material_list(),
                current_mat_num=self._current_material_num(),
                kerf_width=self._live_kerf(),
                lead_in_len=self._lead_in_by_file.get(path),
                lead_in_manual=path in self._lead_in_by_file,
                lead_in_style=self.lead_in_style,
                lead_out_len=self.lead_out_len,
                lead_out_style=self.lead_out_style,
                overrides=self._overrides_by_file.get(path, {}),
                placements=self._placements_by_file.get(path, {}),
                marking_style=self.marking_style,
                kerf_override=self._kerf_override_by_file.get(path),
                parent=self.h.w,
            )
            dlg.show_full_screen_on_parent()
            if dlg.exec_() == QDialog.Accepted and self._is_idle():
                cfg = dlg.get_settings()
                if cfg.get("lead_in_manual"):
                    self._lead_in_by_file[path] = float(cfg["lead_in_len"])
                else:
                    self._lead_in_by_file.pop(path, None)
                self.lead_in_style = cfg["lead_in_style"]
                self.lead_out_len = cfg["lead_out_len"]
                self.lead_out_style = cfg["lead_out_style"]
                self.marking_style = cfg.get("marking_style", "light")
                self._overrides_by_file[path] = cfg["overrides"]
                self._placements_by_file[path] = {
                    int(k): (float(v[0]), float(v[1])) for k, v in cfg.get("placements", {}).items()
                }
                if cfg.get("kerf_override") is not None:
                    self._kerf_override_by_file = {path: float(cfg["kerf_override"])}
                    self._kerf_override_mat = int(cfg["material_num"])
                else:
                    self._kerf_override_by_file.pop(path, None)
                self._save_prefs()

                # Select chosen material in QtPlasmaC if changed
                cur_mat = self._current_material_num()
                if cfg["material_num"] != cur_mat:
                    try:
                        for i in range(self.h.w.materials_box.count()):
                            if self.h.w.materials_box.itemText(i).startswith(f"{cfg['material_num']:05d}: "):
                                self.h.w.materials_box.setCurrentIndex(i)
                                break
                    except Exception:
                        pass

                self._sync_state_file()
                self._pending_reload_at = None
                self._reload_when_idle = False
                self._reload_program(suppress_dialog=True)
        finally:
            self._dialog_open = False

    def tick(self) -> None:
        """Called ~every 100 ms from user_periodic.py."""
        # 1. Hook CUT SETUP user button (slot 18) once
        if not self._btn_hooked:
            try:
                btn = self.h.w["button_18"]
                code = self.h.PREFS.getpref("18 Code", "", str, "BUTTONS")
                if "cut_setup.py" in (code or ""):
                    btn.pressed.connect(self.open_dialog)
                    self._btn_hooked = True
            except Exception:
                pass

        # CUT SETUP is only available while the machine is idle, like OPEN and RELOAD.
        if self._btn_hooked:
            try:
                btn = self.h.w["button_18"]
                ok = self._is_idle() and bool(self.h.w.file_open.isEnabled())
                if btn.isEnabled() != ok:
                    btn.setEnabled(ok)
            except Exception:
                pass

        # 2. Keep state file synced & auto-reload when kerf/material changes while idle
        if self._dialog_open:
            return
        now = time.monotonic()
        # A reload that never produced a file-loaded (editor close cancelled, file
        # missing, filter program failed) must not leave its flags behind for a
        # later load. The filter itself can take a while, so allow 60 s.
        if self._reload_started_at is not None and now - self._reload_started_at > 60.0:
            self._reload_started_at = None
            self._internal_reload = False
            self._suppress_next_dialog = False
        cur_mat_num = self._current_material_num()
        if cur_mat_num >= 1000000:
            if self._is_idle() and self._last_real_mat_num is not None:
                self._select_material_num(self._last_real_mat_num)
            return
        self._last_real_mat_num = cur_mat_num
        cur_mat_name = self._current_material_name()
        if cur_mat_name:
            self._last_real_mat_name = cur_mat_name

        kerf = self._live_kerf()
        mat_changed = self._synced_mat_num is not None and cur_mat_num != self._synced_mat_num
        if (self._kerf_override_by_file and self._kerf_override_mat is not None
                and cur_mat_num != self._kerf_override_mat):
            # Changing the material clears the kerf override. An override applied
            # together with a material change in CUT SETUP belongs to that material.
            self._kerf_override_by_file.clear()
            self._kerf_override_mat = None
            self._sync_state_file()
        if mat_changed and not (self._active_file and self._active_has_marks):
            self._sync_state_file()
            mat_changed = False
        if mat_changed or self._last_kerf is None or abs(kerf - self._last_kerf) > 1e-4:
            self._sync_state_file()
            if self._active_file:
                if self._is_idle():
                    self._pending_reload_at = now + 0.35
                else:
                    # Cutting or paused: reload once the machine is idle again.
                    self._reload_when_idle = True

        if self._reload_when_idle and self._pending_reload_at is None and self._active_file and self._is_idle():
            self._reload_when_idle = False
            self._pending_reload_at = now + 0.35

        if self._pending_reload_at is not None and now >= self._pending_reload_at:
            if not self._active_file:
                self._pending_reload_at = None
                return
            if not self._is_idle():
                # Keep the request until the machine is idle.
                self._pending_reload_at = None
                self._reload_when_idle = True
                return
            self._pending_reload_at = None
            self._sync_state_file()
            self._reload_program(suppress_dialog=True)
