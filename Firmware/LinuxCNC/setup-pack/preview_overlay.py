"""preview_overlay.py - ArcRunner always-on QtPlasmaC preview overlay.

Draws inside QtPlasmaC's GCodeGraphics.user_plot() OpenGL hook (before
PreviewGotoController so the amber tap-to-go pick marker always stays on top):

  1. Saved fixtures (machine coordinates, never rotated by SHEET ALIGN):
     Muted steel blue (#5A7FA8), 2 px solid, loaded from
     ~/linuxcnc/nc_files/G-Code/arcrunner_fixtures.gc (or prefs
     [ARCRUNNER] FIXTURES_FILE), reloaded on mtime change every ~2 s.
     Non-blocking warning on program load and CYCLE START if any torch-on
     cut move comes within 10 mm of a fixture outline.

  2. LightBurn STOCK layer (work coordinates, follows G5x/G92/SHEET ALIGN):
     Parsed from ;ArcRunner:stock / ;ArcRunner:stock+ comments emitted by
     kerf_core.py. Borders drawn as dim grey (#8A9A90) solid outlines;
     nested used/void areas drawn as dim grey outlines with a subtle 45-deg
     hatch so they read as "no material here".

  3. Live torch & laser crosshairs (machine coordinates, fixed on-screen px):
     - Torch: phosphor green (#00FF66), 28 px arms + 6 px ring + center dot,
       matching glcanon's exact tool coordinate conversion.
     - Laser: red (#FF3B3B), thinner (1.2 px), 20 px arms, no ring, shown
       only when a laser offset (laserOffsetX/Y) is configured. Always drawn,
       in TORCH MODE and LASER MODE alike, because the physical laser is
       always on. Laser position = torch position - [LASER_OFFSET].

Pure-Python math/parsing helpers have zero Qt/OpenGL dependencies for easy
unit testing.
"""

from __future__ import annotations

import math
import os
import re
import time

# ---------------------------------------------------------------------------
# Colors (RGB 0..1)
# ---------------------------------------------------------------------------
COLOR_TORCH_HEX = "#00FF66"
COLOR_TORCH_RGB = (0.0, 1.0, 0.4)

COLOR_LASER_HEX = "#FF3B3B"
COLOR_LASER_RGB = (1.0, 0.231, 0.231)

COLOR_STOCK_HEX = "#8A9A90"
COLOR_STOCK_RGB = (0.541, 0.604, 0.565)

COLOR_FIXTURE_HEX = "#5A7FA8"
COLOR_FIXTURE_RGB = (0.353, 0.498, 0.659)

DEFAULT_FIXTURES_PATH = "/home/torban/linuxcnc/nc_files/G-Code/arcrunner_fixtures.gc"
FIXTURE_POLL_INTERVAL_S = 2.0
FIXTURE_CLEARANCE_MM = 10.0

STOCK_COMMENT_PREFIX = ";ArcRunner:stock "
STOCK_CONT_PREFIX = ";ArcRunner:stock+ "

_TOKEN_RE = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))")
_NAME_RE = re.compile(r"^\s*(?:;|\()\s*(?:name|fixture|layer)\b[ \t:]*(.*?)\s*\)?\s*$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Pure-Python coordinate & projection helpers
# ---------------------------------------------------------------------------

def work_to_machine_xy(wx, wy, g5x_offset, g92_offset, tool_offset, rotation_xy_deg):
    """Inverse of machine_to_work_xy: convert work (X, Y) in machine units (mm)
    to machine (X, Y), matching LinuxCNC's G5x + rotation_xy + G92 + tool_offset."""
    rad = math.radians(float(rotation_xy_deg or 0.0))
    c = math.cos(rad)
    s = math.sin(rad)
    lx = float(wx) + float(g92_offset[0])
    ly = float(wy) + float(g92_offset[1])
    mx = lx * c - ly * s + float(g5x_offset[0]) + float(tool_offset[0])
    my = lx * s + ly * c + float(g5x_offset[1]) + float(tool_offset[1])
    return (mx, my)


def machine_to_gl_xy(mx, my, linear_units):
    """Convert machine (X, Y) to glcanon internal GL units (inches)."""
    lu = float(linear_units) or 1.0
    scale = 1.0 / (lu * 25.4)
    return (float(mx) * scale, float(my) * scale)


def gl_per_pixel_ortho(w, distance):
    """Return GL internal units per screen pixel in qt5_graphics.redraw_ortho().
    redraw_ortho() uses k = |distance|^0.55555 and glOrtho(-k, k, -l, l, ...)."""
    w = float(w)
    if w <= 0.0:
        return 0.01
    ztran = float(distance) if distance else 1.0
    k = (abs(ztran) or 1.0) ** 0.55555
    return (2.0 * k) / w


def clip_hatch_to_polygon(points, spacing, angle_deg=45.0):
    """Return clipped parallel hatch line segments [((x1,y1), (x2,y2)), ...]
    inside an arbitrary closed polygon (convex or concave).

    Operates in a frame rotated by -angle_deg so hatch lines are horizontal
    scanlines y' = const, then rotates segment endpoints back."""
    if not points or len(points) < 3 or spacing <= 1e-9:
        return []
    rad = math.radians(angle_deg)
    ca = math.cos(rad)
    sa = math.sin(rad)

    # Rotate polygon vertices by -angle_deg
    rpts = [(p[0] * ca + p[1] * sa, -p[0] * sa + p[1] * ca) for p in points]
    ys = [p[1] for p in rpts]
    ymin, ymax = min(ys), max(ys)
    if ymax - ymin < spacing * 0.25:
        return []

    n = len(rpts)
    segs = []
    # Start on a deterministic grid aligned to world origin so hatch stays steady while panning
    y = math.floor(ymin / spacing) * spacing + spacing * 0.5
    max_lines = 400
    count = 0
    while y < ymax and count < max_lines:
        count += 1
        xs = []
        for i in range(n):
            x1, y1 = rpts[i]
            x2, y2 = rpts[(i + 1) % n]
            if (y1 <= y < y2) or (y2 <= y < y1):
                t = (y - y1) / (y2 - y1)
                xs.append(x1 + t * (x2 - x1))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            xa, xb = xs[k], xs[k + 1]
            if xb - xa > 1e-7:
                # Rotate back by +angle_deg
                p1 = (xa * ca - y * sa, xa * sa + y * ca)
                p2 = (xb * ca - y * sa, xb * sa + y * ca)
                segs.append((p1, p2))
        y += spacing
    return segs


# ---------------------------------------------------------------------------
# STOCK comment parser (matches kerf_core.format_stock_comments)
# ---------------------------------------------------------------------------

def parse_stock_comments(text):
    """Parse ;ArcRunner:stock / ;ArcRunner:stock+ lines from filtered G-code.
    Returns list of dicts: {'kind': 'border'|'void', 'closed': bool, 'points': [(x,y), ...]}."""
    items = []
    cur = None
    for raw_line in text.splitlines():
        s = raw_line.strip()
        if s.startswith(STOCK_COMMENT_PREFIX):
            rest = s[len(STOCK_COMMENT_PREFIX):].strip().split()
            if len(rest) < 2:
                cur = None
                continue
            kind = "void" if rest[0].lower() == "void" else "border"
            closed = rest[1].lower() == "closed"
            pts = []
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
            for tok in s[len(STOCK_CONT_PREFIX):].strip().split():
                if "," in tok:
                    xs, ys = tok.split(",", 1)
                    try:
                        cur["points"].append((float(xs), float(ys)))
                    except ValueError:
                        pass
        elif s and not s.startswith(";"):
            cur = None
    return [it for it in items if len(it["points"]) >= 2]


# ---------------------------------------------------------------------------
# Saved fixtures G-code parser (machine coordinates, mm)
# ---------------------------------------------------------------------------

def _strip_gcode_comment(line):
    if ";" in line:
        line = line.split(";", 1)[0]
    while "(" in line and ")" in line:
        a = line.find("(")
        b = line.find(")", a)
        if b < 0:
            break
        line = line[:a] + " " + line[b + 1:]
    return line.strip()


def _discretize_arc_xy(start, end, cx, cy, cw, max_seg_mm=2.0):
    """Discretize a G2 (cw=True) or G3 (cw=False) arc in mm into polyline vertices (excluding start)."""
    r = math.hypot(start[0] - cx, start[1] - cy)
    if r < 1e-6:
        return [end]
    a0 = math.atan2(start[1] - cy, start[0] - cx)
    a1 = math.atan2(end[1] - cy, end[0] - cx)
    full_circle = math.hypot(end[0] - start[0], end[1] - start[1]) < 1e-5
    if full_circle:
        sweep = -2.0 * math.pi if cw else 2.0 * math.pi
    else:
        if cw:
            sweep = a1 - a0
            if sweep >= 0.0:
                sweep -= 2.0 * math.pi
        else:
            sweep = a1 - a0
            if sweep <= 0.0:
                sweep += 2.0 * math.pi
    arc_len = abs(sweep) * r
    steps = max(8, min(180, int(math.ceil(arc_len / max(0.5, max_seg_mm)))))
    pts = []
    for k in range(1, steps):
        ang = a0 + sweep * (float(k) / steps)
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    pts.append(end)
    return pts


def _arc_center_from_r(start, end, radius, cw):
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    d = math.hypot(dx, dy)
    if d < 1e-9:
        return None
    r = abs(radius)
    if r < d * 0.5:
        r = d * 0.5
    h = math.sqrt(max(0.0, r * r - (d * 0.5) ** 2))
    mx = (start[0] + end[0]) * 0.5
    my = (start[1] + end[1]) * 0.5
    # Left normal (-dy/d, dx/d)
    nx, ny = -dy / d, dx / d
    # For CCW (cw=False) and positive R, center is on the left; negative R flips side
    left = (not cw) if radius >= 0 else cw
    sign = 1.0 if left else -1.0
    return (mx + sign * h * nx, my + sign * h * ny)


def parse_fixtures_gcode(text):
    """Parse plain G0/G1/G2/G3 XY geometry in machine coordinates (converted to mm).

    Returns list of dicts:
      {'name': str, 'points': [(x, y), ...], 'closed': bool}
    Recognizes ';name <label>' (or ';fixture <label>' / ';Layer <label>') comments.
    """
    fixtures = []
    cur_pts = []
    cur_name = ""
    unit_scale = 1.0  # mm by default (G21); G20 -> 25.4
    abs_mode = True   # G90 by default; G91 -> incremental
    motion = None     # 0, 1, 2, 3
    cx, cy = 0.0, 0.0
    has_pos = False

    def flush():
        nonlocal cur_pts
        if len(cur_pts) >= 2:
            closed = (
                len(cur_pts) >= 3
                and math.hypot(cur_pts[0][0] - cur_pts[-1][0], cur_pts[0][1] - cur_pts[-1][1]) < 0.25
            )
            pts = list(cur_pts[:-1]) if (closed and math.hypot(cur_pts[0][0] - cur_pts[-1][0], cur_pts[0][1] - cur_pts[-1][1]) < 1e-4) else list(cur_pts)
            name = cur_name.strip() or ("Fixture #{}".format(len(fixtures) + 1))
            fixtures.append({"name": name, "points": pts, "closed": closed})
        cur_pts = []

    for raw in text.splitlines():
        m_name = _NAME_RE.match(raw)
        if m_name:
            label = m_name.group(1).strip()
            if label:
                flush()
                cur_name = label
            continue
        code = _strip_gcode_comment(raw)
        if not code:
            continue

        words = {}
        g_codes = []
        for letter, val_s in _TOKEN_RE.findall(code):
            u = letter.upper()
            v = float(val_s)
            if u == "G":
                g_codes.append(int(round(v)))
            else:
                words[u] = v

        for g in g_codes:
            if g == 20:
                unit_scale = 25.4
            elif g == 21:
                unit_scale = 1.0
            elif g == 90:
                abs_mode = True
            elif g == 91:
                abs_mode = False
            elif g in (0, 1, 2, 3):
                motion = g

        has_xy = ("X" in words or "Y" in words or "I" in words or "J" in words)
        if not has_xy or motion is None:
            continue

        if abs_mode:
            nx = words["X"] * unit_scale if "X" in words else cx
            ny = words["Y"] * unit_scale if "Y" in words else cy
        else:
            nx = cx + (words["X"] * unit_scale if "X" in words else 0.0)
            ny = cy + (words["Y"] * unit_scale if "Y" in words else 0.0)

        if motion == 0:
            flush()
            cx, cy = nx, ny
            has_pos = True
        elif motion == 1:
            if not cur_pts:
                cur_pts = [(cx, cy)] if has_pos else []
            cur_pts.append((nx, ny))
            cx, cy = nx, ny
            has_pos = True
        elif motion in (2, 3):
            if not cur_pts and has_pos:
                cur_pts = [(cx, cy)]
            cw = (motion == 2)
            start = (cx, cy)
            end = (nx, ny)
            center = None
            if "I" in words or "J" in words:
                center = (
                    cx + words.get("I", 0.0) * unit_scale,
                    cy + words.get("J", 0.0) * unit_scale,
                )
            elif "R" in words:
                center = _arc_center_from_r(start, end, words["R"] * unit_scale, cw)
            if center is not None:
                cur_pts.extend(_discretize_arc_xy(start, end, center[0], center[1], cw))
            else:
                cur_pts.append(end)
            cx, cy = nx, ny
            has_pos = True

    flush()
    return fixtures


# ---------------------------------------------------------------------------
# Fixture clearance check (torch-on cut moves vs fixtures in machine coords)
# ---------------------------------------------------------------------------

def _seg_to_seg_dist(a1, a2, b1, b2):
    """Minimum Euclidean distance between 2D line segments a1-a2 and b1-b2."""
    # Quick intersection check
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on_seg(p, q, r):
        return (
            min(p[0], r[0]) - 1e-9 <= q[0] <= max(p[0], r[0]) + 1e-9
            and min(p[1], r[1]) - 1e-9 <= q[1] <= max(p[1], r[1]) + 1e-9
        )

    o1 = orient(a1, a2, b1)
    o2 = orient(a1, a2, b2)
    o3 = orient(b1, b2, a1)
    o4 = orient(b1, b2, a2)
    if (o1 * o2 < 0.0) and (o3 * o4 < 0.0):
        return 0.0
    if abs(o1) < 1e-9 and on_seg(a1, b1, a2):
        return 0.0
    if abs(o2) < 1e-9 and on_seg(a1, b2, a2):
        return 0.0
    if abs(o3) < 1e-9 and on_seg(b1, a1, b2):
        return 0.0
    if abs(o4) < 1e-9 and on_seg(b1, a2, b2):
        return 0.0

    def pt_seg(p, u, v):
        dx, dy = v[0] - u[0], v[1] - u[1]
        l2 = dx * dx + dy * dy
        if l2 <= 1e-18:
            return math.hypot(p[0] - u[0], p[1] - u[1])
        t = max(0.0, min(1.0, ((p[0] - u[0]) * dx + (p[1] - u[1]) * dy) / l2))
        return math.hypot(p[0] - (u[0] + t * dx), p[1] - (u[1] + t * dy))

    return min(
        pt_seg(a1, b1, b2),
        pt_seg(a2, b1, b2),
        pt_seg(b1, a1, a2),
        pt_seg(b2, a1, a2),
    )


def _point_in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-30) + xi):
            inside = not inside
        j = i
    return inside


def extract_torch_on_segments(gcode_text):
    """Extract torch-on (M3..M5) XY motion segments in work coordinates (mm)."""
    segs = []
    unit_scale = 1.0
    abs_mode = True
    motion = None
    torch_on = False
    cx, cy = 0.0, 0.0

    for raw in gcode_text.splitlines():
        code = _strip_gcode_comment(raw)
        if not code:
            continue
        words = {}
        g_codes = []
        m_codes = []
        for letter, val_s in _TOKEN_RE.findall(code):
            u = letter.upper()
            v = float(val_s)
            if u == "G":
                g_codes.append(int(round(v)))
            elif u == "M":
                m_codes.append(int(round(v)))
            else:
                words[u] = v

        for m in m_codes:
            if m == 3:
                torch_on = True
            elif m in (2, 5, 30):
                torch_on = False

        for g in g_codes:
            if g == 20:
                unit_scale = 25.4
            elif g == 21:
                unit_scale = 1.0
            elif g == 90:
                abs_mode = True
            elif g == 91:
                abs_mode = False
            elif g in (0, 1, 2, 3):
                motion = g

        if not ("X" in words or "Y" in words or "I" in words or "J" in words):
            continue
        if motion is None:
            continue

        if abs_mode:
            nx = words["X"] * unit_scale if "X" in words else cx
            ny = words["Y"] * unit_scale if "Y" in words else cy
        else:
            nx = cx + (words["X"] * unit_scale if "X" in words else 0.0)
            ny = cy + (words["Y"] * unit_scale if "Y" in words else 0.0)

        if torch_on and motion in (1, 2, 3):
            if motion == 1:
                if math.hypot(nx - cx, ny - cy) > 1e-6:
                    segs.append(((cx, cy), (nx, ny)))
            else:
                cw = (motion == 2)
                start = (cx, cy)
                end = (nx, ny)
                center = None
                if "I" in words or "J" in words:
                    center = (
                        cx + words.get("I", 0.0) * unit_scale,
                        cy + words.get("J", 0.0) * unit_scale,
                    )
                elif "R" in words:
                    center = _arc_center_from_r(start, end, words["R"] * unit_scale, cw)
                if center is not None:
                    apts = [start] + _discretize_arc_xy(start, end, center[0], center[1], cw, max_seg_mm=3.0)
                    for k in range(len(apts) - 1):
                        segs.append((apts[k], apts[k + 1]))
                else:
                    segs.append((start, end))

        cx, cy = nx, ny

    return segs


def check_fixture_clearance(
    gcode_text,
    fixtures,
    g5x_offset=(0.0, 0.0, 0.0),
    g92_offset=(0.0, 0.0, 0.0),
    tool_offset=(0.0, 0.0, 0.0),
    rotation_xy=0.0,
    clearance_mm=FIXTURE_CLEARANCE_MM,
):
    """Return list of (fixture_name, min_dist_mm) for any fixture within clearance_mm
    of a torch-on cut move in machine coordinates."""
    if not fixtures or not gcode_text:
        return []
    work_segs = extract_torch_on_segments(gcode_text)
    if not work_segs:
        return []

    mach_segs = [
        (
            work_to_machine_xy(a[0], a[1], g5x_offset, g92_offset, tool_offset, rotation_xy),
            work_to_machine_xy(b[0], b[1], g5x_offset, g92_offset, tool_offset, rotation_xy),
        )
        for a, b in work_segs
    ]
    cut_xs = [p[0] for s in mach_segs for p in s]
    cut_ys = [p[1] for s in mach_segs for p in s]
    cb = (min(cut_xs), min(cut_ys), max(cut_xs), max(cut_ys))

    hits = []
    for fx in fixtures:
        pts = fx.get("points") or []
        if len(pts) < 2:
            continue
        fxs = [p[0] for p in pts]
        fys = [p[1] for p in pts]
        fb = (min(fxs), min(fys), max(fxs), max(fys))
        if (
            cb[2] + clearance_mm < fb[0]
            or cb[0] - clearance_mm > fb[2]
            or cb[3] + clearance_mm < fb[1]
            or cb[1] - clearance_mm > fb[3]
        ):
            continue

        fsegs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        if fx.get("closed") and len(pts) >= 3:
            fsegs.append((pts[-1], pts[0]))

        min_d = float("inf")
        for a, b in mach_segs:
            if fx.get("closed") and len(pts) >= 3:
                if _point_in_poly(a, pts) or _point_in_poly(b, pts):
                    min_d = 0.0
                    break
            for u, v in fsegs:
                d = _seg_to_seg_dist(a, b, u, v)
                if d < min_d:
                    min_d = d
                    if min_d <= 0.0:
                        break
            if min_d <= 0.0:
                break

        if min_d <= clearance_mm:
            hits.append((fx.get("name") or "Fixture", min_d))

    return hits


def format_fixture_warning(hits, clearance_mm=FIXTURE_CLEARANCE_MM):
    """Build a concise operator warning string for fixture clearance hits."""
    if not hits:
        return ""
    parts = []
    for name, dist in hits:
        if dist < 0.05:
            parts.append("{} (OVERLAP)".format(name))
        else:
            parts.append("{} ({:.1f} mm)".format(name, dist))
    return "Fixture warning (<{:.0f} mm): {}".format(clearance_mm, ", ".join(parts))


# ---------------------------------------------------------------------------
# Controller wired into QtPlasmaC
# ---------------------------------------------------------------------------

class PreviewOverlayController(object):
    """Always-on preview overlay: live torch/laser crosshairs, STOCK layer,
    and saved fixtures (with non-blocking 10 mm clearance warnings)."""

    def __init__(self, handler, hal_mod, status_obj, linuxcnc_mod):
        self.h = handler
        self.hal = hal_mod
        self.STATUS = status_obj
        self.linuxcnc = linuxcnc_mod

        self.gg = None
        self._built = False
        self._orig_user_plot = None

        # Cached stock shapes from loaded G-code (work coords, mm)
        self.stock_items = []
        self._last_program_file = ""
        self._last_program_mtime = None
        self._last_program_text = ""

        # Cached saved fixtures (machine coords, mm)
        self.fixtures_path = self._resolve_fixtures_path()
        self.fixtures = []
        self._fixtures_mtime = None
        self._last_fixture_poll = 0.0

        # Live position tracking for smooth jog repaints without idle CPU
        self._last_pos_xy = None
        self._last_warn_key = None

        self.build()

    def _resolve_fixtures_path(self):
        try:
            prefs = getattr(self.h, "prefs", None)
            if prefs is not None and hasattr(prefs, "getpref"):
                p = prefs.getpref("FIXTURES_FILE", "", str, "ARCRUNNER")
                if p and str(p).strip():
                    return os.path.expanduser(str(p).strip())
        except Exception:
            pass
        return DEFAULT_FIXTURES_PATH

    def build(self):
        if self._built:
            return True
        w = getattr(self.h, "w", None)
        if w is None:
            return False
        # QtPlasmaC's preview widget is named "gcodegraphics" (no underscore).
        # "gcode_graphics" is accepted only as a fallback for test stubs.
        gg = None
        for _name in ("gcodegraphics", "gcode_graphics"):
            gg = getattr(w, _name, None)
            if gg is None:
                try:
                    gg = w[_name]
                except Exception:
                    gg = None
            if gg is not None:
                break
        if gg is None:
            return False
        self.gg = gg
        self._hook_user_plot()

        try:
            self.STATUS.connect("file-loaded", self._on_file_loaded)
        except Exception:
            pass
        try:
            self.STATUS.connect("interp-run", self._on_cycle_start)
        except Exception:
            pass

        # Initial load
        self.reload_fixtures(force=True)
        self.reload_stock(force=True)
        self._built = True
        self._redraw_preview()
        return True

    def _hook_user_plot(self):
        gg = self.gg
        if getattr(gg, "_arcrunnerPreviewOverlayHooked", False):
            return
        orig = getattr(gg, "user_plot", None)
        self._orig_user_plot = orig

        def _wrapped_user_plot(_self=self, _orig=orig):
            if callable(_orig):
                try:
                    _orig()
                except Exception:
                    pass
            _self._on_gl_user_plot()

        try:
            gg.user_plot = _wrapped_user_plot
            gg._arcrunnerPreviewOverlayHooked = True
        except Exception:
            pass

    def _stat(self):
        s = self.STATUS.stat
        s.poll()
        return s

    def _redraw_preview(self):
        gg = getattr(self, "gg", None)
        if gg is None:
            return
        try:
            if hasattr(gg, "updateGL"):
                gg.updateGL()
            else:
                gg.update()
        except Exception:
            try:
                gg.update()
            except Exception:
                pass

    def _warn_operator(self, msg):
        if not msg:
            return
        shown = False
        try:
            sb = self.h.w.statusbar
            if sb is not None:
                sb.showMessage(msg, 12000)
                shown = True
        except Exception:
            shown = False
        if not shown:
            try:
                self.STATUS.emit("error", self.linuxcnc.OPERATOR_TEXT, msg)
            except Exception:
                pass
        try:
            self.STATUS.emit("update-machine-log", msg, "TIME")
        except Exception:
            pass

    # ------------------------------------------------- fixtures & stock I/O
    def reload_fixtures(self, force=False):
        now = time.monotonic()
        if not force and (now - self._last_fixture_poll) < FIXTURE_POLL_INTERVAL_S:
            return False
        self._last_fixture_poll = now
        path = self.fixtures_path
        try:
            if not path or not os.path.isfile(path):
                changed = bool(self.fixtures) or (self._fixtures_mtime is not None)
                self.fixtures = []
                self._fixtures_mtime = None
                if changed:
                    self._redraw_preview()
                return changed
            mt = os.path.getmtime(path)
            if not force and self._fixtures_mtime == mt:
                return False
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            self.fixtures = parse_fixtures_gcode(text)
            self._fixtures_mtime = mt
            self._redraw_preview()
            return True
        except Exception:
            return False

    def _current_program_path(self):
        try:
            s = self._stat()
            if getattr(s, "file", ""):
                return str(s.file)
        except Exception:
            pass
        try:
            p = getattr(self.h, "lastLoadedProgram", "")
            if p:
                return str(p)
        except Exception:
            pass
        return ""

    def reload_stock(self, path=None, force=False):
        prog = path if path is not None else self._current_program_path()
        if not prog or not os.path.isfile(prog):
            if self.stock_items:
                self.stock_items = []
                self._last_program_file = ""
                self._last_program_mtime = None
                self._last_program_text = ""
                self._redraw_preview()
            return False
        try:
            mt = os.path.getmtime(prog)
            if not force and prog == self._last_program_file and mt == self._last_program_mtime:
                return False
            with open(prog, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            self._last_program_file = prog
            self._last_program_mtime = mt
            self._last_program_text = text
            self.stock_items = parse_stock_comments(text)
            self._redraw_preview()
            return True
        except Exception:
            return False

    def run_fixture_check(self, force_notify=False):
        if not self.fixtures or not self._last_program_text:
            return []
        try:
            s = self._stat()
            hits = check_fixture_clearance(
                self._last_program_text,
                self.fixtures,
                g5x_offset=s.g5x_offset[:3],
                g92_offset=s.g92_offset[:3],
                tool_offset=s.tool_offset[:3],
                rotation_xy=float(s.rotation_xy or 0.0),
                clearance_mm=FIXTURE_CLEARANCE_MM,
            )
            if hits:
                key = (self._last_program_file, tuple((n, round(d, 1)) for n, d in hits))
                if force_notify or key != self._last_warn_key:
                    self._last_warn_key = key
                    self._warn_operator(format_fixture_warning(hits, FIXTURE_CLEARANCE_MM))
            return hits
        except Exception:
            return []

    def _on_file_loaded(self, _w=None, fname=None):
        self.reload_fixtures(force=True)
        self.reload_stock(path=fname if isinstance(fname, str) else None, force=True)
        self.run_fixture_check(force_notify=True)

    def _on_cycle_start(self, *_args):
        self.reload_fixtures(force=False)
        self.reload_stock(force=False)
        self.run_fixture_check(force_notify=True)

    def tick(self):
        """Periodic hook called from user_periodic.py (~10 Hz)."""
        if not self._built:
            self.build()
            if not self._built:
                return
        self.reload_fixtures(force=False)
        if self.reload_stock(force=False):
            self.run_fixture_check(force_notify=False)
        # Repaint if machine position changed during jogs
        try:
            s = self._stat()
            xy = (round(float(s.actual_position[0]), 4), round(float(s.actual_position[1]), 4))
            if xy != self._last_pos_xy:
                self._last_pos_xy = xy
                self._redraw_preview()
        except Exception:
            pass

    # -------------------------------------------------------- OpenGL drawing
    def _torch_position_gl(self, s):
        """Compute torch (gx, gy, gz) in glcanon internal units using the exact
        same path as glcanon.py lines 1362-1365."""
        gg = self.gg
        pos = None
        try:
            lp = getattr(gg, "lp", None)
            if lp is not None and hasattr(lp, "last"):
                show_lp = gg.get_show_live_plot() if hasattr(gg, "get_show_live_plot") else True
                pos = lp.last(show_lp)
        except Exception:
            pos = None
        if pos is None:
            pos = list(s.actual_position[:3])
        else:
            pos = list(pos[:3])
        if hasattr(gg, "to_internal_units"):
            try:
                ipts = gg.to_internal_units(pos)
                return (float(ipts[0]), float(ipts[1]), float(ipts[2]))
            except Exception:
                pass
        lu = float(s.linear_units) or 1.0
        scale = 1.0 / (lu * 25.4)
        return (float(pos[0]) * scale, float(pos[1]) * scale, float(pos[2]) * scale)

    def _laser_offset_machine(self, s):
        """Saved [LASER_OFFSET] X/Y in machine units.

        QtPlasmaC keeps handler laserOffsetX/Y in the current program units, so
        convert to millimetres first (same rule as the laser offset HAL pins),
        then to machine units (mm on a metric machine, inches on an imperial one)."""
        lx = float(getattr(self.h, "laserOffsetX", 0.0) or 0.0)
        ly = float(getattr(self.h, "laserOffsetY", 0.0) or 0.0)
        try:
            if int(getattr(s, "program_units", 2) or 2) == 1:
                lx *= 25.4
                ly *= 25.4
        except Exception:
            pass
        lu = float(getattr(s, "linear_units", 1.0) or 1.0)
        return (lx * lu, ly * lu)

    def _gl_per_px(self, GL, gx, gy, gz):
        """GL internal units per screen pixel at (gx, gy, gz).
        Inside user_plot(), OpenGL holds the exact active scene matrices for
        both T (ortho) and P (perspective) views."""
        try:
            import preview_goto as _pg
            mv = _pg._flatten_4x4(GL.glGetDoublev(GL.GL_MODELVIEW_MATRIX))
            proj = _pg._flatten_4x4(GL.glGetDoublev(GL.GL_PROJECTION_MATRIX))
            vp = tuple(int(v) for v in GL.glGetIntegerv(GL.GL_VIEWPORT))
            win = _pg.project_point(gx, gy, gz, mv, proj, vp)
            if win is not None:
                p2 = _pg.unproject_point(win[0] + 1.0, win[1], win[2], mv, proj, vp)
                if p2 is not None:
                    d = math.hypot(p2[0] - gx, p2[1] - gy)
                    if d > 1e-9:
                        return d
        except Exception:
            pass
        gg = self.gg
        w = float(gg.winfo_width() if hasattr(gg, "winfo_width") else gg.width())
        if w > 0.0 and hasattr(gg, "distance"):
            return gl_per_pixel_ortho(w, getattr(gg, "distance", 1.0))
        return 0.02

    def _on_gl_user_plot(self):
        try:
            from OpenGL import GL
        except Exception:
            return
        try:
            s = self._stat()
        except Exception:
            return

        lu = float(s.linear_units) or 1.0
        g5x = s.g5x_offset[:3]
        g92 = s.g92_offset[:3]
        toff = s.tool_offset[:3]
        rot = float(s.rotation_xy or 0.0)
        z_work_gl = (float(g5x[2]) + float(g92[2]) + float(toff[2])) / (lu * 25.4)

        GL.glPushAttrib(GL.GL_ENABLE_BIT | GL.GL_LINE_BIT | GL.GL_POINT_BIT | GL.GL_CURRENT_BIT | GL.GL_COLOR_BUFFER_BIT)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_LIGHTING)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

        try:
            # 1. Saved fixtures (machine coordinates, muted steel blue #5A7FA8, 2 px solid)
            if self.fixtures:
                GL.glLineWidth(2.0)
                GL.glColor4f(COLOR_FIXTURE_RGB[0], COLOR_FIXTURE_RGB[1], COLOR_FIXTURE_RGB[2], 0.95)
                for fx in self.fixtures:
                    pts = fx.get("points") or []
                    if len(pts) < 2:
                        continue
                    mode = GL.GL_LINE_LOOP if fx.get("closed") else GL.GL_LINE_STRIP
                    GL.glBegin(mode)
                    for mx, my in pts:
                        gx, gy = machine_to_gl_xy(mx, my, lu)
                        GL.glVertex3f(gx, gy, z_work_gl)
                    GL.glEnd()

            # 2. LightBurn STOCK layer (work coordinates -> machine -> GL, dim grey #8A9A90)
            if self.stock_items:
                # Compute hatch spacing (~10 screen px, clamped in GL units so it looks clean at any zoom)
                gpp_ref = self._gl_per_px(GL, 0.0, 0.0, z_work_gl)
                hatch_spacing_gl = max(0.05, 10.0 * gpp_ref)

                for item in self.stock_items:
                    pts = item.get("points") or []
                    if len(pts) < 2:
                        continue
                    gl_pts = []
                    for wx, wy in pts:
                        mx, my = work_to_machine_xy(wx, wy, g5x, g92, toff, rot)
                        gl_pts.append(machine_to_gl_xy(mx, my, lu))

                    if item.get("kind") == "void" and item.get("closed") and len(gl_pts) >= 3:
                        # Subtle 45-deg hatch inside used/void area
                        hsegs = clip_hatch_to_polygon(gl_pts, hatch_spacing_gl, angle_deg=45.0)
                        if hsegs:
                            GL.glLineWidth(1.1)
                            GL.glColor4f(COLOR_STOCK_RGB[0], COLOR_STOCK_RGB[1], COLOR_STOCK_RGB[2], 0.38)
                            GL.glBegin(GL.GL_LINES)
                            for p1, p2 in hsegs:
                                GL.glVertex3f(p1[0], p1[1], z_work_gl)
                                GL.glVertex3f(p2[0], p2[1], z_work_gl)
                            GL.glEnd()

                    # Outline (both borders and voids)
                    GL.glLineWidth(1.8)
                    GL.glColor4f(COLOR_STOCK_RGB[0], COLOR_STOCK_RGB[1], COLOR_STOCK_RGB[2], 0.92)
                    mode = GL.GL_LINE_LOOP if item.get("closed") else GL.GL_LINE_STRIP
                    GL.glBegin(mode)
                    for gx, gy in gl_pts:
                        GL.glVertex3f(gx, gy, z_work_gl)
                    GL.glEnd()

            # 3. Live laser crosshair (red #FF3B3B, thin 1.2 px, no ring, only when offset configured)
            tx_gl, ty_gl, tz_gl = self._torch_position_gl(s)
            gpp = self._gl_per_px(GL, tx_gl, ty_gl, tz_gl)

            lx_off, ly_off = self._laser_offset_machine(s)
            if lx_off != 0.0 or ly_off != 0.0:
                # QtPlasmaC stores [LASER_OFFSET] as the machine move that puts
                # the laser where the torch is, so the laser is at torch - offset.
                d_lx, d_ly = machine_to_gl_xy(-lx_off, -ly_off, lu)
                lx_gl = tx_gl + d_lx
                ly_gl = ty_gl + d_ly
                l_arm = 20.0 * gpp
                l_gap = 3.0 * gpp
                GL.glLineWidth(1.2)
                GL.glColor4f(COLOR_LASER_RGB[0], COLOR_LASER_RGB[1], COLOR_LASER_RGB[2], 0.95)
                GL.glBegin(GL.GL_LINES)
                GL.glVertex3f(lx_gl - l_arm, ly_gl, tz_gl)
                GL.glVertex3f(lx_gl - l_gap, ly_gl, tz_gl)
                GL.glVertex3f(lx_gl + l_gap, ly_gl, tz_gl)
                GL.glVertex3f(lx_gl + l_arm, ly_gl, tz_gl)
                GL.glVertex3f(lx_gl, ly_gl - l_arm, tz_gl)
                GL.glVertex3f(lx_gl, ly_gl - l_gap, tz_gl)
                GL.glVertex3f(lx_gl, ly_gl + l_gap, tz_gl)
                GL.glVertex3f(lx_gl, ly_gl + l_arm, tz_gl)
                GL.glEnd()
                GL.glPointSize(3.0)
                GL.glBegin(GL.GL_POINTS)
                GL.glVertex3f(lx_gl, ly_gl, tz_gl)
                GL.glEnd()

            # 4. Live torch crosshair (phosphor green #00FF66, 28 px arms + 6 px ring + center dot)
            t_arm = 28.0 * gpp
            t_ring = 6.0 * gpp
            t_gap = 4.0 * gpp
            GL.glLineWidth(2.0)
            GL.glColor4f(COLOR_TORCH_RGB[0], COLOR_TORCH_RGB[1], COLOR_TORCH_RGB[2], 1.0)
            # Ring
            GL.glBegin(GL.GL_LINE_LOOP)
            for k in range(32):
                a = 2.0 * math.pi * k / 32.0
                GL.glVertex3f(tx_gl + t_ring * math.cos(a), ty_gl + t_ring * math.sin(a), tz_gl)
            GL.glEnd()
            # Arms
            GL.glBegin(GL.GL_LINES)
            GL.glVertex3f(tx_gl - t_arm, ty_gl, tz_gl)
            GL.glVertex3f(tx_gl - t_gap, ty_gl, tz_gl)
            GL.glVertex3f(tx_gl + t_gap, ty_gl, tz_gl)
            GL.glVertex3f(tx_gl + t_arm, ty_gl, tz_gl)
            GL.glVertex3f(tx_gl, ty_gl - t_arm, tz_gl)
            GL.glVertex3f(tx_gl, ty_gl - t_gap, tz_gl)
            GL.glVertex3f(tx_gl, ty_gl + t_gap, tz_gl)
            GL.glVertex3f(tx_gl, ty_gl + t_arm, tz_gl)
            GL.glEnd()
            # Crisp center dot matching stock tool pixel
            GL.glPointSize(3.5)
            GL.glBegin(GL.GL_POINTS)
            GL.glVertex3f(tx_gl, ty_gl, tz_gl)
            GL.glEnd()
        except Exception as exc:
            if not getattr(self, "_draw_error_logged", False):
                self._draw_error_logged = True
                try:
                    self.STATUS.emit("update-machine-log", "Preview Overlay draw error: {}".format(exc), "TIME")
                except Exception:
                    pass
        finally:
            GL.glPopAttrib()
