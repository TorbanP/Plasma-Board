"""kerf_core.py - ArcRunner LightBurn kerf, direction, and lead-in/out filter.

Pure-Python geometry and G-code processor for LinuxCNC 2.9.10 QtPlasmaC.
Uses Shapely (GEOS) for polygon offsetting when installed, and falls back to
a built-in pure-Python miter/arc offsetter with self-intersection pruning so
the filter has zero required third-party dependencies.

Detection: a file is treated as a LightBurn export when one of the first
lines near the top is a comment that starts with the word LightBurn, for
example ";LightBurn 1.7.08". The LightBurn version number is not checked, and
";" or "(" comments and extra spacing are accepted. No extra marker is needed.
The filtered output starts with ";ArcRunner kerf and speed filter", so it is
not detected again.
"""

from __future__ import annotations

import copy
import heapq
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

try:
    import plasma_machine as _pm
except Exception:
    _pm = None

try:
    from shapely.geometry import Polygon as _ShapelyPolygon
    from shapely.geometry import MultiPolygon as _ShapelyMultiPolygon
    HAS_SHAPELY = True
except Exception:
    _ShapelyPolygon = None
    _ShapelyMultiPolygon = None
    HAS_SHAPELY = False

# Comment line near the top whose comment text starts with "LightBurn".
LIGHTBURN_HEADER_RE = re.compile(r"^\s*(?:;|\()\s*lightburn\b", re.IGNORECASE)
LIGHTBURN_HEADER_LINES = 20
# Named LightBurn layers (the ";Layer NAME" comment, i.e. the editable name in
# LightBurn's # column) that are not normal cuts. Names are matched
# case-insensitively after trimming. Any other layer name is a normal cut.
# To support a future MARK layer, add "MARK": "mark" here and handle that role.
LAYER_ROLES: Dict[str, str] = {
    "DIMPLE": "dimple",
    "MARKAIR": "mark_air",
    "MARKARGON": "mark_argon",
    "STOCK": "stock",
}
LAYER_COMMENT_RE = re.compile(r"^\s*(?:;|\()\s*layer\b[ \t:]*(.*?)\s*\)?\s*$", re.IGNORECASE)

# QtPlasmaC spotting (dimple) block, per the QtPlasmaC manual.
SPOT_MOVE = "0.000001"
CUT_FEED_WORD = "F#<_hal[plasmac.cut-feed-rate]>"


def layer_role(name: str) -> str:
    """Role for a LightBurn layer name: 'cut' unless listed in LAYER_ROLES."""
    return LAYER_ROLES.get((name or "").strip().upper(), "cut")


def is_dimple(c: "Contour") -> bool:
    return getattr(c, "role", "cut") == "dimple"


def is_mark(c: "Contour") -> bool:
    return getattr(c, "role", "cut") in ("mark_air", "mark_argon")


def mark_gas(c: "Contour") -> Optional[str]:
    r = getattr(c, "role", "cut")
    if r == "mark_air":
        return "air"
    if r == "mark_argon":
        return "argon"
    return None


def is_stock(c: "Contour") -> bool:
    return getattr(c, "role", "cut") == "stock"


def is_stock_border(c: "Contour") -> bool:
    return is_stock(c) and getattr(c, "cut_type", "") == "stock_border"


def is_stock_void(c: "Contour") -> bool:
    return is_stock(c) and getattr(c, "cut_type", "") == "stock_void"


def is_non_cut(c: "Contour") -> bool:
    return is_dimple(c) or is_mark(c) or is_stock(c)


STOCK_COMMENT_PREFIX = ";ArcRunner:stock "
STOCK_CONT_PREFIX = ";ArcRunner:stock+ "


def format_stock_comments(stocks: Sequence["Contour"], max_line_len: int = 160) -> List[str]:
    """Serialize STOCK contours as short G-code comment lines (<255 chars for LinuxCNC).

    Format:
      ;ArcRunner:stock <border|void> <closed|open> x1,y1 x2,y2 ...
      ;ArcRunner:stock+ xN,yN ...
    """
    out: List[str] = []
    for c in sorted(stocks, key=lambda x: x.orig_index):
        if len(c.points) < 2:
            continue
        kind = "void" if is_stock_void(c) else "border"
        closed_tag = "closed" if c.is_closed else "open"
        header = f"{STOCK_COMMENT_PREFIX}{kind} {closed_tag}"
        cur = header
        for pt in c.points:
            tok = f" {pt[0]:.3f},{pt[1]:.3f}"
            if len(cur) + len(tok) > max_line_len and cur != header and cur != STOCK_CONT_PREFIX.rstrip():
                out.append(cur)
                cur = STOCK_CONT_PREFIX.rstrip() + tok
            else:
                cur += tok
        if cur != header and cur != STOCK_CONT_PREFIX.rstrip():
            out.append(cur)
    return out


def parse_stock_comments(text: str) -> List[Dict[str, object]]:
    """Parse ;ArcRunner:stock / ;ArcRunner:stock+ comment lines back into polylines."""
    items: List[Dict[str, object]] = []
    cur: Optional[Dict[str, object]] = None
    for raw_line in text.splitlines():
        s = raw_line.strip()
        if s.startswith(STOCK_COMMENT_PREFIX):
            rest = s[len(STOCK_COMMENT_PREFIX):].strip().split()
            if len(rest) < 2:
                cur = None
                continue
            kind = "void" if rest[0].lower() == "void" else "border"
            closed = rest[1].lower() == "closed"
            pts: List[Point] = []
            for tok in rest[2:]:
                if "," in tok:
                    xs, ys = tok.split(",", 1)
                    try:
                        pts.append((float(xs), float(ys)))
                    except ValueError:
                        pass
            cur = {"kind": kind, "closed": closed, "points": pts}
            items.append(cur)
        elif s.startswith(STOCK_CONT_PREFIX) and cur is not None:
            pts_list = cur["points"]
            for tok in s[len(STOCK_CONT_PREFIX):].strip().split():
                if "," in tok:
                    xs, ys = tok.split(",", 1)
                    try:
                        pts_list.append((float(xs), float(ys)))
                    except ValueError:
                        pass
        elif s and not s.startswith(";"):
            # Stock comments live in the header; stop extending once G-code begins
            cur = None
    return [it for it in items if len(it["points"]) >= 2]


def marking_settings_for_material(
    material_name: str,
    gas: str = "air",
    style: str = "light",
    profile: Optional[dict] = None,
) -> Optional[dict]:
    if _pm is None:
        return None
    try:
        return _pm.marking_settings(material_name, gas=gas, style=style, profile=profile)
    except Exception:
        return None


def dimple_center(c: "Contour") -> Point:
    """Centre of the shape's bounding box."""
    x0, y0, x1, y1 = _bbox(c.points)
    return ((x0 + x1) * 0.5, (y0 + y1) * 0.5)


TOKEN_RE = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))")

Point = Tuple[float, float]


@dataclass
class Contour:
    id: int
    orig_index: int
    points: List[Point]
    is_closed: bool
    depth: int = 0
    default_type: str = "no_kerf"  # "outside" | "inside" | "no_kerf"
    cut_type: str = "no_kerf"      # effective type after user override
    has_overlap: bool = False
    too_small: bool = False
    enclosing_ids: List[int] = field(default_factory=list)
    layer: str = ""               # LightBurn layer name in effect when the shape started
    role: str = "cut"             # "cut" | role from LAYER_ROLES (e.g. "dimple")


@dataclass
class LeadMove:
    kind: str  # "none" | "line" | "arc"
    start: Point
    end: Point
    center: Optional[Point] = None  # for G3 CCW arc
    radius: float = 0.0
    length: float = 0.0
    shortened: bool = False
    preview_pts: List[Point] = field(default_factory=list)


@dataclass
class CutPlan:
    contour: Contour
    cut_order: int
    torch_path: List[Point]  # offset (or centerline for no_kerf), rotated to start at entry
    lead_in: Optional[LeadMove] = None
    lead_out: Optional[LeadMove] = None
    warnings: List[str] = field(default_factory=list)


@dataclass
class FilterResult:
    marked: bool
    kerf_width: float
    lead_in_len: float
    lead_in_style: str
    lead_out_len: float
    lead_out_style: str
    contours: List[Contour]
    plans: List[CutPlan]
    warnings: List[str]
    gcode: str
    marking_style: str = "light"
    engine: str = "shapely" if HAS_SHAPELY else "pure-python"


# ---------------------------------------------------------------------------
# Basic geometry helpers
# ---------------------------------------------------------------------------

def _dist(a: Point, b: Point) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def signed_area(pts: Sequence[Point]) -> float:
    """Signed area of a closed polygon (positive = CCW, negative = CW)."""
    n = len(pts)
    if n < 3:
        return 0.0
    a = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return 0.5 * a


def _bbox(pts: Sequence[Point]) -> Tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _bbox_overlap(b1: Tuple[float, float, float, float],
                  b2: Tuple[float, float, float, float],
                  tol: float = 1e-6) -> bool:
    return not (b1[2] + tol < b2[0] or b2[2] + tol < b1[0] or
                b1[3] + tol < b2[1] or b2[3] + tol < b1[1])


def _dedup_points(pts: Sequence[Point], closed: bool = False, eps: float = 1e-5) -> List[Point]:
    out: List[Point] = []
    for p in pts:
        if not out or _dist(out[-1], p) > eps:
            out.append(p)
    if closed and len(out) > 1 and _dist(out[0], out[-1]) <= eps:
        out.pop()
    return out


def point_in_polygon(pt: Point, poly: Sequence[Point]) -> bool:
    """Ray-casting point-in-polygon test. poly is open ring (no repeated end)."""
    x, y = pt
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _point_to_seg_dist(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 <= 1e-18:
        return _dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    proj = (a[0] + t * dx, a[1] + t * dy)
    return _dist(p, proj)


def _point_to_poly_dist(p: Point, poly: Sequence[Point], closed: bool = True) -> float:
    n = len(poly)
    if n == 0:
        return 1e9
    if n == 1:
        return _dist(p, poly[0])
    best = 1e9
    end = n if closed else n - 1
    for i in range(end):
        d = _point_to_seg_dist(p, poly[i], poly[(i + 1) % n])
        if d < best:
            best = d
    return best


def _seg_intersect(a1: Point, a2: Point, b1: Point, b2: Point,
                   eps: float = 1e-9) -> Optional[Tuple[float, float, Point]]:
    """Return (t, u, pt) if segments a1-a2 and b1-b2 intersect strictly or at endpoints."""
    dax, day = a2[0] - a1[0], a2[1] - a1[1]
    dbx, dby = b2[0] - b1[0], b2[1] - b1[1]
    denom = dax * dby - day * dbx
    if abs(denom) < 1e-12:
        return None
    rx, ry = b1[0] - a1[0], b1[1] - a1[1]
    t = (rx * dby - ry * dbx) / denom
    u = (rx * day - ry * dax) / denom
    if -eps <= t <= 1.0 + eps and -eps <= u <= 1.0 + eps:
        return (t, u, (a1[0] + t * dax, a1[1] + t * day))
    return None


def _polygons_cross(p1: Sequence[Point], p2: Sequence[Point]) -> bool:
    """True if boundaries of two closed polygons intersect/cross."""
    b1 = _bbox(p1)
    b2 = _bbox(p2)
    if not _bbox_overlap(b1, b2, tol=1e-4):
        return False
    n1, n2 = len(p1), len(p2)
    for i in range(n1):
        a1, a2 = p1[i], p1[(i + 1) % n1]
        ba = (min(a1[0], a2[0]), min(a1[1], a2[1]), max(a1[0], a2[0]), max(a1[1], a2[1]))
        if not _bbox_overlap(ba, b2, tol=1e-4):
            continue
        for j in range(n2):
            c1, c2 = p2[j], p2[(j + 1) % n2]
            if _seg_intersect(a1, a2, c1, c2, eps=1e-6) is not None:
                return True
    return False


def _segment_crosses_poly(s1: Point, s2: Point, poly: Sequence[Point],
                          closed: bool = True, skip_indices: Optional[set] = None) -> bool:
    bs = (min(s1[0], s2[0]), min(s1[1], s2[1]), max(s1[0], s2[0]), max(s1[1], s2[1]))
    bp = _bbox(poly)
    if not _bbox_overlap(bs, bp, tol=1e-4):
        return False
    n = len(poly)
    end = n if closed else n - 1
    for i in range(end):
        if skip_indices and i in skip_indices:
            continue
        if _seg_intersect(s1, s2, poly[i], poly[(i + 1) % n], eps=1e-6) is not None:
            return True
    return False


# ---------------------------------------------------------------------------
# LightBurn G-code parser
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Material thickness -> default lead-in length
# ---------------------------------------------------------------------------

MIN_LEAD_IN_MM = 5.0
INCH_MM = 25.4

_MM_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?|\.\d+)\s*mm\b", re.IGNORECASE)
# inches: 1/2", 1 1/2", 1-1/2", 0.125", 3/16 in, 1/4 inch
_IN_RE = re.compile(
    r"(?<![\d.])(?:(\d+)\s*[-\s]\s*)?(\d+)\s*/\s*(\d+)\s*(?:\"|''|in\b|inch(?:es)?\b)"
    r"|(?<![\d./])(\d+(?:\.\d+)?|\.\d+)\s*(?:\"|''|in\b|inch(?:es)?\b)",
    re.IGNORECASE,
)


def parse_material_thickness_mm(name: str) -> Optional[float]:
    """Thickness in mm from a QtPlasmaC material name, or None if not found.

    Prefers a millimetre value ("1.5mm", "2mm"); otherwise reads inches,
    including fractions ("3/16\"", "1 1/2\"", "0.125 in").
    """
    if not name:
        return None
    m = _MM_RE.search(name)
    if m:
        try:
            v = float(m.group(1))
            if v > 0:
                return v
        except ValueError:
            pass
    for m in _IN_RE.finditer(name):
        try:
            if m.group(2) is not None:
                den = float(m.group(3))
                if den == 0:
                    continue
                v = (float(m.group(1)) if m.group(1) else 0.0) + float(m.group(2)) / den
            else:
                v = float(m.group(4))
        except (TypeError, ValueError):
            continue
        if v > 0:
            return v * INCH_MM
    return None


def default_lead_in_len(material_name: str) -> float:
    """Default lead-in length: the greater of 5 mm and the material thickness."""
    t = parse_material_thickness_mm(material_name or "")
    if t is None:
        return MIN_LEAD_IN_MM
    return max(MIN_LEAD_IN_MM, round(t, 3))


KERF_OVERRIDE_MAX = 6.0  # mm, upper clamp for the CUT SETUP kerf override
KERF_OVERRIDE_STEP = 0.05  # mm


def gcode_units_inch(text: str) -> bool:
    """True when the program is in inches: the last G20/G21 before the first motion wins (default mm)."""
    inch = False
    for raw in text.splitlines():
        code = _strip_comment(raw).upper().replace(" ", "")
        if not code:
            continue
        for m in re.finditer(r"G(20|21)(?!\d)", code):
            inch = m.group(1) == "20"
        if re.search(r"[XY]", code) and re.search(r"G0?[0-3](?!\d)", code):
            break
    return inch


def has_marker(text: str) -> bool:
    """Return True if the file looks like a LightBurn export.

    Looks only near the top of the file for a comment line that starts with
    the word "LightBurn" (any version), e.g. ";LightBurn 1.7.08",
    "; lightburn 2.0.01" or "(LightBurn ...)". The name is kept for the
    existing callers in custom_filter.py and kerf_review.py.
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    for line in text.splitlines()[:LIGHTBURN_HEADER_LINES]:
        if LIGHTBURN_HEADER_RE.match(line):
            return True
    return False


def _strip_comment(line: str) -> str:
    # Remove ';' comment and '(...)' comments
    idx = line.find(";")
    if idx >= 0:
        line = line[:idx]
    line = re.sub(r"\([^)]*\)", "", line)
    return line.strip()


def _discretize_arc(start: Point, end: Point, cx: float, cy: float,
                    cw: bool, seg_len: float = 0.5) -> List[Point]:
    r = math.hypot(start[0] - cx, start[1] - cy)
    if r < 1e-6:
        return [end]
    a0 = math.atan2(start[1] - cy, start[0] - cx)
    a1 = math.atan2(end[1] - cy, end[0] - cx)
    if cw:
        da = a0 - a1
        if da <= 1e-9:
            da += 2.0 * math.pi
        steps = max(4, int(math.ceil(r * da / seg_len)))
        return [(cx + r * math.cos(a0 - da * k / steps),
                 cy + r * math.sin(a0 - da * k / steps)) for k in range(1, steps + 1)]
    else:
        da = a1 - a0
        if da <= 1e-9:
            da += 2.0 * math.pi
        steps = max(4, int(math.ceil(r * da / seg_len)))
        return [(cx + r * math.cos(a0 + da * k / steps),
                 cy + r * math.sin(a0 + da * k / steps)) for k in range(1, steps + 1)]


def parse_lightburn_gcode(text: str, close_tol: float = 0.15) -> List[Contour]:
    """Parse LightBurn G-code into cut contours split at M3/M5."""
    contours: List[Contour] = []
    x = 0.0
    y = 0.0
    motion = 0  # modal G0/G1/G2/G3
    torch_on = False
    cur_pts: List[Point] = []
    cut_idx = 0
    cur_layer = ""
    cut_layer = ""

    def finish_cut():
        nonlocal cur_pts, cut_idx
        if len(cur_pts) >= 2:
            raw = _dedup_points(cur_pts, closed=False, eps=1e-5)
            if len(raw) >= 2:
                is_closed = len(raw) >= 3 and _dist(raw[0], raw[-1]) <= close_tol
                pts = _dedup_points(raw, closed=is_closed, eps=1e-5)
                if is_closed and len(pts) < 3:
                    is_closed = False
                if len(pts) >= 2:
                    contours.append(Contour(
                        id=cut_idx,
                        orig_index=cut_idx,
                        points=pts,
                        is_closed=is_closed,
                        layer=cut_layer,
                        role=layer_role(cut_layer),
                    ))
                    cut_idx += 1
        cur_pts = []

    for raw_line in text.splitlines():
        lm = LAYER_COMMENT_RE.match(raw_line)
        if lm:
            # ";Layer NAME" appears once, before the M3 of the layer's first shape,
            # and stays in effect until the next ";Layer" comment.
            cur_layer = lm.group(1).strip()
            continue
        code = _strip_comment(raw_line)
        if not code:
            continue
        tokens = [(m.group(1).upper(), float(m.group(2))) for m in TOKEN_RE.finditer(code)]
        if not tokens:
            continue

        m_codes = [int(round(v)) for k, v in tokens if k == "M"]
        g_codes = [int(round(v)) for k, v in tokens if k == "G"]
        vals = {k: v for k, v in tokens if k in ("X", "Y", "I", "J")}

        if 5 in m_codes:
            if torch_on:
                finish_cut()
                torch_on = False
            continue

        if 3 in m_codes:
            if not torch_on:
                torch_on = True
                cur_pts = [(x, y)]
                cut_layer = cur_layer
            # Ignore duplicate M3 while torch is already on
            continue

        if 2 in m_codes or 30 in m_codes:
            if torch_on:
                finish_cut()
                torch_on = False
            break

        for g in g_codes:
            if g in (0, 1, 2, 3):
                motion = g

        if "X" in vals or "Y" in vals:
            nx = vals.get("X", x)
            ny = vals.get("Y", y)
            if torch_on and motion in (1, 2, 3):
                if motion == 1:
                    cur_pts.append((nx, ny))
                else:
                    cx = x + vals.get("I", 0.0)
                    cy = y + vals.get("J", 0.0)
                    cur_pts.extend(_discretize_arc((x, y), (nx, ny), cx, cy, cw=(motion == 2)))
            elif not torch_on:
                pass
            else:
                # G0 while torch_on shouldn't happen in LightBurn, but handle cleanly
                if len(cur_pts) >= 2:
                    finish_cut()
                cur_pts = [(nx, ny)]
            x, y = nx, ny

    if torch_on:
        finish_cut()

    return contours


# ---------------------------------------------------------------------------
# Nesting, overlap detection, and cut ordering
# ---------------------------------------------------------------------------

def shape_numbers(contours: List[Contour]) -> Dict[int, int]:
    """Display numbers for closed shapes only (1..N in file order); open no-kerf paths get none."""
    nums: Dict[int, int] = {}
    k = 0
    for c in sorted(contours, key=lambda c: c.orig_index):
        if c.is_closed and not is_non_cut(c):
            k += 1
            nums[c.id] = k
    return nums


def _classify_stock_contours(stocks: List[Contour]) -> None:
    """Classify STOCK shapes into sheet borders (outermost, even depth) and
    used/void cutouts (nested inside a border, odd depth)."""
    closed_s = [c for c in stocks if c.is_closed and len(c.points) >= 3]
    bboxes = {c.id: _bbox(c.points) for c in closed_s}
    areas = {c.id: abs(signed_area(c.points)) for c in closed_s}
    for c in stocks:
        c.depth = 0
        c.has_overlap = False
        c.too_small = False
        c.enclosing_ids = []
        if c.is_closed and len(c.points) >= 3:
            pt = c.points[0]
            for other in closed_s:
                if other.id == c.id:
                    continue
                if areas[other.id] <= areas[c.id] + 1e-6:
                    continue
                ob = bboxes[other.id]
                if not (ob[0] - 1e-6 <= pt[0] <= ob[2] + 1e-6 and
                        ob[1] - 1e-6 <= pt[1] <= ob[3] + 1e-6):
                    continue
                if point_in_polygon(pt, other.points):
                    c.enclosing_ids.append(other.id)
            c.depth = len(c.enclosing_ids)
            kind = "stock_void" if (c.depth % 2 == 1) else "stock_border"
        else:
            kind = "stock_border"
        c.default_type = kind
        c.cut_type = kind


def check_stock_bounds(contours: List[Contour], tol: float = 0.5) -> List[str]:
    """Return non-blocking warnings if any cut, mark, or dimple path falls
    outside the STOCK border(s) or crosses into a STOCK used/void area."""
    borders = [c for c in contours if is_stock_border(c) and c.is_closed and len(c.points) >= 3]
    voids = [c for c in contours if is_stock_void(c) and c.is_closed and len(c.points) >= 3]
    if not borders and not voids:
        return []

    outside_count = 0
    void_count = 0
    for c in contours:
        if is_stock(c):
            continue
        pts = [dimple_center(c)] if is_dimple(c) else list(c.points)
        if not pts:
            continue

        if borders:
            out_hit = False
            for pt in pts:
                inside_any = False
                for b in borders:
                    if point_in_polygon(pt, b.points) or _point_to_poly_dist(pt, b.points, closed=True) <= tol:
                        inside_any = True
                        break
                if not inside_any:
                    out_hit = True
                    break
            if not out_hit and len(pts) >= 2:
                # Also check if any segment crosses outside a border
                segs = list(zip(pts[:-1], pts[1:]))
                if c.is_closed and len(pts) >= 3:
                    segs.append((pts[-1], pts[0]))
                for a, bpt in segs:
                    mid = ((a[0] + bpt[0]) * 0.5, (a[1] + bpt[1]) * 0.5)
                    if not any(
                        point_in_polygon(mid, b.points) or _point_to_poly_dist(mid, b.points, closed=True) <= tol
                        for b in borders
                    ):
                        out_hit = True
                        break
            if out_hit:
                outside_count += 1

        if voids:
            v_hit = False
            for v in voids:
                vb = _bbox(v.points)
                cb = _bbox(pts)
                if not _bbox_overlap(vb, cb, tol):
                    continue
                for pt in pts:
                    if point_in_polygon(pt, v.points) and _point_to_poly_dist(pt, v.points, closed=True) > tol:
                        v_hit = True
                        break
                if not v_hit and len(pts) >= 2:
                    segs = list(zip(pts[:-1], pts[1:]))
                    if c.is_closed and len(pts) >= 3:
                        segs.append((pts[-1], pts[0]))
                    for a, bpt in segs:
                        if _segment_crosses_poly(a, bpt, v.points, closed=True):
                            v_hit = True
                            break
                if v_hit:
                    break
            if v_hit:
                void_count += 1

    warns: List[str] = []
    if outside_count:
        noun = "path" if outside_count == 1 else "paths"
        warns.append(f"Stock: {outside_count} cut/mark {noun} extend outside the stock border.")
    if void_count:
        noun = "path" if void_count == 1 else "paths"
        warns.append(f"Stock: {void_count} cut/mark {noun} cross into a used area.")
    return warns


def analyze_contours(contours: List[Contour],
                     overrides: Optional[Dict[int, str]] = None) -> List[str]:
    """Classify closed contours by nesting depth, detect overlaps, apply overrides."""
    warnings: List[str] = []
    nums = shape_numbers(contours)
    overrides = overrides or {}
    dimples = [c for c in contours if is_dimple(c)]
    for c in dimples:
        # Dimples never take part in nesting, overlap or inside/outside decisions,
        # and a saved flip override cannot change them.
        c.depth = 0
        c.has_overlap = False
        c.too_small = False
        c.enclosing_ids = []
        c.default_type = "dimple"
        c.cut_type = "dimple"
    marks = [c for c in contours if is_mark(c)]
    for c in marks:
        # Marks trace the exact drawn path and never take part in nesting,
        # overlap or inside/outside decisions; flip overrides are ignored.
        c.depth = 0
        c.has_overlap = False
        c.too_small = False
        c.enclosing_ids = []
        c.default_type = c.role
        c.cut_type = c.role
    stocks = [c for c in contours if is_stock(c)]
    if stocks:
        _classify_stock_contours(stocks)
    if dimples or marks or stocks:
        contours = [c for c in contours if not is_non_cut(c)]
    closed = [c for c in contours if c.is_closed]

    # Reset derived fields
    for c in contours:
        c.depth = 0
        c.has_overlap = False
        c.too_small = False
        c.enclosing_ids = []

    # 1. Detect crossing/overlapping outlines between closed contours
    for idx_i in range(len(closed)):
        ci = closed[idx_i]
        for idx_j in range(idx_i + 1, len(closed)):
            cj = closed[idx_j]
            if _polygons_cross(ci.points, cj.points):
                ci.has_overlap = True
                cj.has_overlap = True
                warnings.append(
                    f"Overlapping outlines: shape #{nums.get(ci.id, ci.id + 1)} and shape #{nums.get(cj.id, cj.id + 1)} cross each other — review manually."
                )

    # 2. Nesting depth and enclosing relationships
    bboxes = {c.id: _bbox(c.points) for c in closed}
    areas = {c.id: abs(signed_area(c.points)) for c in closed}

    for c in contours:
        sample_pt = c.points[0]
        if c.is_closed and len(c.points) >= 3:
            # Use first vertex (non-overlapping contours won't touch boundary)
            sample_pt = c.points[0]
        for other in closed:
            if other.id == c.id:
                continue
            if c.is_closed and (c.has_overlap and other.has_overlap) and _polygons_cross(c.points, other.points):
                continue
            if c.is_closed and areas[other.id] <= areas[c.id] + 1e-6:
                continue
            ob = bboxes[other.id]
            if not (ob[0] - 1e-6 <= sample_pt[0] <= ob[2] + 1e-6 and
                    ob[1] - 1e-6 <= sample_pt[1] <= ob[3] + 1e-6):
                continue
            if point_in_polygon(sample_pt, other.points):
                c.enclosing_ids.append(other.id)

        if c.is_closed:
            c.depth = len(c.enclosing_ids)
            c.default_type = "outside" if (c.depth % 2 == 0) else "inside"
            ov = overrides.get(c.id)
            if ov in ("outside", "inside"):
                c.cut_type = ov
            else:
                c.cut_type = c.default_type
        else:
            c.depth = len(c.enclosing_ids)
            c.default_type = "no_kerf"
            c.cut_type = "no_kerf"

    return warnings


def order_contours(contours: List[Contour]) -> List[Contour]:
    """Preserve LightBurn cut order unless an inner cut would come after its enclosing cut."""
    by_id = {c.id: c for c in contours}
    indeg: Dict[int, int] = {c.id: 0 for c in contours}
    adj: Dict[int, List[int]] = {c.id: [] for c in contours}

    # Edge: inner -> enclosing (inner must be cut before enclosing)
    for c in contours:
        for enc_id in c.enclosing_ids:
            if enc_id in by_id and enc_id != c.id:
                adj[c.id].append(enc_id)
                indeg[enc_id] += 1

    heap: List[Tuple[int, int]] = [
        (c.orig_index, c.id) for c in contours if indeg[c.id] == 0
    ]
    heapq.heapify(heap)
    ordered: List[Contour] = []

    while heap:
        _, cid = heapq.heappop(heap)
        ordered.append(by_id[cid])
        for nxt in adj[cid]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                heapq.heappush(heap, (by_id[nxt].orig_index, nxt))

    # Fallback if a cycle ever occurred (e.g. pathological overlap)
    if len(ordered) < len(contours):
        seen = {c.id for c in ordered}
        for c in sorted(contours, key=lambda x: x.orig_index):
            if c.id not in seen:
                ordered.append(c)

    return ordered


# ---------------------------------------------------------------------------
# Geometric polygon offsetting (Shapely when available, pure-Python fallback)
# ---------------------------------------------------------------------------

def _line_intersection(p1: Point, p2: Point, p3: Point, p4: Point) -> Optional[Point]:
    d1x, d1y = p2[0] - p1[0], p2[1] - p1[1]
    d2x, d2y = p4[0] - p3[0], p4[1] - p3[1]
    denom = d1x * d2y - d1y * d2x
    if abs(denom) < 1e-12:
        return None
    t = ((p3[0] - p1[0]) * d2y - (p3[1] - p1[1]) * d2x) / denom
    return (p1[0] + t * d1x, p1[1] + t * d1y)


def _prune_self_intersections(ring: List[Point], orig_ccw: List[Point], dist: float) -> Optional[List[Point]]:
    """Remove bowtie/self-intersection loops from a raw offset ring."""
    n = len(ring)
    if n < 3:
        return None

    # Find all non-adjacent segment intersections
    splits: Dict[int, List[Tuple[float, Point, int]]] = {i: [] for i in range(n)}
    intersections: List[Tuple[int, float, int, float, Point]] = []
    for i in range(n):
        a1, a2 = ring[i], ring[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            b1, b2 = ring[j], ring[(j + 1) % n]
            hit = _seg_intersect(a1, a2, b1, b2, eps=1e-7)
            if hit is not None:
                t, u, pt = hit
                if 1e-6 < t < 1.0 - 1e-6 or 1e-6 < u < 1.0 - 1e-6:
                    intersections.append((i, t, j, u, pt))

    if not intersections:
        # Check orientation and distance validity
        if signed_area(ring) <= 1e-4:
            return None
        if dist < 0:
            # Verify vertices are inside original polygon
            inside_count = sum(1 for p in ring if point_in_polygon(p, orig_ccw))
            if inside_count < max(3, int(len(ring) * 0.7)):
                return None
        return ring

    # Iteratively clip the smallest self-intersecting loop (valid for standard plasma contours)
    cur = list(ring)
    for _ in range(min(64, len(intersections) * 2 + 8)):
        m = len(cur)
        if m < 3:
            return None
        found = None
        for i in range(m):
            a1, a2 = cur[i], cur[(i + 1) % m]
            for j in range(i + 2, m):
                if i == 0 and j == m - 1:
                    continue
                b1, b2 = cur[j], cur[(j + 1) % m]
                hit = _seg_intersect(a1, a2, b1, b2, eps=1e-7)
                if hit is not None:
                    t, u, pt = hit
                    if (1e-6 < t < 1.0 - 1e-6) or (1e-6 < u < 1.0 - 1e-6):
                        found = (i, j, pt)
                        break
            if found is not None:
                break
        if found is None:
            break
        i, j, pt = found
        # Two candidate sub-loops: [pt, cur[i+1..j]] and [pt, cur[j+1..m-1], cur[0..i]]
        loop_a = _dedup_points([pt] + cur[i + 1: j + 1], closed=True, eps=1e-5)
        loop_b = _dedup_points([pt] + cur[j + 1:] + cur[: i + 1], closed=True, eps=1e-5)
        area_a = signed_area(loop_a) if len(loop_a) >= 3 else -1e9
        area_b = signed_area(loop_b) if len(loop_b) >= 3 else -1e9
        if area_a <= 1e-4 and area_b <= 1e-4:
            return None
        cur = loop_a if area_a >= area_b else loop_b

    if len(cur) < 3 or signed_area(cur) <= 1e-4:
        return None
    if dist < 0:
        # Check minimum distance to original contour on sampled points
        min_req = abs(dist) * 0.65
        bad = sum(1 for p in cur if _point_to_poly_dist(p, orig_ccw, closed=True) < min_req)
        if bad > len(cur) * 0.5:
            return None
    return cur


def _offset_pure_python(pts: Sequence[Point], dist: float) -> Optional[List[Point]]:
    """Pure-Python geometric offset for a closed polygon. dist > 0 outward, dist < 0 inward."""
    ring = _dedup_points(pts, closed=True, eps=1e-5)
    if len(ring) < 3:
        return None
    # Normalize to CCW so outward normal of edge (a -> b) is (dy/L, -dx/L)
    if signed_area(ring) < 0:
        ring = list(reversed(ring))
    if abs(dist) < 1e-9:
        return ring

    # Quick collapse check for inward offset
    if dist < 0:
        bx0, by0, bx1, by1 = _bbox(ring)
        if min(bx1 - bx0, by1 - by0) <= 2.0 * abs(dist) * 1.02:
            return None

    n = len(ring)
    shifted: List[Tuple[Point, Point, Point]] = []  # (p1_s, p2_s, normal)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L < 1e-9:
            continue
        nx, ny = dy / L, -dx / L  # outward normal for CCW
        shifted.append(((a[0] + nx * dist, a[1] + ny * dist),
                        (b[0] + nx * dist, b[1] + ny * dist),
                        (nx, ny)))

    m = len(shifted)
    if m < 3:
        return None

    out: List[Point] = []
    miter_limit = 1.45 * abs(dist)
    for i in range(m):
        p1, p2, n1 = shifted[(i - 1) % m]
        p3, p4, n2 = shifted[i]
        corner = ring[i] if m == n else (
            (p2[0] - n1[0] * dist + p3[0] - n2[0] * dist) * 0.5,
            (p2[1] - n1[1] * dist + p3[1] - n2[1] * dist) * 0.5,
        )
        cross = n1[0] * n2[1] - n1[1] * n2[0]
        # Convex corner relative to offset direction:
        is_convex_out = (dist > 0 and cross > 1e-6) or (dist < 0 and cross < -1e-6)
        ix = _line_intersection(p1, p2, p3, p4)
        if ix is not None and (not is_convex_out or _dist(corner, ix) <= miter_limit):
            out.append(ix)
        elif is_convex_out:
            # Round arc join around corner vertex
            a0 = math.atan2(p2[1] - corner[1], p2[0] - corner[0])
            a1 = math.atan2(p3[1] - corner[1], p3[0] - corner[0])
            if dist > 0:
                da = a1 - a0
                while da <= -math.pi:
                    da += 2.0 * math.pi
                while da > math.pi:
                    da -= 2.0 * math.pi
            else:
                da = a1 - a0
                while da <= -math.pi:
                    da += 2.0 * math.pi
                while da > math.pi:
                    da -= 2.0 * math.pi
            steps = max(2, int(math.ceil(abs(da) / (math.pi / 12.0))))
            r = abs(dist)
            for k in range(steps + 1):
                ang = a0 + da * k / steps
                out.append((corner[0] + r * math.cos(ang), corner[1] + r * math.sin(ang)))
        else:
            out.append(p2)
            out.append(p3)

    out = _dedup_points(out, closed=True, eps=1e-5)
    return _prune_self_intersections(out, ring, dist)


def offset_polygon(pts: Sequence[Point], dist: float) -> Optional[List[Point]]:
    """Offset a closed polygon by dist (+ outward, - inward). Returns open ring or None if collapsed."""
    if len(pts) < 3:
        return None
    if abs(dist) < 1e-9:
        return _dedup_points(pts, closed=True, eps=1e-5)

    if HAS_SHAPELY:
        poly = _ShapelyPolygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
        buf = poly.buffer(dist, join_style=1, quad_segs=16)
        if buf.is_empty:
            return None
        if isinstance(buf, _ShapelyMultiPolygon):
            buf = max(buf.geoms, key=lambda g: g.area)
        if buf.area < 1e-3:
            return None
        coords = list(buf.exterior.coords)
        return _dedup_points([(float(x), float(y)) for x, y in coords], closed=True, eps=1e-5)

    return _offset_pure_python(pts, dist)


def enforce_direction(pts: List[Point], cut_type: str) -> List[Point]:
    """Outside -> CW (area < 0), Inside -> CCW (area > 0), no_kerf -> unchanged."""
    if cut_type == "no_kerf" or len(pts) < 3:
        return list(pts)
    area = signed_area(pts)
    if cut_type == "outside" and area > 0:
        return list(reversed(pts))
    if cut_type == "inside" and area < 0:
        return list(reversed(pts))
    return list(pts)


# ---------------------------------------------------------------------------
# Lead-in and Lead-out placement
# ---------------------------------------------------------------------------

def _arc_points(center: Point, radius: float, start: Point, end: Point, steps: int = 16) -> List[Point]:
    """CCW arc sample points from start to end around center."""
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    a1 = math.atan2(end[1] - center[1], end[0] - center[0])
    da = a1 - a0
    while da <= 1e-9:
        da += 2.0 * math.pi
    return [
        (center[0] + radius * math.cos(a0 + da * k / steps),
         center[1] + radius * math.sin(a0 + da * k / steps))
        for k in range(steps + 1)
    ]


def _build_lead_in(entry: Point, tangent: Point, normal: Point,
                   length: float, style: str, shortened: bool = False) -> LeadMove:
    tx, ty = tangent
    nx, ny = normal
    if length <= 1e-6:
        return LeadMove(kind="none", start=entry, end=entry, length=0.0, preview_pts=[entry])
    if style == "arc":
        r = length / (0.5 * math.pi)
        cx = entry[0] + nx * r
        cy = entry[1] + ny * r
        sx = cx - tx * r
        sy = cy - ty * r
        pts = _arc_points((cx, cy), r, (sx, sy), entry, steps=14)
        return LeadMove(
            kind="arc", start=(sx, sy), end=entry,
            center=(cx, cy), radius=r, length=length,
            shortened=shortened, preview_pts=pts,
        )
    else:
        # 45-degree straight line from scrap side
        c = math.cos(math.pi / 4.0)
        sx = entry[0] + (nx - tx) * (length * c)
        sy = entry[1] + (ny - ty) * (length * c)
        return LeadMove(
            kind="line", start=(sx, sy), end=entry,
            length=length, shortened=shortened, preview_pts=[(sx, sy), entry],
        )


def _build_lead_out(exit_pt: Point, tangent: Point, normal: Point,
                    length: float, style: str, shortened: bool = False) -> LeadMove:
    tx, ty = tangent
    nx, ny = normal
    if length <= 1e-6:
        return LeadMove(kind="none", start=exit_pt, end=exit_pt, length=0.0, preview_pts=[exit_pt])
    if style == "arc":
        r = length / (0.5 * math.pi)
        cx = exit_pt[0] + nx * r
        cy = exit_pt[1] + ny * r
        ex = cx + tx * r
        ey = cy + ty * r
        pts = _arc_points((cx, cy), r, exit_pt, (ex, ey), steps=14)
        return LeadMove(
            kind="arc", start=exit_pt, end=(ex, ey),
            center=(cx, cy), radius=r, length=length,
            shortened=shortened, preview_pts=pts,
        )
    else:
        c = math.cos(math.pi / 4.0)
        ex = exit_pt[0] + (nx + tx) * (length * c)
        ey = exit_pt[1] + (ny + ty) * (length * c)
        return LeadMove(
            kind="line", start=exit_pt, end=(ex, ey),
            length=length, shortened=shortened, preview_pts=[exit_pt, (ex, ey)],
        )


def _sample_candidates(path: List[Point], max_candidates: int = 48):
    """Return list of (seg_idx, frac, point, tangent, normal, straightness)."""
    n = len(path)
    seg_lens = [_dist(path[i], path[(i + 1) % n]) for i in range(n)]
    perim = sum(seg_lens)
    if perim < 1e-6:
        return []

    tangents: List[Point] = []
    for i in range(n):
        a, b = path[i], path[(i + 1) % n]
        L = seg_lens[i] or 1.0
        tangents.append(((b[0] - a[0]) / L, (b[1] - a[1]) / L))

    cands = []
    # Always include midpoint of every long straight edge (e.g. hexagon/rectangle sides)
    long_thresh = max(3.0, perim / 24.0)
    for i in range(n):
        if seg_lens[i] >= long_thresh:
            a, b = path[i], path[(i + 1) % n]
            tx, ty = tangents[i]
            nx, ny = -ty, tx  # scrap side is ALWAYS left of travel (CW outside, CCW inside)
            mid = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
            cands.append((i, 0.5, mid, (tx, ty), (nx, ny), 1.0))

    # Also sample uniformly around the perimeter
    step = perim / max(24, min(max_candidates, n))
    acc = 0.0
    next_s = 0.0
    for i in range(n):
        L = seg_lens[i]
        a, b = path[i], path[(i + 1) % n]
        tx, ty = tangents[i]
        nx, ny = -ty, tx
        t_prev = tangents[(i - 1) % n]
        t_next = tangents[(i + 1) % n]
        dot_prev = tx * t_prev[0] + ty * t_prev[1]
        dot_next = tx * t_next[0] + ty * t_next[1]
        while next_s <= acc + L + 1e-9 and len(cands) < max_candidates + 24:
            f = max(0.0, min(1.0, (next_s - acc) / (L or 1.0)))
            pt = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
            edge_bonus = min(1.0, L / 12.0) * (1.0 - abs(f - 0.5) * 1.4)
            curve_smooth = max(0.0, min(dot_prev, dot_next))
            straightness = max(edge_bonus, curve_smooth * 0.85)
            cands.append((i, f, pt, (tx, ty), (nx, ny), straightness))
            next_s += step
        acc += L

    return cands


# ---------------------------------------------------------------------------
# Fast polyline index for lead clearance (simplified geometry + segment bboxes)
# ---------------------------------------------------------------------------

class _PolyIndex:
    """Polyline with cached segment bounding boxes for fast distance/crossing tests."""
    __slots__ = ("pts", "closed", "bbox", "segs", "cum", "total")

    def __init__(self, pts: Sequence[Point], closed: bool):
        pts = list(pts)
        if closed and len(pts) > 1 and _dist(pts[0], pts[-1]) < 1e-9:
            pts = pts[:-1]
        self.pts = pts
        self.closed = closed
        n = len(pts)
        self.bbox = _bbox(pts) if pts else (0.0, 0.0, 0.0, 0.0)
        segs = []
        cum = [0.0]
        end = n if closed else n - 1
        for i in range(max(0, end)):
            a = pts[i]
            b = pts[(i + 1) % n]
            segs.append((a[0], a[1], b[0], b[1],
                         min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))
            cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        self.segs = segs
        self.cum = cum  # arc length at the start of each segment
        self.total = cum[-1] if cum else 0.0


def _simplify_for_clearance(pts: Sequence[Point], closed: bool, tol: float = 0.15) -> List[Point]:
    """Drop points that lie within tol of the chord between kept neighbours (corners kept)."""
    n = len(pts)
    if n <= 6:
        return list(pts)
    keep = [True] * n
    # iterative local removal: remove a point if it is within tol of the line
    # between its kept neighbours and the span stays short
    changed = True
    while changed:
        changed = False
        idx = [i for i in range(n) if keep[i]]
        m = len(idx)
        if m <= 4:
            break
        rng = range(m) if closed else range(1, m - 1)
        skip_next = False
        for k in rng:
            if skip_next:
                skip_next = False
                continue
            i = idx[k]
            a = pts[idx[(k - 1) % m]]
            b = pts[idx[(k + 1) % m]]
            if _dist(a, b) > 25.0:
                continue
            if _point_to_seg_dist(pts[i], a, b) <= tol:
                keep[i] = False
                changed = True
                skip_next = True
    return [pts[i] for i in range(n) if keep[i]]


def _bbox_pt_dist(p: Point, b) -> float:
    dx = b[0] - p[0] if p[0] < b[0] else (p[0] - b[2] if p[0] > b[2] else 0.0)
    dy = b[1] - p[1] if p[1] < b[1] else (p[1] - b[3] if p[1] > b[3] else 0.0)
    return math.hypot(dx, dy)


def _bbox_box_dist(a, b) -> float:
    dx = b[0] - a[2] if a[2] < b[0] else (a[0] - b[2] if b[2] < a[0] else 0.0)
    dy = b[1] - a[3] if a[3] < b[1] else (a[1] - b[3] if b[3] < a[1] else 0.0)
    return math.hypot(dx, dy)


def _seg_pt_dist(px: float, py: float, s) -> float:
    ax, ay, bx, by = s[0], s[1], s[2], s[3]
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 1e-18:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / l2
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _idx_point_dist(p: Point, idx: _PolyIndex, skip=None, best: float = 1e9) -> float:
    """Distance from p to the polyline; skip is a set of segment indices to ignore."""
    if not idx.segs:
        return best
    if skip is None and _bbox_pt_dist(p, idx.bbox) >= best:
        return best
    px, py = p
    for i, s in enumerate(idx.segs):
        if skip is not None and i in skip:
            continue
        dx = s[4] - px if px < s[4] else (px - s[6] if px > s[6] else 0.0)
        if dx >= best:
            continue
        dy = s[5] - py if py < s[5] else (py - s[7] if py > s[7] else 0.0)
        if dy >= best or dx * dx + dy * dy >= best * best:
            continue
        d = _seg_pt_dist(px, py, s)
        if d < best:
            best = d
    return best


def _orient(ax, ay, bx, by, cx, cy) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _segs_cross(p1: Point, p2: Point, s) -> bool:
    ax, ay = p1
    bx, by = p2
    cx, cy, dx_, dy_ = s[0], s[1], s[2], s[3]
    d1 = _orient(cx, cy, dx_, dy_, ax, ay)
    d2 = _orient(cx, cy, dx_, dy_, bx, by)
    d3 = _orient(ax, ay, bx, by, cx, cy)
    d4 = _orient(ax, ay, bx, by, dx_, dy_)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 != 0 and d2 != 0 and d3 != 0 and d4 != 0:
        return True
    # Touching / collinear cases: treat as crossing if an endpoint lies on the other segment
    eps = 1e-7
    if abs(d1) <= eps and _seg_pt_dist(ax, ay, s) <= eps:
        return True
    if abs(d2) <= eps and _seg_pt_dist(bx, by, s) <= eps:
        return True
    s1 = (ax, ay, bx, by)
    if abs(d3) <= eps and _seg_pt_dist(cx, cy, s1) <= eps:
        return True
    if abs(d4) <= eps and _seg_pt_dist(dx_, dy_, s1) <= eps:
        return True
    return False


def _idx_seg_crosses(a: Point, b: Point, idx: _PolyIndex, skip=None) -> bool:
    sb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
    if not _bbox_overlap(sb, idx.bbox, tol=1e-4):
        return False
    for i, s in enumerate(idx.segs):
        if skip is not None and i in skip:
            continue
        if sb[2] + 1e-4 < s[4] or s[6] + 1e-4 < sb[0] or sb[3] + 1e-4 < s[5] or s[7] + 1e-4 < sb[1]:
            continue
        if _segs_cross(a, b, s):
            return True
    return False


def _idx_seg_dist_below(a: Point, b: Point, idx: _PolyIndex, limit: float, skip=None) -> bool:
    """True if segment a-b comes within limit of the polyline (excluding skipped segments)."""
    sb = (min(a[0], b[0]) - limit, min(a[1], b[1]) - limit, max(a[0], b[0]) + limit, max(a[1], b[1]) + limit)
    if not _bbox_overlap(sb, idx.bbox, tol=0.0):
        return False
    for i, s in enumerate(idx.segs):
        if skip is not None and i in skip:
            continue
        if sb[2] < s[4] or s[6] < sb[0] or sb[3] < s[5] or s[7] < sb[1]:
            continue
        if _segs_cross(a, b, s):
            return True
        d = min(_seg_pt_dist(a[0], a[1], s), _seg_pt_dist(b[0], b[1], s),
                _seg_pt_dist(s[0], s[1], (a[0], a[1], b[0], b[1])),
                _seg_pt_dist(s[2], s[3], (a[0], a[1], b[0], b[1])))
        if d < limit:
            return True
    return False


def _neighborhood(idx: _PolyIndex, entry: Point, radius: float) -> set:
    """Segments of the shape's own contour within `radius` arc length of the entry point."""
    segs = idx.segs
    if not segs:
        return set()
    best_i, best_d, best_t = 0, 1e18, 0.0
    for i, s in enumerate(segs):
        d = _seg_pt_dist(entry[0], entry[1], s)
        if d < best_d:
            best_d, best_i = d, i
    s = segs[best_i]
    dx, dy = s[2] - s[0], s[3] - s[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 <= 1e-18 else max(0.0, min(1.0, ((entry[0] - s[0]) * dx + (entry[1] - s[1]) * dy) / l2))
    s_entry = idx.cum[best_i] + t * math.sqrt(l2)
    n = len(segs)
    out = set()
    for i, s in enumerate(segs):
        s0, s1 = idx.cum[i], idx.cum[i + 1]
        # arc-length gap between [s0, s1] and s_entry
        if s_entry < s0:
            gap = s0 - s_entry
        elif s_entry > s1:
            gap = s_entry - s1
        else:
            gap = 0.0
        if idx.closed:
            gap = min(gap, idx.total - gap) if gap > 0 else 0.0
            # also consider wrap when entry is near one end and segment near the other
            if s_entry < s0:
                gap = min(gap, s_entry + idx.total - s1)
            elif s_entry > s1:
                gap = min(gap, s0 + idx.total - s_entry)
        if gap <= radius:
            out.add(i)
    return out


def _lead_clearance(lead: LeadMove, own: _PolyIndex, cut_type: str,
                    others: List[_PolyIndex],
                    own_path: Optional[List[Point]] = None) -> Tuple[bool, float]:
    """Check a lead-in/out. Returns (valid, clearance_from_other_contours).

    The score is the distance from the lead (pierce point and along the lead) to
    OTHER contours, so the roomiest scrap wins. The shape's own contour is only
    used to reject leads that cross it or run cramped against it (concave
    notches), ignoring the stretch of contour around the entry point.
    """
    if lead.kind == "none":
        return (True, 1e9)
    pierce = lead.start
    ring = own_path if own_path is not None else own.pts
    in_own = point_in_polygon(pierce, ring)
    if cut_type == "outside" and in_own:
        return (False, 0.0)
    if cut_type == "inside" and not in_own:
        return (False, 0.0)

    entry = lead.end
    nb = _neighborhood(own, entry, radius=max(2.0, 1.25 * lead.length))

    pts = lead.preview_pts
    m = len(pts)
    for k in range(m - 1):
        a, b = pts[k], pts[k + 1]
        if k == m - 2:
            # pull back slightly from the entry so touching the contour doesn't count
            b = (a[0] + (b[0] - a[0]) * 0.95, a[1] + (b[1] - a[1]) * 0.95)
        if _idx_seg_crosses(a, b, own, skip=nb):
            return (False, 0.0)
        for op in others:
            if _idx_seg_crosses(a, b, op):
                return (False, 0.0)

    # Cramped check against own contour away from the entry neighborhood
    cramped = min(1.0, 0.3 * lead.length)
    if cramped > 0:
        for k in range(m - 1):
            a, b = pts[k], pts[k + 1]
            if k == m - 2:
                b = (a[0] + (b[0] - a[0]) * 0.9, a[1] + (b[1] - a[1]) * 0.9)
            if _idx_seg_dist_below(a, b, own, cramped, skip=nb):
                return (False, 0.0)

    # Clearance from other contours: pierce point plus samples along the lead
    check_pts = [pierce]
    if m >= 3:
        check_pts.append(pts[m // 2])
        check_pts.append(pts[m // 4])
    other_d = 1e9
    for cp in check_pts:
        for op in others:
            other_d = _idx_point_dist(cp, op, best=other_d)
    return (True, other_d)


def _rotate_path_to_entry(path: List[Point], seg_idx: int, frac: float, entry: Point) -> List[Point]:
    """Return closed-loop vertex list [entry, ..., entry] starting and ending at entry."""
    n = len(path)
    pts: List[Point] = [entry]
    start_v = (seg_idx + 1) % n
    for k in range(n):
        p = path[(start_v + k) % n]
        if _dist(pts[-1], p) > 1e-5:
            pts.append(p)
    if _dist(pts[-1], entry) > 1e-5:
        pts.append(entry)
    return pts


def _corner_turn(path: List[Point], seg_idx: int, entry: Point, reach: float) -> float:
    """Total absolute turning (radians) of the contour within `reach` mm of entry."""
    n = len(path)
    total = 0.0
    for direction in (1, -1):
        i = seg_idx
        pos = entry
        walked = 0.0
        for _ in range(n):
            a, b = path[i], path[(i + 1) % n]
            nxt = b if direction == 1 else a
            walked += _dist(pos, nxt)
            if walked > reach:
                break
            j = (i + direction) % n
            c, d = path[j], path[(j + 1) % n]
            h1 = math.atan2(b[1] - a[1], b[0] - a[0])
            h2 = math.atan2(d[1] - c[1], d[0] - c[0])
            total += abs((h2 - h1 + math.pi) % (2 * math.pi) - math.pi)
            pos = nxt
            i = j
    return total


def nearest_point_on_path(path: List[Point], pt: Point) -> Tuple[int, float, Point]:
    """Nearest point on a closed polyline: (segment index, fraction, point)."""
    n = len(path)
    best = (0, 0.0, path[0])
    best_d = float("inf")
    for i in range(n):
        a = path[i]
        b = path[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        l2 = dx * dx + dy * dy
        if l2 <= 1e-18:
            continue
        f = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / l2))
        q = (a[0] + f * dx, a[1] + f * dy)
        d = _dist(pt, q)
        if d < best_d:
            best_d = d
            best = (i, f, q)
    return best


def _place_leads_at(path: List[Point], cut_type: str,
                    other_polys: List[Tuple[List[Point], bool]],
                    lead_in_len: float, lead_in_style: str,
                    lead_out_len: float, lead_out_style: str,
                    entry_pt: Point) -> Tuple[List[Point], LeadMove, LeadMove]:
    """Manual placement: entry at the point of the torch path nearest entry_pt.

    The entry stays where the operator put it; the leads are only shortened
    (never moved) when they do not fit on the scrap side.
    """
    n = len(path)
    seg_idx, frac, entry = nearest_point_on_path(path, entry_pt)
    a = path[seg_idx]
    b = path[(seg_idx + 1) % n]
    L = _dist(a, b)
    if L <= 1e-9:
        tx, ty = 1.0, 0.0
    else:
        tx, ty = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    tang = (tx, ty)
    norm = (-ty, tx)  # left of travel = scrap side (same convention as _sample_candidates)

    own = _PolyIndex(_simplify_for_clearance(path, True), True)
    others = [_PolyIndex(_simplify_for_clearance(op, oc), oc) for op, oc in other_polys if len(op) >= 2]

    li = LeadMove(kind="none", start=entry, end=entry, length=0.0,
                  shortened=lead_in_len > 1e-6, preview_pts=[entry])
    if lead_in_len > 1e-6:
        for sc in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1):
            Ln = lead_in_len * sc
            if sc < 1.0 and Ln < 0.5:
                break
            cand = _build_lead_in(entry, tang, norm, Ln, lead_in_style, shortened=(sc < 1.0))
            ok, _ = _lead_clearance(cand, own, cut_type, others, own_path=path)
            if ok:
                li = cand
                break

    lo = LeadMove(kind="none", start=entry, end=entry, length=0.0, preview_pts=[entry])
    if lead_out_len > 1e-6:
        for sc in (1.0, 0.8, 0.6, 0.4, 0.2):
            Ln = lead_out_len * sc
            if sc < 1.0 and Ln < 0.5:
                break
            cand = _build_lead_out(entry, tang, norm, Ln, lead_out_style, shortened=(sc < 1.0))
            check = LeadMove(kind=cand.kind, start=cand.end, end=cand.start,
                             center=cand.center, radius=cand.radius, length=cand.length,
                             preview_pts=list(reversed(cand.preview_pts)))
            ok, _ = _lead_clearance(check, own, cut_type, others, own_path=path)
            if ok:
                lo = cand
                break

    rotated = _rotate_path_to_entry(path, seg_idx, frac, entry)
    return rotated, li, lo


def place_leads(path: List[Point], cut_type: str, other_polys: List[Tuple[List[Point], bool]],
                lead_in_len: float, lead_in_style: str,
                lead_out_len: float, lead_out_style: str,
                entry_pt: Optional[Point] = None) -> Tuple[List[Point], LeadMove, LeadMove]:
    if entry_pt is not None and len(path) >= 2:
        return _place_leads_at(path, cut_type, other_polys, lead_in_len, lead_in_style,
                               lead_out_len, lead_out_style, entry_pt)
    """Pick optimal entry point on path, shorten lead-in/out if needed, and rotate path."""
    cands = _sample_candidates(path)
    if not cands:
        closed_pts = list(path) + ([path[0]] if path else [])
        none_m = LeadMove(kind="none", start=path[0], end=path[0], preview_pts=[path[0]])
        return closed_pts, none_m, none_m

    own = _PolyIndex(_simplify_for_clearance(path, True), True)
    others = [_PolyIndex(_simplify_for_clearance(op, oc), oc) for op, oc in other_polys if len(op) >= 2]

    # Try full lead-in length first, then progressively shorter scales if tight
    scales = [1.0, 0.75, 0.55, 0.35, 0.2] if lead_in_len > 1e-6 else [0.0]
    best_choice = None

    for sc in scales:
        L = lead_in_len * sc
        if sc < 1.0 and L < 1.0:
            continue
        best_score = -1e18
        best_cand = None
        for seg_idx, frac, entry, tang, norm, straight in cands:
            li = _build_lead_in(entry, tang, norm, L, lead_in_style, shortened=(sc < 1.0))
            valid, clr = _lead_clearance(li, own, cut_type, others, own_path=path)
            if not valid:
                continue
            # Roomiest scrap wins (no cap); modest bonus for straight stretches
            score = clr + 1.5 * straight
            # Avoid starting a cut right on a sharp corner
            if _corner_turn(path, seg_idx, entry, max(4.0, 2.0 * L)) > 0.9:
                score -= 1000.0
            if score > best_score:
                best_score = score
                best_cand = (seg_idx, frac, entry, tang, norm, li)
        if best_cand is not None:
            best_choice = best_cand
            break

    if best_choice is None:
        # No lead-in fits; pick straightest point with zero lead-in
        seg_idx, frac, entry, tang, norm, _ = max(cands, key=lambda c: c[5])
        li = LeadMove(kind="none", start=entry, end=entry, length=0.0,
                      shortened=(lead_in_len > 0), preview_pts=[entry])
    else:
        seg_idx, frac, entry, tang, norm, li = best_choice

    # Build lead-out at same entry/exit point if requested
    lo = LeadMove(kind="none", start=entry, end=entry, length=0.0, preview_pts=[entry])
    if lead_out_len > 1e-6:
        for sc in (1.0, 0.65, 0.35):
            L = lead_out_len * sc
            if sc < 1.0 and L < 0.5:
                continue
            cand_lo = _build_lead_out(entry, tang, norm, L, lead_out_style, shortened=(sc < 1.0))
            check_lo = LeadMove(
                kind=cand_lo.kind, start=cand_lo.end, end=cand_lo.start,
                center=cand_lo.center, radius=cand_lo.radius, length=cand_lo.length,
                preview_pts=list(reversed(cand_lo.preview_pts)),
            )
            valid, _ = _lead_clearance(check_lo, own, cut_type, others, own_path=path)
            if valid:
                lo = cand_lo
                break

    rotated = _rotate_path_to_entry(path, seg_idx, frac, entry)
    return rotated, li, lo


# ---------------------------------------------------------------------------
# G-code generation
# ---------------------------------------------------------------------------

def _fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _emit_lead_gcode(lines: List[str], lead: LeadMove, with_feed: bool) -> None:
    if lead.kind == "none":
        return
    feed = " F#<_hal[plasmac.cut-feed-rate]>" if with_feed else ""
    if lead.kind == "line":
        lines.append(f"G1 X{_fmt(lead.end[0])} Y{_fmt(lead.end[1])}{feed}")
    elif lead.kind == "arc" and lead.center is not None:
        # Check LinuxCNC G3 arc radius tolerance; fall back to G1 polyline if tiny
        sx, sy = round(lead.start[0], 4), round(lead.start[1], 4)
        ex, ey = round(lead.end[0], 4), round(lead.end[1], 4)
        cx, cy = round(lead.center[0], 4), round(lead.center[1], 4)
        i_off = round(cx - sx, 4)
        j_off = round(cy - sy, 4)
        r1 = math.hypot(i_off, j_off)
        r2 = math.hypot(ex - (sx + i_off), ey - (sy + j_off))
        if r1 >= 0.25 and abs(r1 - r2) <= 0.002:
            lines.append(
                f"G3 X{_fmt(ex)} Y{_fmt(ey)} I{_fmt(i_off)} J{_fmt(j_off)}{feed}"
            )
        else:
            first = True
            for pt in lead.preview_pts[1:]:
                f_str = feed if first else ""
                lines.append(f"G1 X{_fmt(pt[0])} Y{_fmt(pt[1])}{f_str}")
                first = False


def _dimple_phase_key(material_name: str, machine_profile: Optional[dict] = None) -> Tuple[str, str, str, int]:
    if _pm is not None:
        try:
            ds = _pm.dimple_settings(material_name, profile=machine_profile)
            if ds:
                return (ds["set_id"], ds["mode"], ds["gas"], int(ds["amps"]))
        except Exception:
            pass
    return ("marking", "Gouge / Marking", "air", 10)


def _fmt_mat_val(v: float) -> str:
    s = f"{float(v):.3f}".rstrip("0").rstrip(".")
    return s if s else "0"


def generate_gcode(plans: List[CutPlan], kerf_width: float,
                   lead_in_len: float, lead_in_style: str,
                   lead_out_len: float, lead_out_style: str,
                   material_name: str = "",
                   dimples: Optional[List[Contour]] = None,
                   marks_air: Optional[List[Contour]] = None,
                   marks_argon: Optional[List[Contour]] = None,
                   marking_style: str = "light",
                   material_num: Optional[int] = None,
                   machine_profile: Optional[dict] = None,
    kerf_override_material: Optional[float] = None,
                   stocks: Optional[List[Contour]] = None) -> str:
    dimples = dimples or []
    marks_air = marks_air or []
    marks_argon = marks_argon or []
    stocks = stocks or []
    style_norm = "heavy" if str(marking_style or "light").strip().lower() == "heavy" else "light"

    # Resolve marking groups in fixed order: MARKAIR then MARKARGON.
    active_mark_groups: List[Tuple[str, List[Contour], dict]] = []
    skipped_mark_gases: List[str] = []
    for gas, grp in (("air", marks_air), ("argon", marks_argon)):
        if not grp:
            continue
        cfg = marking_settings_for_material(
            material_name, gas=gas, style=style_norm, profile=machine_profile
        )
        if cfg is None:
            skipped_mark_gases.append(gas)
        else:
            active_mark_groups.append((gas, grp, cfg))

    orig_mat_num = 0
    if material_num is not None:
        try:
            mn = int(material_num)
            if 0 <= mn < 1000000:
                orig_mat_num = mn
        except Exception:
            pass

    lines: List[str] = [
        ";ArcRunner kerf and speed filter",
        f";Kerf: {kerf_width:.2f} mm | Lead-in: {lead_in_len:.1f} mm ({lead_in_style}) | Lead-out: {lead_out_len:.1f} mm ({lead_out_style})",
    ]
    if kerf_override_material is not None:
        lines.append(f";ArcRunner:kerf-override={kerf_width:.2f} (material {float(kerf_override_material):.2f})")
    if material_name:
        lines.append(f";Material: {material_name}")
    if active_mark_groups:
        lines.append(f";ArcRunner:orig-material={orig_mat_num} {material_name}".rstrip())
    for sg in skipped_mark_gases:
        lines.append(f";ArcRunner:skipped mark_{sg} (not supported by active plasma profile)")
    if stocks:
        lines.extend(format_stock_comments(stocks))
    lines.extend([
        "G21 G90 G64 P0.05",
        "G17 G40 G54",
        "M5 $0",
        # Clear a THC disable left behind by an aborted marking job.
        "M65 P2 (enable THC)",
    ])
    if active_mark_groups:
        # Select the operator's cutting material first so QtPlasmaC's
        # qtplasmac_gcode.py records it as firstMaterial (keeping the UI on the
        # cutting material at load time instead of jumping to a temp material).
        lines.append(f"M190 P{orig_mat_num}")
        lines.append("M66 P3 L3 Q1")
    lines.append("")

    nums = shape_numbers([pl.contour for pl in plans])
    has_cuts = any(pl.torch_path for pl in plans)

    prev_phase: Optional[Tuple[str, str, str, int]] = None
    prev_tag: str = ""

    # 1. DIMPLE layer: all spots first, before any marking or cutting.
    if dimples and (_pm is not None and not _pm.has_dimple(machine_profile)):
        lines.append("; DIMPLE layer skipped: active plasma machine profile has no dimple chart.")
        dimples = []
    if dimples:
        for n, c in enumerate(sorted(dimples, key=lambda c: c.orig_index), 1):
            cx, cy = dimple_center(c)
            lines.append(f";Dimple {n} (layer {c.layer.strip() or 'DIMPLE'})")
            lines.append(f"G0 X{_fmt(cx)} Y{_fmt(cy)}")
            lines.append("M3 $2 S1")
            lines.append("G91")
            # Use the material feed so QtPlasmaC does not warn about a mismatched feed.
            lines.append(f"G1 X{SPOT_MOVE} {CUT_FEED_WORD}")
            lines.append("G90")
            lines.append("M5 $2")
            lines.append("")
        prev_phase = _dimple_phase_key(material_name, machine_profile=machine_profile)
        prev_tag = "dimple"

    # 2. MARKAIR then MARKARGON: exact drawn path, no kerf/leads/direction change.
    thc_disabled = False
    if active_mark_groups:
        for gas, grp, cfg in active_mark_groups:
            cur_phase = (cfg["set_id"], cfg["mode"], cfg["gas"], int(cfg["amps"]))
            cur_tag = f"mark_{gas}"
            if prev_phase is not None and prev_phase != cur_phase:
                lines.append(f";ArcRunner:consumable-pause {prev_tag}->{cur_tag}")
                lines.append("M0")
                lines.append("")

            gas_label = cfg.get("gas_name") or gas.capitalize()
            eff_style = "mark" if cfg.get("single_style") else cfg["style"]
            style_label = "" if cfg.get("single_style") else (" Heavy" if cfg["style"] == "heavy" else " Light")
            mat_label = f"Mark {gas_label}{style_label}"
            lines.append(
                f";ArcRunner:phase=mark gas={gas} style={eff_style} amps={int(cfg['amps'])} "
                f"speed={_fmt_mat_val(cfg['speed_mm_min'])} ph={_fmt_mat_val(cfg['pierce_height_mm'])} "
                f"ch={_fmt_mat_val(cfg['cut_height_mm'])} volts={_fmt_mat_val(cfg['arc_voltage'])}"
            )
            lines.append(
                f"(o=0, na={mat_label}, "
                f"ph={_fmt_mat_val(cfg['pierce_height_mm'])}, "
                f"pd={_fmt_mat_val(cfg['pierce_delay_s'])}, "
                f"ch={_fmt_mat_val(cfg['cut_height_mm'])}, "
                f"fr={_fmt_mat_val(cfg['speed_mm_min'])}, "
                f"kw=0, th={int(cfg.get('thc', 0))}, "
                f"ca={int(cfg['amps'])}, "
                f"cv={_fmt_mat_val(cfg['arc_voltage'])})"
            )
            if not thc_disabled and int(cfg.get("thc", 0)) == 0:
                lines.append("M64 P2 (disable THC for marking)")
                thc_disabled = True
            lines.append("")

            default_layer = "MARKAIR" if gas == "air" else "MARKARGON"
            for n, c in enumerate(sorted(grp, key=lambda c: c.orig_index), 1):
                if len(c.points) < 2:
                    continue
                lines.append(f";Mark {n} (layer {c.layer.strip() or default_layer})")
                p0 = c.points[0]
                lines.append(f"G0 X{_fmt(p0[0])} Y{_fmt(p0[1])}")
                lines.append("M3 $0 S1")
                stroke_pts = list(c.points[1:])
                if c.is_closed and _dist(c.points[-1], p0) > 1e-5:
                    stroke_pts.append(p0)
                first_move = True
                for pt in stroke_pts:
                    if first_move:
                        lines.append(f"G1 X{_fmt(pt[0])} Y{_fmt(pt[1])} {CUT_FEED_WORD}")
                        first_move = False
                    else:
                        lines.append(f"G1 X{_fmt(pt[0])} Y{_fmt(pt[1])}")
                lines.append("M5 $0")
                lines.append("")

            prev_phase = cur_phase
            prev_tag = cur_tag

        # Restore THC and the operator's cutting material immediately after marking
        # (before the M0 pause to cutting, or before M2 on a mark-only file).
        if thc_disabled:
            lines.append("M65 P2 (enable THC)")
            thc_disabled = False
        lines.append(f"M190 P{orig_mat_num}")
        lines.append("M66 P3 L3 Q1")
        lines.append("")

    # 3. Pause before cutting if any dimple or mark preceded cuts.
    if has_cuts and prev_phase is not None:
        lines.append(f";ArcRunner:consumable-pause {prev_tag}->cut")
        lines.append("M0")
        lines.append("")

    for plan in plans:
        c = plan.contour
        if not plan.torch_path:
            lines.append(f";Skipped shape #{nums.get(c.id, c.id + 1)} ({c.cut_type}): too small for kerf")
            continue
        lines.append(f";Shape #{nums[c.id]} ({c.cut_type})" if c.id in nums else f";Open path ({c.cut_type})")
        start_pt = plan.lead_in.start if (plan.lead_in and plan.lead_in.kind != "none") else plan.torch_path[0]
        lines.append(f"G0 X{_fmt(start_pt[0])} Y{_fmt(start_pt[1])}")
        lines.append("M3 $0 S1")

        feed_emitted = False
        if plan.lead_in and plan.lead_in.kind != "none":
            _emit_lead_gcode(lines, plan.lead_in, with_feed=True)
            feed_emitted = True

        for pt in plan.torch_path[1:]:
            if not feed_emitted:
                lines.append(f"G1 X{_fmt(pt[0])} Y{_fmt(pt[1])} F#<_hal[plasmac.cut-feed-rate]>")
                feed_emitted = True
            else:
                lines.append(f"G1 X{_fmt(pt[0])} Y{_fmt(pt[1])}")

        if plan.lead_out and plan.lead_out.kind != "none":
            _emit_lead_gcode(lines, plan.lead_out, with_feed=False)

        lines.append("M5 $0")
        lines.append("")

    lines.extend([
        "G90",
        "M2",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# High-level entry point
# ---------------------------------------------------------------------------

def process_gcode(
    text: str,
    kerf_width: float = 1.35,
    lead_in_len: float = 5.0,
    lead_in_style: str = "arc",
    lead_out_len: float = 0.0,
    lead_out_style: str = "line",
    overrides: Optional[Dict[int, str]] = None,
    material_name: str = "",
    require_marker: bool = True,
    placements: Optional[Dict[int, Point]] = None,
    marking_style: str = "light",
    material_num: Optional[int] = None,
    machine_profile: Optional[dict] = None,
    kerf_override: Optional[float] = None,
) -> FilterResult:
    """Process a LightBurn G-code string. Files that are not LightBurn exports pass through unchanged."""
    style_norm = "heavy" if str(marking_style or "light").strip().lower() == "heavy" else "light"
    # CUT SETUP kerf override (this job only): replaces the material kerf for the
    # offset, leads and output. kerf_width stays the material value for the comment.
    material_kerf = float(kerf_width)
    override_active = kerf_override is not None
    if override_active:
        kerf_width = max(0.0, min(KERF_OVERRIDE_MAX, float(kerf_override)))
    marked = has_marker(text)
    if require_marker and not marked:
        return FilterResult(
            marked=False,
            kerf_width=kerf_width,
            lead_in_len=lead_in_len,
            lead_in_style=lead_in_style,
            lead_out_len=lead_out_len,
            lead_out_style=lead_out_style,
            contours=[],
            plans=[],
            warnings=[],
            gcode=text,
            marking_style=style_norm,
        )

    contours = parse_lightburn_gcode(text)
    warnings = analyze_contours(contours, overrides=overrides)
    dimples = [c for c in contours if is_dimple(c)]
    marks_air = [c for c in contours if c.role == "mark_air"]
    marks_argon = [c for c in contours if c.role == "mark_argon"]
    stocks = [c for c in contours if is_stock(c)]
    cut_contours = [c for c in contours if not is_non_cut(c)]
    if stocks:
        warnings.extend(check_stock_bounds(contours))

    if dimples and _pm is not None and not _pm.has_dimple(machine_profile):
        warnings.append(
            "DIMPLE layer skipped: active plasma machine profile has no dimple chart."
        )
        dimples = []

    for gas, grp in (("air", marks_air), ("argon", marks_argon)):
        if grp and marking_settings_for_material(
            material_name, gas=gas, style=style_norm, profile=machine_profile
        ) is None:
            warnings.append(
                f"MARK{gas.upper()} layer skipped: active plasma machine profile has no {gas} marking chart."
            )

    ordered = order_contours(cut_contours)
    nums = shape_numbers(contours)

    half_kerf = max(0.0, float(kerf_width)) * 0.5
    plans: List[CutPlan] = []

    # Pre-compute offset polygons for all contours so lead clearance sees real paths
    offset_map: Dict[int, Optional[List[Point]]] = {}
    for c in ordered:
        if not c.is_closed or c.cut_type == "no_kerf":
            offset_map[c.id] = list(c.points)
        else:
            dist = half_kerf if c.cut_type == "outside" else -half_kerf
            off = offset_polygon(c.points, dist)
            if off is None:
                c.too_small = True
                w = f"Shape #{nums.get(c.id, c.id + 1)} ({c.cut_type}) is too small for {kerf_width:.2f} mm kerf — skipped."
                warnings.append(w)
                offset_map[c.id] = None
            else:
                offset_map[c.id] = enforce_direction(off, c.cut_type)

    for order_idx, c in enumerate(ordered):
        path = offset_map[c.id]
        plan_warnings: List[str] = []
        if path is None:
            plan_warnings.append(f"Too small for {kerf_width:.2f} mm kerf")
            plans.append(CutPlan(contour=c, cut_order=order_idx, torch_path=[], warnings=plan_warnings))
            continue

        if not c.is_closed or c.cut_type == "no_kerf":
            plans.append(CutPlan(contour=c, cut_order=order_idx, torch_path=list(path)))
            continue

        # Collect all other contours (original geometry) for clearance checking
        other_polys: List[Tuple[List[Point], bool]] = [
            (oc.points, oc.is_closed) for oc in cut_contours if oc.id != c.id
        ]
        rotated, li, lo = place_leads(
            path, c.cut_type, other_polys,
            lead_in_len=float(lead_in_len),
            lead_in_style=lead_in_style.lower(),
            lead_out_len=float(lead_out_len),
            lead_out_style=lead_out_style.lower(),
            entry_pt=(placements or {}).get(c.id),
        )
        if li.shortened:
            if li.kind == "none":
                plan_warnings.append(f"Shape #{nums.get(c.id, c.id + 1)}: no room for lead-in, piercing on contour.")
            else:
                plan_warnings.append(f"Shape #{nums.get(c.id, c.id + 1)}: lead-in shortened to {li.length:.1f} mm to fit.")
        plans.append(CutPlan(
            contour=c,
            cut_order=order_idx,
            torch_path=rotated,
            lead_in=li,
            lead_out=lo,
            warnings=plan_warnings,
        ))

    gcode = generate_gcode(
        plans,
        kerf_width=kerf_width,
        lead_in_len=lead_in_len,
        lead_in_style=lead_in_style,
        lead_out_len=lead_out_len,
        lead_out_style=lead_out_style,
        material_name=material_name,
        dimples=dimples,
        marks_air=marks_air,
        marks_argon=marks_argon,
        marking_style=style_norm,
        material_num=material_num,
        machine_profile=machine_profile,
        kerf_override_material=material_kerf if override_active else None,
        stocks=stocks,
    )

    return FilterResult(
        marked=marked,
        kerf_width=kerf_width,
        lead_in_len=lead_in_len,
        lead_in_style=lead_in_style,
        lead_out_len=lead_out_len,
        lead_out_style=lead_out_style,
        contours=contours,
        plans=plans,
        warnings=warnings,
        gcode=gcode,
        marking_style=style_norm,
    )
