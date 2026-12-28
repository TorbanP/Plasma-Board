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

from PyQt5.QtCore import Qt, QPointF, QRectF, QTimer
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
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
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
C_MARK_AIR = "#ffe047"     # MARKAIR layer (yellow-gold, dot-dash)
C_MARK_ARGON = "#a78bfa"   # MARKARGON layer (violet, dotted)

_FONTS_LOADED = False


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
        self._mode = "flip"  # "flip" (FLIP SHAPE) | "place" (PLACE LEAD)
        self._result: Optional[kc.FilterResult] = None
        self._hover_id: Optional[int] = None
        self._scale = 1.0
        self._ox = 0.0
        self._oy = 0.0
        self._bx0 = 0.0
        self._by1 = 0.0
        self.setMouseTracking(True)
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
        avail_w = max(10.0, self.width() - 2 * pad)
        avail_h = max(10.0, self.height() - top_pad - pad)
        s = min(avail_w / w, avail_h / h)
        self._scale = s
        self._bx0 = bx0
        self._by1 = by1
        self._ox = (self.width() - w * s) * 0.5
        self._oy = top_pad + (self.height() - top_pad - pad - h * s) * 0.5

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
        if event.button() != Qt.LeftButton:
            return
        if self._on_dimple(event.localPos()):
            # Dimple markers are fixed: no flip and no lead placement.
            return
        if self._mode == "place":
            hit = self._place_hit(event.localPos())
            if hit is not None and self._on_place:
                self._on_place(hit[0], hit[1])
            return
        hid = self._hit_test(event.localPos())
        if hid is not None and self._on_flip:
            self._on_flip(hid)

    def _exaggerated_offset(self, pts: List[kc.Point], cut_type: str) -> List[kc.Point]:
        """Compute visually readable dashed torch path (~7 px off the outline)."""
        vis_dist = max(self._result.kerf_width * 0.5, 7.0 / max(self._scale, 1e-4))
        d = vis_dist if cut_type == "outside" else -vis_dist
        off = kc.offset_polygon(pts, d)
        if off is None:
            return list(pts)
        return kc.enforce_direction(off, cut_type)

    def _exaggerated_lead(self, lead: kc.LeadMove, at_start: bool, px_len: float = 18.0) -> List[QPointF]:
        """Lead drawn ~18 px long, anchored at its contour end (entry/exit) and keeping its shape and side."""
        pts = [self._to_screen(pt) for pt in lead.preview_pts]
        if len(pts) < 2:
            return []
        anchor = pts[0] if at_start else pts[-1]
        far = pts[-1] if at_start else pts[0]
        chord = math.hypot(far.x() - anchor.x(), far.y() - anchor.y())
        if chord < 1e-6:
            return []
        k = max(1.0, px_len / chord)
        return [
            QPointF(anchor.x() + (q.x() - anchor.x()) * k, anchor.y() + (q.y() - anchor.y()) * k)
            for q in pts
        ]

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
                    vis_ring = self._exaggerated_offset(c.points, c.cut_type)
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
                    lpts = self._exaggerated_lead(plan.lead_in, at_start=False)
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
                    lpts = self._exaggerated_lead(plan.lead_out, at_start=True)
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

        # 2c. Marking paths (MARKAIR & MARKARGON): exact drawn path, distinct color & line style.
        # Not clickable, not flippable, no leads.
        marks = [c for c in self._result.contours if kc.is_mark(c)]
        if marks:
            for c in marks:
                if len(c.points) < 2:
                    continue
                if c.role == "mark_argon":
                    pen = QPen(QColor(C_MARK_ARGON), 2.6, Qt.CustomDashLine)
                    pen.setDashPattern([2, 4])
                    pen.setCapStyle(Qt.RoundCap)
                else:
                    pen = QPen(QColor(C_MARK_AIR), 2.4, Qt.CustomDashLine)
                    pen.setDashPattern([8, 3, 2, 3])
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
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setFont(QFont("IBM Plex Sans", 9))
        items = [
            (C_OUT, "Outside", None),
            (C_IN, "Inside", None),
            (C_NK, "No kerf", None),
            (C_OUT_DASH, "Torch path", [5, 3]),
            ("#ffffff", "Lead-in", None),
        ]
        x = 6
        y = 13
        fm = p.fontMetrics()
        gap = 13
        line_w = 22
        for col, label, dash in items:
            if dash:
                pen = QPen(QColor(col), 2.2, Qt.CustomDashLine)
                pen.setDashPattern(dash)
            else:
                pen = QPen(QColor(col), 2.2, Qt.SolidLine)
            p.setPen(pen)
            p.drawLine(x, y, x + line_w, y)
            p.setPen(QColor(col))
            p.drawText(x + line_w + 5, y + 4, label)
            x += line_w + 5 + fm.horizontalAdvance(label) + gap

        # Pierce dot
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(C_RED)))
        p.drawEllipse(QPointF(x + 4, y), 4.0, 4.0)
        p.setPen(QColor("#ff8080"))
        p.drawText(x + 13, y + 4, "Pierce")
        x += 13 + fm.horizontalAdvance("Pierce") + gap

        # Dimple crosshair
        dcol = QColor(C_DIMPLE)
        cx = x + 6
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(dcol, 1.6))
        p.drawEllipse(QPointF(cx, y), 4.0, 4.0)
        p.drawLine(QPointF(cx - 7, y), QPointF(cx + 7, y))
        p.drawLine(QPointF(cx, y - 7), QPointF(cx, y + 7))
        p.setPen(dcol)
        p.drawText(x + 17, y + 4, "Dimple")
        x += 17 + fm.horizontalAdvance("Dimple") + gap

        # Mark Air (dot-dash yellow-gold)
        pen_air = QPen(QColor(C_MARK_AIR), 2.2, Qt.CustomDashLine)
        pen_air.setDashPattern([7, 3, 2, 3])
        pen_air.setCapStyle(Qt.RoundCap)
        p.setPen(pen_air)
        p.drawLine(x, y, x + line_w, y)
        p.setPen(QColor(C_MARK_AIR))
        p.drawText(x + line_w + 5, y + 4, "Mark Air")
        x += line_w + 5 + fm.horizontalAdvance("Mark Air") + gap

        # Mark Argon (dotted violet)
        pen_arg = QPen(QColor(C_MARK_ARGON), 2.4, Qt.CustomDashLine)
        pen_arg.setDashPattern([2, 4])
        pen_arg.setCapStyle(Qt.RoundCap)
        p.setPen(pen_arg)
        p.drawLine(x, y, x + line_w, y)
        p.setPen(QColor(C_MARK_ARGON))
        p.drawText(x + line_w + 5, y + 4, "Mark Argon")


# ---------------------------------------------------------------------------
# Cut Setup Review Dialog
# ---------------------------------------------------------------------------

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
    ):
        super().__init__(parent)
        ensure_fonts_loaded()
        self.setWindowTitle("ArcRunner — Cut Setup")
        self.setModal(True)
        self.resize(1180, 780)
        self.setWindowFlags(self.windowFlags() | Qt.Window)

        self._filename = filename
        self._raw_gcode = raw_gcode
        self._materials = materials or [(0, "Default Material", kerf_width, 0.0)]
        self._selected_mat_num = current_mat_num
        self._kerf_width = float(kerf_width)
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
        self._mode = "flip"
        self._result: Optional[kc.FilterResult] = None

        self._apply_style()
        self._build_ui()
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
                margin-top: 4px;
            }}
            QLabel#SectionTitleMagenta {{
                font-family: "Oxanium";
                font-size: 12pt;
                font-weight: 600;
                color: {C_NK};
                margin-top: 4px;
            }}
            QLabel#SectionTitleMark {{
                font-family: "Oxanium";
                font-size: 12pt;
                font-weight: 600;
                color: {C_MARK_AIR};
                margin-top: 4px;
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
        left.setSpacing(6)
        self.canvas = CutCanvasWidget(self._flip_shape, on_place_callback=self._place_lead)
        self.legend = LegendWidget()
        left.addWidget(self.canvas, 1)
        left.addWidget(self.legend, 0)
        body.addLayout(left, 1)

        # Right panel
        panel = QVBoxLayout()
        panel.setSpacing(5)
        panel_w = QWidget()
        panel_w.setFixedWidth(340)
        panel_w.setLayout(panel)

        # MATERIAL
        m_title = QLabel("MATERIAL")
        m_title.setObjectName("SectionTitle")
        panel.addWidget(m_title)

        self.mat_combo = QComboBox()
        sel_idx = 0
        for idx, (mnum, mname, mkerf, mspd) in enumerate(self._materials):
            self.mat_combo.addItem(mname, (mnum, mkerf, mspd))
            if mnum == self._selected_mat_num:
                sel_idx = idx
        self.mat_combo.setCurrentIndex(sel_idx)
        self.mat_combo.currentIndexChanged.connect(self._on_material_changed)
        panel.addWidget(self.mat_combo)

        self.mat_meta = QLabel("")
        self.mat_meta.setObjectName("DimText")
        panel.addWidget(self.mat_meta)
        self._refresh_mat_meta()

        # LEAD-IN
        li_title = QLabel("LEAD-IN")
        li_title.setObjectName("SectionTitle")
        panel.addWidget(li_title)
        self.li_val_lbl = self._add_length_row(panel, "Length", self._lead_in_len, self._step_lead_in)
        self.li_arc_btn, self.li_line_btn = self._add_style_row(
            panel, "Style", self._lead_in_style, self._set_lead_in_style
        )

        # LEAD-OUT
        lo_title = QLabel("LEAD-OUT")
        lo_title.setObjectName("SectionTitle")
        panel.addWidget(lo_title)
        self.lo_val_lbl = self._add_length_row(panel, "Length", self._lead_out_len, self._step_lead_out)
        self.lo_arc_btn, self.lo_line_btn = self._add_style_row(
            panel, "Style", self._lead_out_style, self._set_lead_out_style
        )

        # MARKING
        mk_title = QLabel("MARKING")
        mk_title.setObjectName("SectionTitleMark")
        panel.addWidget(mk_title)

        mk_row = QHBoxLayout()
        mk_lbl = QLabel("Depth")
        mk_lbl.setFixedWidth(120)
        mk_lbl.setStyleSheet(f"color: {C_FG}; font-size: 11pt;")
        self.mk_light_btn = QPushButton("Light")
        self.mk_light_btn.setFixedSize(88, 32)
        self.mk_heavy_btn = QPushButton("Heavy")
        self.mk_heavy_btn.setFixedSize(88, 32)
        self.mk_light_btn.clicked.connect(lambda: self._set_marking_style("light"))
        self.mk_heavy_btn.clicked.connect(lambda: self._set_marking_style("heavy"))
        mk_row.addWidget(mk_lbl)
        mk_row.addWidget(self.mk_light_btn)
        mk_row.addWidget(self.mk_heavy_btn)
        mk_row.addStretch(1)
        panel.addLayout(mk_row)
        self._style_toggle_pair(self.mk_light_btn, self.mk_heavy_btn, self._marking_style == "light")

        self.mk_info_lbl = QLabel("")
        self.mk_info_lbl.setWordWrap(True)
        self.mk_info_lbl.setStyleSheet(f"color: {C_DIM}; font-family: 'IBM Plex Mono'; font-size: 9.5pt;")
        panel.addWidget(self.mk_info_lbl)

        # NO-KERF CUTS
        nk_title = QLabel("NO-KERF CUTS")
        nk_title.setObjectName("SectionTitleMagenta")
        panel.addWidget(nk_title)

        nk_note = QLabel("Open paths: no offset, no lead-in.")
        nk_note.setObjectName("DimText")
        panel.addWidget(nk_note)

        # SHAPES
        sh_title = QLabel("SHAPES")
        sh_title.setObjectName("SectionTitle")
        panel.addWidget(sh_title)

        mode_row = QHBoxLayout()
        self.flip_mode_btn = QPushButton("FLIP SHAPE")
        self.place_mode_btn = QPushButton("PLACE LEAD")
        for b in (self.flip_mode_btn, self.place_mode_btn):
            b.setFixedHeight(34)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.flip_mode_btn.clicked.connect(lambda: self._set_mode("flip"))
        self.place_mode_btn.clicked.connect(lambda: self._set_mode("place"))
        mode_row.addWidget(self.flip_mode_btn)
        mode_row.addWidget(self.place_mode_btn)
        panel.addLayout(mode_row)

        self.sh_help = QLabel("")
        self.sh_help.setStyleSheet(f"color: {C_FG}; font-size: 11pt;")
        panel.addWidget(self.sh_help)
        self._refresh_mode_ui()

        self.counts_lbl = QLabel("")
        self.counts_lbl.setWordWrap(True)
        self.counts_lbl.setStyleSheet(f"color: {C_FG}; font-family: 'IBM Plex Mono'; font-size: 9.5pt;")
        panel.addWidget(self.counts_lbl)

        panel.addStretch(1)
        body.addWidget(panel_w, 0)
        root.addLayout(body, 1)

        # Footer
        foot = QHBoxLayout()
        foot.setContentsMargins(18, 4, 18, 0)
        cancel_btn = QPushButton("CANCEL")
        cancel_btn.setObjectName("CancelBtn")
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QPushButton("APPLY")
        apply_btn.setObjectName("ApplyBtn")
        apply_btn.clicked.connect(self.accept)
        foot.addWidget(cancel_btn)
        foot.addStretch(1)
        foot.addWidget(apply_btn)
        root.addLayout(foot)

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
            self.sh_help.setText("Touch on or near a closed shape to\nmove its lead-in and lead-out there.")
        else:
            self.sh_help.setText("Touch a closed shape to switch it\nbetween outside and inside.")

    def _style_toggle_pair(self, first: QPushButton, second: QPushButton, first_active: bool) -> None:
        first.setProperty("active", "true" if first_active else "false")
        second.setProperty("active", "false" if first_active else "true")
        for b in (first, second):
            b.style().unpolish(b)
            b.style().polish(b)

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

    def _refresh_mat_meta(self) -> None:
        data = self.mat_combo.currentData()
        if data:
            _, _, spd = data
            spd_txt = f"   Speed {int(round(spd))} mm/min" if spd > 0 else ""
            self.mat_meta.setText(f"Kerf {self._kerf_width:.2f} mm{spd_txt}")
        else:
            self.mat_meta.setText(f"Kerf {self._kerf_width:.2f} mm")

    def _on_material_changed(self, idx: int) -> None:
        data = self.mat_combo.itemData(idx)
        if not data:
            return
        mnum, mkerf, _ = data
        self._selected_mat_num = mnum
        self._kerf_width = float(mkerf)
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
            kerf_width=self._kerf_width,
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
        self.counts_lbl.setText("  ".join(parts))

    def get_settings(self) -> dict:
        return {
            "material_num": self._selected_mat_num,
            "material_name": self.mat_combo.currentText(),
            "kerf_width": self._kerf_width,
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
                parent=self.h.w,
            )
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
