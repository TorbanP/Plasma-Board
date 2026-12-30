# qtplasmac_custom.py - ArcRunner setup pack (QtPlasmaC 2.9.10)
#
# QtPlasmaC runs this file once at startup, inside the screen, BEFORE it reads
# the user buttons. That makes it the right place to create two extra GUI HAL
# output pins that a "toggle-halpin" user button can switch:
#
#   qtplasmac.laser_touch   flipped by the slot 14 TORCH MODE / LASER MODE button
#   qtplasmac.units_toggle  flipped by the UNITS MM / UNITS INCH button that
#                           user_periodic.py puts in the DRO top bar
#
# Why not qtplasmac.ext_out_0 / ext_out_1? Those are already used by the
# WATER UP (slot 11) and WATER DOWN (slot 12) buttons.
#
# QtPlasmaC 2.9.10 does not understand the ";; ALT LABEL" syntax (that arrived
# in 2.10), so the button text is changed by user_periodic.py instead.
#
# arcrunner_postgui.hal turns each flip of laser_touch into a change of the
# shared Torch/Laser mode latch, which also feeds motion.digital-in-00.

self.laserTouchPin = self.h.newpin('laser_touch', hal.HAL_BIT, hal.HAL_OUT)
self.unitsTogglePin = self.h.newpin('units_toggle', hal.HAL_BIT, hal.HAL_OUT)

# ---- ArcRunner toggle-halpin fix ----
# When a "toggle-halpin" user button is pressed, QtPlasmaC 2.9.10 runs
# invert_pin_state(). For qtplasmac.ext_out_0..2 (WATER UP / WATER DOWN /
# AUTO DRAIN) it flips the pin through the screen's own pin object, which is
# allowed for an OUT pin. For every other pin it calls hal.set_p(), and HAL
# refuses to write an OUT pin ("pin ... is not writable"). That is why
# UNITS MM and TORCH MODE showed:
#   HAL Pin Error: Invalid code for user button 14, failed to toggle HAL pin:
#   qtplasmac.units_toggle pin not writable.
# The pins must stay OUT pins: qtplasmac.laser_touch drives the signal that
# feeds the mode latch in arcrunner_postgui.hal, and an input pin cannot.
# So this wraps invert_pin_state(): our two pins are flipped through their own
# pin objects (same way QtPlasmaC flips ext_out_0..2), and every other pin is
# handed to QtPlasmaC's original invert_pin_state() unchanged.
#
# Note: QtPlasmaC runs this file with exec() inside a function, so names set
# here are not visible later inside a nested function. Everything the wrapper
# needs is therefore stored on self and looked up through default arguments.
self.arcrunnerOrigInvert = self.invert_pin_state
self.arcrunnerOwnPins = {
    'qtplasmac.laser_touch': self.laserTouchPin,
    'qtplasmac.units_toggle': self.unitsTogglePin,
}

def _arcrunner_invert_pin_state(halpin, _self=self):
    pin = _self.arcrunnerOwnPins.get(halpin)
    if pin is None:
        return _self.arcrunnerOrigInvert(halpin)
    pin.set(not pin.get())
    _self.set_button_color()

self.invert_pin_state = _arcrunner_invert_pin_state
# ---- end ArcRunner toggle-halpin fix ----

# ---- ArcRunner BAND FRAME ----
# BAND FRAME traces a rubber-band outline (the convex hull) around the cut paths
# of the loaded program, instead of the rectangle that BOX FRAME traces.
#
# QtPlasmaC 2.9.10 allows only one "framing" user button, so BAND FRAME uses the
# external code %./band_frame.py (a no-op script). Its press is caught by
# user_periodic.py, which calls arcrunnerBandPressed. That sets a flag and calls
# QtPlasmaC's own frame_job(). frame_job() is reused unchanged, so the laser
# offset, the laser-out-of-bounds fallback to the torch, safe Z, feed, units
# handling, XY rotation and axis-limit checks all still apply.
#
# While that call runs, two things are swapped in:
#   - bounds_check() still checks the stock rectangle limits, but returns the
#     hull points (same coordinate frame, same rotation) instead of the 4 box corners.
#   - ACTION.CALL_MDI() swaps the 4 rectangle sides for G1 moves along the hull.
# If the hull cannot be built, the stock rectangle is traced and an operator
# message says so.
#
# Where the outline comes from: the loaded program is interpreted again with
# LinuxCNC's gcode parser (the same one the preview uses), which records every
# feed move (G1/G2/G3) with the spindle/torch state. Only feed moves made while
# the torch is on (spindle state 3 or 4, after M3/M4, before M5) are used;
# rapids and the final return to origin are left out. Arcs are split into short
# segments. Each arc segment midpoint is moved out onto the arc, and a little
# past it, so the hull encloses the arc itself.
# Parser coordinates are absolute machine coordinates in inches, the same frame
# as the preview extents behind gcodeProps x_zero_rxy / y_zero_rxy, taken at
# zero rotation. They are unrotated around the work offset like
# glcanon.unrotate_preview(), converted to the GUI units, then laser offset and
# XY rotation are applied exactly as bounds_check() and rotate_frame() do.
#
# Note: QtPlasmaC runs this file with exec() inside a function, so functions
# defined here cannot see other names defined here. Every helper is stored on
# self and called through self.
import math as _ar_math
import time as _ar_time

self.arcrunnerBand = {'active': False, 'points': None, 'queue': [], 'slot': None, 'hooked': False,
                      'started': False, 'g1left': 0, 'frame_busy': False, 'frame_t0': 0.0}
self.arcrunnerMath = _ar_math
self.arcrunnerTime = _ar_time


def _ar_band_button(_self=self):
    """Slot number of the BAND FRAME button, found by its code."""
    try:
        codes = _self.iniButtonCodes
    except Exception:
        return None
    for n in range(1, len(codes)):
        if 'band_frame.py' in (codes[n] or '').lower():
            return n
    return None


def _ar_parse_program(path, ini_path, _self=self):
    """Interpret the program with the preview parser; return canon or raise."""
    import gcode
    import linuxcnc
    import os
    import shutil
    import tempfile
    from rs274 import glcanon, interpret

    class _ArProgress:
        def update(self, *a):
            pass

        def nextphase(self, *a):
            pass

    class _BandCanon(glcanon.GLCanon, interpret.StatMixin):
        def __init__(self, stat):
            glcanon.GLCanon.__init__(self, {}, 'xyz')
            interpret.StatMixin.__init__(self, stat, 0)
            self.progress = _ArProgress()
            self.moves = []      # (start, end, torch_on[, arc_center])
            self.torch = False

        def next_line(self, state):
            glcanon.GLCanon.next_line(self, state)
            # spindle: 3 = M3, 4 = M4 (torch on), 5 = M5 (torch off)
            self.torch = state.spindle in (3, 4)

        def straight_feed(self, *args):
            start = tuple(self.lo)
            glcanon.GLCanon.straight_feed(self, *args)
            self.moves.append((start, tuple(self.lo), self.torch))

        def arc_feed(self, *args):
            start = tuple(self.lo)
            before = len(self.arcfeed)
            # args: end_x, end_y, center_x, center_y in program coordinates
            center = None
            try:
                cx, cy = float(args[2]), float(args[3])
                # rotate_and_translate maps program XY to the recorded coordinates
                c = self.rotate_and_translate(cx, cy, 0, 0, 0, 0, 0, 0, 0)
                center = (c[0], c[1])
            except Exception:
                center = None
            glcanon.GLCanon.arc_feed(self, *args)
            segs = self.arcfeed[before:]
            if segs:
                for _ln, s, e, _f, _t in segs:
                    self.moves.append((tuple(s), tuple(e), self.torch, center))
            else:
                self.moves.append((start, tuple(self.lo), self.torch, center))

    stat = linuxcnc.stat()
    stat.poll()
    ini = linuxcnc.ini(ini_path)
    param = ini.find('RS274NGC', 'PARAMETER_FILE') if ini else None
    tmpdir = tempfile.mkdtemp(prefix='arcrunner_band_')
    try:
        tmp_param = os.path.join(tmpdir, os.path.basename(param or 'linuxcnc.var'))
        if param:
            if not os.path.isabs(param):
                param = os.path.join(os.path.dirname(ini_path), param)
            if os.path.isfile(param):
                shutil.copy(param, tmp_param)
        canon = _BandCanon(stat)
        canon.parameter_file = tmp_param
        unitcode = 'G%d' % (20 + (stat.linear_units == 1))
        # The preview parser does not know QtPlasmaC's M190 material change or
        # M66 wait. Comment those lines in a temporary copy so BAND FRAME can
        # still read the cut moves. The loaded program itself is not changed.
        parse_path = path
        try:
            with open(path, 'r', errors='replace') as _pf:
                _src = _pf.readlines()
            _changed = False
            _out = []
            for _ln in _src:
                _st = _ln.lstrip()
                _up = _st.upper()
                if _up.startswith('M190') or _up.startswith('M66'):
                    _out.append('(' + _ln.strip() + ')\n')
                    _changed = True
                else:
                    _out.append(_ln)
            if _changed:
                parse_path = os.path.join(tmpdir, 'band_parse.ngc')
                with open(parse_path, 'w') as _pf:
                    _pf.writelines(_out)
        except Exception:
            parse_path = path
        result, seq = gcode.parse(parse_path, canon, unitcode, '')
        if result > gcode.MIN_ERROR:
            raise RuntimeError('program could not be interpreted (line {})'.format(seq))
        return canon
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _ar_unrotate(pt, cx, cy, angle_deg, _m=_ar_math):
    """Undo the XY rotation around (cx, cy), like glcanon.unrotate_preview()."""
    a = _m.radians(-angle_deg)
    c, s = _m.cos(a), _m.sin(a)
    x, y = pt[0] - cx, pt[1] - cy
    return (x * c - y * s + cx, x * s + y * c + cy)


def _ar_hull(points):
    """Convex hull (Andrew monotone chain), counter-clockwise, no repeated end."""
    pts = sorted(set((round(p[0], 6), round(p[1], 6)) for p in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _ar_simplify_outer(hull, max_points=32, _m=_ar_math):
    """Reduce hull vertices without cutting inside: a removed vertex is replaced
    by the crossing of the lines of its two neighbouring edges, which lies
    outside the hull. Collinear vertices are simply dropped."""
    h = list(hull)

    def line_cross(p1, p2, p3, p4):
        d1 = (p2[0] - p1[0], p2[1] - p1[1])
        d2 = (p4[0] - p3[0], p4[1] - p3[1])
        den = d1[0] * d2[1] - d1[1] * d2[0]
        if abs(den) < 1e-12:
            return None
        t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / den
        return (p1[0] + t * d1[0], p1[1] + t * d1[1])

    changed = True
    while changed and len(h) > 3:
        changed = False
        for i in range(len(h)):
            a, b, c = h[i - 1], h[i], h[(i + 1) % len(h)]
            cr = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            base = _m.hypot(c[0] - a[0], c[1] - a[1]) or 1.0
            if abs(cr) / base < 1e-6:
                del h[i]
                changed = True
                break
    while len(h) > max_points and len(h) > 3:
        best = None
        n = len(h)
        for i in range(n):
            a, b, c, d = h[i - 2], h[i - 1], h[i], h[(i + 1) % n]
            x = line_cross(a, b, c, d)
            if x is None:
                continue
            if (x[0] - b[0]) * (b[0] - a[0]) + (x[1] - b[1]) * (b[1] - a[1]) < -1e-9:
                continue
            if (c[0] - x[0]) * (d[0] - c[0]) + (c[1] - x[1]) * (d[1] - c[1]) < -1e-9:
                continue
            added = abs((x[0] - b[0]) * (c[1] - b[1]) - (x[1] - b[1]) * (c[0] - b[0])) / 2.0
            if best is None or added < best[0]:
                best = (added, i, x)
        if best is None:
            break
        _added, i, x = best
        prev = (i - 1) % n
        h[prev] = x
        del h[i]
    return h


def _ar_band_outline(_self=self):
    """Hull of the cutting moves in absolute machine coordinates at zero
    rotation, in inches (parser internal units). Returns list of (x, y)."""
    import linuxcnc
    m = _self.arcrunnerMath
    st = linuxcnc.stat()
    st.poll()
    path = st.file
    if not path:
        raise RuntimeError('no program loaded')
    ini_path = getattr(st, 'ini_filename', '') or _self.PATHS.INI_PATH
    canon = _self.arcrunnerParseProgram(path, ini_path, _self)
    rot = st.rotation_xy
    gx, gy = st.g5x_offset[0], st.g5x_offset[1]
    pts = []
    for mv in canon.moves:
        s, e, on = mv[0], mv[1], mv[2]
        if not on:
            continue
        if abs(e[0] - s[0]) < 1e-9 and abs(e[1] - s[1]) < 1e-9:
            continue  # Z-only move (pierce / retract)
        for p in (s, e):
            pts.append(_self.arcrunnerUnrotate(p, gx, gy, rot))
        if len(mv) > 3 and mv[3] is not None:
            # arc segment: put a point on the arc at the chord middle, pushed
            # out by the sagitta of half the segment, so the hull covers the arc
            cx, cy = mv[3]
            mx, my = (s[0] + e[0]) / 2.0, (s[1] + e[1]) / 2.0
            r = m.hypot(s[0] - cx, s[1] - cy)
            d = m.hypot(mx - cx, my - cy)
            if r > 1e-9 and d > 1e-9:
                half = m.hypot(mx - s[0], my - s[1]) / 2.0
                sag = r - m.sqrt(max(r * r - half * half, 0.0))
                k = (r + sag + 0.0004) / d   # 0.0004 inch ~ 0.01 mm
                pts.append(_self.arcrunnerUnrotate((cx + (mx - cx) * k, cy + (my - cy) * k), gx, gy, rot))
    if len(pts) < 3:
        raise RuntimeError('no cutting moves found')
    hull = _self.arcrunnerHull(pts)
    if len(hull) < 3:
        raise RuntimeError('cutting moves are in a straight line')
    return _self.arcrunnerSimplify(hull)


def _ar_band_frame_points(xOffset, yOffset, _self=self):
    """Hull points as frame points: [start, p1, p2, ..., p1], rotated like
    rotate_frame(), in the GUI units. Also returns the hull extents."""
    import linuxcnc
    m = _self.arcrunnerMath
    hull = _self.arcrunnerBandOutline(_self)
    scale = 25.4 if _self.units == 'mm' else 1.0   # parser units are inches
    st = linuxcnc.stat()
    st.poll()
    xStart = st.g5x_offset[0] + xOffset
    yStart = st.g5x_offset[1] + yOffset
    coords = [[xStart, yStart]]
    for x, y in hull:
        coords.append([round(x * scale + xOffset, 5), round(y * scale + yOffset, 5)])
    coords.append(list(coords[1]))
    angle = m.radians(st.rotation_xy)
    c, s = m.cos(angle), m.sin(angle)
    out = [coords[0]]
    for x, y in coords[1:]:
        tx, ty = x - xStart, y - yStart
        out.append([(tx * c) - (ty * s) + xStart, (tx * s) + (ty * c) + yStart])
    xs = [p[0] for p in out[1:]]
    ys = [p[1] for p in out[1:]]
    return out, min(xs), min(ys), max(xs), max(ys)


def _ar_bounds_check(boundsType, xOffset, yOffset, _self=self):
    res = _self.arcrunnerOrigBounds(boundsType, xOffset, yOffset)
    band = _self.arcrunnerBand
    if not band['active'] or 'framing' not in boundsType:
        return res
    try:
        pts, xMin, yMin, xMax, yMax = _self.arcrunnerBandFramePoints(xOffset, yOffset, _self)
        if len(pts) < 5:
            raise RuntimeError('outline has too few points')
        band['points'] = pts
        msgList, units, box = res
        # Check the hull's own extents. The simplified hull can sit slightly
        # outside the stock rectangle, and the rectangle also includes rapids
        # that the band path does not trace.
        msgList = []
        _self.boundsError[boundsType] = False
        if xMin < _self.xMin:
            msgList.extend(['X', 'MIN', '{:0.2f}'.format(float(_self.xMin - xMin))])
            _self.boundsError[boundsType] = True
        if xMax > _self.xMax:
            msgList.extend(['X', 'MAX', '{:0.2f}'.format(float(xMax - _self.xMax))])
            _self.boundsError[boundsType] = True
        if yMin < _self.yMin:
            msgList.extend(['Y', 'MIN', '{:0.2f}'.format(float(_self.yMin - yMin))])
            _self.boundsError[boundsType] = True
        if yMax > _self.yMax:
            msgList.extend(['Y', 'MAX', '{:0.2f}'.format(float(yMax - _self.yMax))])
            _self.boundsError[boundsType] = True
        return msgList, units, pts
    except Exception as err:
        band['points'] = None
        try:
            STATUS.emit('error', linuxcnc.OPERATOR_ERROR,
                        'BAND FRAME: could not build the rubber-band outline ({}). Using the box frame instead.'.format(err))
        except Exception:
            pass
        return res


def _ar_call_mdi(cmd, _self=self):
    band = _self.arcrunnerBand
    orig = _self.arcrunnerOrigCallMdi
    pts = band['points']
    if not band['active'] or not pts:
        return orig(cmd)
    c = ' '.join(str(cmd).split()).upper()
    if c.startswith('G53 G0 X') and not band['started']:
        # rapid to the first hull point, then queue the rest of the outline
        band['started'] = True
        band['queue'] = list(pts[2:])
        band['g1left'] = 4
        return orig('G53 G0 X{:0.2f} Y{:0.2f}'.format(pts[1][0], pts[1][1]))
    if band['started'] and c.startswith('G53 G1 X') and band['g1left'] > 0:
        band['g1left'] -= 1
        if not band['queue']:
            return None   # outline already finished; drop the stock rectangle side
        feed = ''
        if ' F' in c:
            feed = ' F' + c.split(' F', 1)[1].strip()
        p = band['queue'].pop(0)
        return orig('G53 G1 X{:0.2f} Y{:0.2f}{}'.format(p[0], p[1], feed))
    if band['started'] and c.startswith('G0 X0 Y0'):
        rest = band['queue']
        band['queue'] = []
        for p in rest:
            orig('G53 G1 X{:0.2f} Y{:0.2f}'.format(p[0], p[1]))
        band['started'] = False
        return orig(cmd)
    return orig(cmd)


def _ar_laser_mode():
    """True when the shared ArcRunner latch is in LASER MODE."""
    try:
        return bool(hal.get_value('arcrunner.mode.out'))
    except Exception:
        try:
            return bool(hal.get_value('qtplasmac.laser_touch'))
        except Exception:
            return False


def _ar_frame_job(state, _self=self):
    """BOX FRAME and BAND FRAME follow TORCH MODE / LASER MODE.

    Stock frame_job() applies the laser offset whenever the LASER button is
    visible, and that button stays visible whenever a laser offset is set,
    even in TORCH MODE. In TORCH MODE the laser button is hidden only while
    frame_job() runs, so both frame buttons trace with the torch and no
    offset. In LASER MODE the stock path is left alone, including the
    out-of-bounds fallback to the torch.
    """
    band = _self.arcrunnerBand
    band['queue'] = []
    band['started'] = False
    band['g1left'] = 0
    band['frame_busy'] = False
    band['frame_t0'] = _self.arcrunnerTime.monotonic()
    laser = _self.w['laser']
    hide_laser = False
    try:
        if laser.isVisible() and not _self.arcrunnerLaserMode():
            laser.hide()
            hide_laser = True
        return _self.arcrunnerOrigFrameJob(state)
    finally:
        if hide_laser:
            laser.show()
        band['active'] = False
        band['points'] = None
        band['queue'] = []
        band['started'] = False
        band['frame_t0'] = _self.arcrunnerTime.monotonic()


def _ar_band_pressed(_self=self):
    band = _self.arcrunnerBand
    n = band['slot']
    if n is None:
        return
    btn = _self.w['button_{}'.format(n)]
    if not btn.isEnabled():
        return
    band['active'] = True
    band['points'] = None
    band['queue'] = []
    band['started'] = False
    _self.frame_job(True)


self.arcrunnerParseProgram = _ar_parse_program
self.arcrunnerUnrotate = _ar_unrotate
self.arcrunnerHull = _ar_hull
self.arcrunnerSimplify = _ar_simplify_outer
self.arcrunnerBandOutline = _ar_band_outline
self.arcrunnerBandFramePoints = _ar_band_frame_points
self.arcrunnerOrigBounds = self.bounds_check
self.arcrunnerOrigFrameJob = self.frame_job
self.arcrunnerOrigCallMdi = ACTION.CALL_MDI
self.bounds_check = _ar_bounds_check
self.frame_job = _ar_frame_job
ACTION.CALL_MDI = _ar_call_mdi
def _ar_motion_type_changed(value, _self=self):
    """Hold off stock QtPlasmaC's switch to MANUAL mode on motion_type == 0
    while a frame or queued MDI sequence is active. Between queued MDI moves
    (safe-Z lift, rapid to first corner, short hull edges at high FRAME SPEED)
    motion_type can briefly drop to 0; calling SET_MANUAL_MODE() then aborts
    the remaining MDI queue (mdi_execute_abort)."""
    if value == 0:
        if getattr(_self, 'framing', False):
            return
        try:
            if getattr(STATUS.stat, 'queued_mdi_commands', 0) > 0:
                return
        except Exception:
            pass
    return _self.arcrunnerOrigMotionTypeChanged(value)


def _ar_interp_idle(obj, _self=self):
    """Do not switch back to MANUAL mode while queued MDI moves are still
    pending or a frame has just been queued."""
    try:
        if getattr(STATUS.stat, 'queued_mdi_commands', 0) > 0:
            return
    except Exception:
        pass
    band = _self.arcrunnerBand
    if getattr(_self, 'framing', False) and not band['frame_busy']:
        if (_self.arcrunnerTime.monotonic() - band['frame_t0']) < 1.5:
            return
    return _self.arcrunnerOrigInterpIdle(obj)


def _ar_update_periodic(_self=self):
    """Keep stock update_periodic() from ending self.framing before queued
    MDI moves have actually started and drained."""
    band = _self.arcrunnerBand
    if getattr(_self, 'framing', False):
        try:
            idle = STATUS.is_interp_idle()
            queued = getattr(STATUS.stat, 'queued_mdi_commands', 0)
            mtype = getattr(STATUS.stat, 'motion_type', 0)
        except Exception:
            idle, queued, mtype = True, 0, 0
        if (not idle) or queued > 0 or mtype != 0:
            band['frame_busy'] = True
        still_starting = (not band['frame_busy']) and (
            (_self.arcrunnerTime.monotonic() - band['frame_t0']) < 1.5
        )
        if queued > 0 or mtype != 0 or still_starting:
            _self.framing = False
            try:
                return _self.arcrunnerOrigUpdatePeriodic()
            finally:
                _self.framing = True
    else:
        band['frame_busy'] = False
    return _self.arcrunnerOrigUpdatePeriodic()


self.arcrunnerBandPressed = _ar_band_pressed
self.arcrunnerLaserMode = _ar_laser_mode
self.arcrunnerBandButton = _ar_band_button
if hasattr(self, 'motion_type_changed'):
    self.arcrunnerOrigMotionTypeChanged = self.motion_type_changed
    self.motion_type_changed = _ar_motion_type_changed
if hasattr(self, 'interp_idle'):
    self.arcrunnerOrigInterpIdle = self.interp_idle
    self.interp_idle = _ar_interp_idle
if hasattr(self, 'update_periodic'):
    self.arcrunnerOrigUpdatePeriodic = self.update_periodic
    self.update_periodic = _ar_update_periodic
# ---- end ArcRunner BAND FRAME ----

# ---- ArcRunner laser offset pins and shutdown wording ----
# Two HAL float outputs carry the saved [LASER_OFFSET] in millimetres.
# arcrunner_postgui.hal wires them to motion.analog-in-00 (X) and
# motion.analog-in-01 (Y), which the gamepad subroutines read with M66 E0 / E1.
# user_periodic.py refreshes the pins about every 100 ms, so a new value saved
# with SETTINGS -> SET OFFSETS is picked up in the same session.
self.arcrunnerLaserOffsetXPin = self.h.newpin('laser_offset_x', hal.HAL_FLOAT, hal.HAL_OUT)
self.arcrunnerLaserOffsetYPin = self.h.newpin('laser_offset_y', hal.HAL_FLOAT, hal.HAL_OUT)
try:
    self.arcrunnerLaserOffsetXPin.set(float(self.laserOffsetX))
    self.arcrunnerLaserOffsetYPin.set(float(self.laserOffsetY))
except Exception:
    pass

# The shutdown confirmation is built inside QtPlasmaC's closeEvent and shown by
# dialog_show_yesno(). Wrap that dialog and replace QtPlasmaC with ArcRunner in
# the title and the message. The confirmation itself stays enabled.
self.arcrunnerOrigYesNo = self.dialog_show_yesno

def _arcrunner_dialog_show_yesno(icon, title, error, *args, _self=self, **kwargs):
    try:
        if isinstance(title, str):
            title = title.replace('QtPlasmaC', 'ArcRunner')
        if isinstance(error, str):
            error = error.replace('QtPlasmaC', 'ArcRunner')
    except Exception:
        pass
    # Laser framing out of bounds: say which way and how far to move the part,
    # and offer torch framing for this run only, or cancel. The mode latch is
    # not changed.
    try:
        if isinstance(error, str) and 'due to laser offset' in error and isinstance(title, str) and 'Axis Limit' in title:
            import re
            hits = re.findall(r'([XY]) portion of move would exceed the (minimum|maximum) limit by ([0-9.]+)\s*(\w+)', error)
            lines = []
            by_axis = {}
            for axis, side, amount, units in hits:
                by_axis.setdefault(axis, []).append((side, amount, units))
                lines.append('{} laser path would exceed the {} limit by {} {}.'.format(axis, side, amount, units))
            moves = []
            for axis, items in by_axis.items():
                sides = {side for side, amount, units in items}
                if 'minimum' in sides and 'maximum' in sides:
                    moves.append('The laser path is longer than the {} axis travel, so moving the part cannot make laser framing fit.'.format(axis))
                    continue
                side, amount, units = items[0]
                if axis == 'Y' and side == 'minimum':
                    direction = 'up (+Y)'
                elif axis == 'Y' and side == 'maximum':
                    direction = 'down (-Y)'
                elif axis == 'X' and side == 'minimum':
                    direction = 'right (+X)'
                else:
                    direction = 'left (-X)'
                moves.append('Move the part {} by at least {} {} so laser framing fits.'.format(direction, amount, units))
            if moves:
                error = '\n' + '\n'.join(lines + [''] + moves) + '\n\nFrame with the torch instead for this run, or cancel.\n'
                args = ('USE TORCH', 'CANCEL') + tuple(args[2:])
    except Exception:
        pass
    return _self.arcrunnerOrigYesNo(icon, title, error, *args, **kwargs)

self.dialog_show_yesno = _arcrunner_dialog_show_yesno
# ---- end ArcRunner laser offset pins and shutdown wording ----

# ---- ArcRunner hide the VM realtime-delay popup ----
# QtPlasmaC sets self.virtualMachine only when the DMI product name contains
# "virtual" or "vmware". This QEMU VM reports "Standard PC (Q35 + ICH9, 2009)",
# so the stock check misses it and the "Unexpected realtime delay" operator
# error is shown. Mark the machine as virtual only when it really is a VM
# (QEMU/KVM vendor, or systemd-detect-virt). Real hardware is left unchanged.
try:
    _ar_vm = False
    try:
        with open('/sys/class/dmi/id/sys_vendor', 'r') as _f:
            _vendor = _f.read().strip().lower()
        if 'qemu' in _vendor or 'kvm' in _vendor:
            _ar_vm = True
    except Exception:
        pass
    if not _ar_vm:
        try:
            import subprocess as _ar_sp
            _det = _ar_sp.run(['systemd-detect-virt'], capture_output=True, text=True, timeout=2)
            _kind = (_det.stdout or '').strip().lower()
            if _det.returncode == 0 and _kind and _kind != 'none':
                _ar_vm = True
        except Exception:
            pass
    if _ar_vm:
        self.virtualMachine = True
except Exception:
    pass
# ---- end ArcRunner hide the VM realtime-delay popup ----

# ---- ArcRunner plasma machine selector ----
# Loads MachineSelectorController from machine_selector.py BEFORE duty_cycle,
# tip_change, and kerf_review so the saved active machine profile in PREFS is
# already active when those controllers initialize.
# Adds the PLASMA MACHINE button in SETTINGS -> UTILITIES above SET OFFSETS.
# user_periodic.py calls self.arcrunnerMachineSelector.tick() every ~100 ms.
try:
    import os as _ar_ms_os
    import sys as _ar_ms_sys
    _ar_ms_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_ms_os.getcwd()
    if _ar_ms_dir and _ar_ms_dir not in _ar_ms_sys.path:
        _ar_ms_sys.path.insert(0, _ar_ms_dir)
    import machine_selector as _ar_ms_mod
    self.arcrunnerMachineSelector = _ar_ms_mod.MachineSelectorController(self, STATUS, linuxcnc)
except Exception as _ar_ms_err:
    self.arcrunnerMachineSelector = None
    try:
        STATUS.emit('update-machine-log', 'Plasma machine selector init error: {}'.format(_ar_ms_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner plasma machine selector ----

# ---- ArcRunner plasma duty-cycle limiter ----
# Creates qtplasmac.duty_hold (HAL_BIT OUT) and initializes DutyCycleController
# from duty_cycle.py. user_periodic.py calls self.arcrunnerDuty.tick() every ~100 ms.
# arcrunner_postgui.hal wires qtplasmac.duty_hold into the pre-pierce HAL gate.
try:
    import os as _ar_duty_os
    import sys as _ar_duty_sys
    _ar_duty_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_duty_os.getcwd()
    if _ar_duty_dir and _ar_duty_dir not in _ar_duty_sys.path:
        _ar_duty_sys.path.insert(0, _ar_duty_dir)
    import duty_cycle as _ar_duty_mod
    self.arcrunnerDuty = _ar_duty_mod.DutyCycleController(self, hal, STATUS, linuxcnc)
except Exception as _ar_duty_err:
    self.arcrunnerDuty = None
    try:
        STATUS.emit('update-machine-log', 'Duty-cycle init error: {}'.format(_ar_duty_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner plasma duty-cycle limiter ----

# ---- ArcRunner tip-change reset prompts ----
# Loads TipChangeController from tip_change.py. It offers to reset the
# consumable-life STATISTICS totals after CHANGE TIP and at CYCLE START.
# user_periodic.py calls self.arcrunnerTipChange.tick() every ~100 ms, which
# also reconnects the CYCLE START button to the wrapped run_clicked().
try:
    import os as _ar_tip_os
    import sys as _ar_tip_sys
    _ar_tip_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_tip_os.getcwd()
    if _ar_tip_dir and _ar_tip_dir not in _ar_tip_sys.path:
        _ar_tip_sys.path.insert(0, _ar_tip_dir)
    import tip_change as _ar_tip_mod
    self.arcrunnerTipChange = _ar_tip_mod.TipChangeController(self, hal, STATUS, linuxcnc, ACTION)
except Exception as _ar_tip_err:
    self.arcrunnerTipChange = None
    try:
        STATUS.emit('update-machine-log', 'Tip-change prompt init error: {}'.format(_ar_tip_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner tip-change reset prompts ----

# ---- ArcRunner LightBurn kerf and speed filter (Cut Setup) ----
# Loads KerfController from kerf_review.py. Opens the CUT SETUP dialog when a
# LightBurn file (a comment near the top starting with "LightBurn") is loaded,
# syncs live kerf width and
# lead preferences to /tmp/qtplasmac/arcrunner_kerf_state.json for custom_filter.py,
# and auto-reloads when material or kerf width changes while idle.
# user_periodic.py calls self.arcrunnerKerf.tick() every ~100 ms.
try:
    import os as _ar_kerf_os
    import sys as _ar_kerf_sys
    _ar_kerf_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_kerf_os.getcwd()
    if _ar_kerf_dir and _ar_kerf_dir not in _ar_kerf_sys.path:
        _ar_kerf_sys.path.insert(0, _ar_kerf_dir)
    import kerf_review as _ar_kerf_mod
    self.arcrunnerKerf = _ar_kerf_mod.KerfController(self, hal, STATUS, linuxcnc, ACTION)
except Exception as _ar_kerf_err:
    self.arcrunnerKerf = None
    try:
        STATUS.emit('update-machine-log', 'Kerf filter init error: {}'.format(_ar_kerf_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner LightBurn kerf and speed filter ----

# ---- ArcRunner job time estimate ----
# Loads JobEstimateController from job_estimate.py. Shows "JOB elapsed/total"
# with a small progress bar in the bottom status bar, right after the TIP
# readout. user_periodic.py calls self.arcrunnerJobEstimate.tick() every ~100 ms.
try:
    import os as _ar_job_os
    import sys as _ar_job_sys
    _ar_job_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_job_os.getcwd()
    if _ar_job_dir and _ar_job_dir not in _ar_job_sys.path:
        _ar_job_sys.path.insert(0, _ar_job_dir)
    import job_estimate as _ar_job_mod
    self.arcrunnerJobEstimate = _ar_job_mod.JobEstimateController(self, hal, STATUS, linuxcnc)
except Exception as _ar_job_err:
    self.arcrunnerJobEstimate = None
    try:
        STATUS.emit('update-machine-log', 'Job time estimate init error: {}'.format(_ar_job_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner job time estimate ----

# ---- ArcRunner G-CODE REF and CALC buttons (slots 19 and 20) ----
# QtPlasmaC has already read the .prefs file into self.PREFS when this runs,
# and sets up the user buttons from that in-memory copy afterwards. So fill in
# empty slots 19 and 20 through self.PREFS, which also saves them to disk.
# A slot that already has a name or a code is left alone.
try:
    for _ar_btn_slot, _ar_btn_name, _ar_btn_code in (
            (19, 'G-CODE\\REF', '%./gcode_reference.py'),
            (20, 'CALC', '%/bin/true')):
        _ar_btn_n = self.PREFS.getpref('{} Name'.format(_ar_btn_slot), '', str, 'BUTTONS')
        _ar_btn_c = self.PREFS.getpref('{} Code'.format(_ar_btn_slot), '', str, 'BUTTONS')
        if not (_ar_btn_n or '').strip() and not (_ar_btn_c or '').strip():
            self.PREFS.putpref('{} Name'.format(_ar_btn_slot), _ar_btn_name, str, 'BUTTONS')
            self.PREFS.putpref('{} Code'.format(_ar_btn_slot), _ar_btn_code, str, 'BUTTONS')
        elif (_ar_btn_slot == 20 and (_ar_btn_n or '').strip().upper() == 'SPARE'
              and (_ar_btn_c or '').strip() in ('', '%/bin/true')):
            # Slot 20 was the SPARE placeholder; it is now CALC (shop_calc.py).
            # The no-op external code stays, so the button is always enabled.
            self.PREFS.putpref('20 Name', 'CALC', str, 'BUTTONS')
            self.PREFS.putpref('20 Code', '%/bin/true', str, 'BUTTONS')
except Exception:
    pass
# ---- end ArcRunner G-CODE REF and CALC buttons ----

# ---- ArcRunner CALC button (shop_calc.py) ----
# Slot 20 (CALC) opens LinuxCNC's built-in calculator as a standalone shop
# calculator. CalcController takes over the slot 20 press so the no-op code is
# not run. user_periodic.py calls self.arcrunnerCalc.tick() every ~100 ms.
try:
    import os as _ar_calc_os
    import sys as _ar_calc_sys
    _ar_calc_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_calc_os.getcwd()
    if _ar_calc_dir and _ar_calc_dir not in _ar_calc_sys.path:
        _ar_calc_sys.path.insert(0, _ar_calc_dir)
    import shop_calc as _ar_calc_mod
    self.arcrunnerCalc = _ar_calc_mod.CalcController(self)
except Exception as _ar_calc_err:
    self.arcrunnerCalc = None
    try:
        STATUS.emit('update-machine-log', 'CALC button init error: {}'.format(_ar_calc_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner CALC button ----

# ---- ArcRunner per-axis GO buttons ----
# Loads AxisGotoController from axis_goto.py. It adds a small GO button on each
# visible DRO axis row, just left of that axis's 0 button. GO opens a touch
# number pad and rapids that one axis to the typed work position (G90 G0).
# user_periodic.py calls self.arcrunnerAxisGoto.tick() every ~100 ms.
try:
    import os as _ar_go_os
    import sys as _ar_go_sys
    _ar_go_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_go_os.getcwd()
    if _ar_go_dir and _ar_go_dir not in _ar_go_sys.path:
        _ar_go_sys.path.insert(0, _ar_go_dir)
    import axis_goto as _ar_go_mod
    try:
        _ar_go_action = ACTION
    except NameError:
        _ar_go_action = None
    self.arcrunnerAxisGoto = _ar_go_mod.AxisGotoController(self, hal, STATUS, linuxcnc, _ar_go_action)
except Exception as _ar_go_err:
    self.arcrunnerAxisGoto = None
    try:
        STATUS.emit('update-machine-log', 'Axis GO buttons init error: {}'.format(_ar_go_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner per-axis GO buttons ----

# ---- ArcRunner SHEET ALIGN button (sheet_align.py) ----
# Replaces the stock LASER click flow of the DRO button self.w.laser with the
# ArcRunner sheet alignment: SHEET ALIGN -> SET 1ST POINT -> SET 2ND POINT ->
# RESET ALIGN (amber while the G54 rotation is not 0). See sheet_align.py.
# Loaded the same way as the axis GO buttons above.
try:
    import os as _ar_sa_os
    import sys as _ar_sa_sys
    _ar_sa_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_sa_os.getcwd()
    if _ar_sa_dir and _ar_sa_dir not in _ar_sa_sys.path:
        _ar_sa_sys.path.insert(0, _ar_sa_dir)
    import sheet_align as _ar_sa_mod
    try:
        _ar_sa_action = ACTION
    except NameError:
        _ar_sa_action = None
    self.arcrunnerSheetAlign = _ar_sa_mod.SheetAlignController(self, hal, STATUS, linuxcnc, _ar_sa_action)
except Exception as _ar_sa_err:
    self.arcrunnerSheetAlign = None
    try:
        STATUS.emit('update-machine-log', 'SHEET ALIGN init error: {}'.format(_ar_sa_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner SHEET ALIGN button ----

# ---- ArcRunner preview overlay (preview_overlay.py) ----
# Always-on live torch circle (#FF3B3B) and laser crosshair (#00FF66), LightBurn
# STOCK layer outlines/hatched voids (#8A9A90), and saved table fixtures
# (#5A7FA8, machine coordinates, 10 mm clearance warnings).
# Initialized BEFORE PreviewGotoController so the amber tap-to-go marker
# always draws on top.
try:
    import os as _ar_po_os
    import sys as _ar_po_sys
    _ar_po_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_po_os.getcwd()
    if _ar_po_dir and _ar_po_dir not in _ar_po_sys.path:
        _ar_po_sys.path.insert(0, _ar_po_dir)
    import preview_overlay as _ar_po_mod
    self.arcrunnerPreviewOverlay = _ar_po_mod.PreviewOverlayController(self, hal, STATUS, linuxcnc)
except Exception as _ar_po_err:
    self.arcrunnerPreviewOverlay = None
    try:
        STATUS.emit('update-machine-log', 'Preview Overlay init error: {}'.format(_ar_po_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner preview overlay ----

# ---- ArcRunner preview tap-to-go (preview_goto.py) ----
# Adds a checkable target button under Z in the preview right-edge strip.
# One-shot pick shows a crosshair and a floating MOVE panel at the bottom of
# the preview; machine motion happens only on an explicit amber MOVE press.
try:
    import os as _ar_pg_os
    import sys as _ar_pg_sys
    _ar_pg_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_pg_os.getcwd()
    if _ar_pg_dir and _ar_pg_dir not in _ar_pg_sys.path:
        _ar_pg_sys.path.insert(0, _ar_pg_dir)
    import preview_goto as _ar_pg_mod
    try:
        _ar_pg_action = ACTION
    except NameError:
        _ar_pg_action = None
    self.arcrunnerPreviewGoto = _ar_pg_mod.PreviewGotoController(self, hal, STATUS, linuxcnc, _ar_pg_action)
except Exception as _ar_pg_err:
    self.arcrunnerPreviewGoto = None
    try:
        STATUS.emit('update-machine-log', 'Preview Go-To init error: {}'.format(_ar_pg_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner preview tap-to-go ----

# ---- ArcRunner FRAME SPEED (frame_speed.py) ----
# Adds the FRAME SPEED setting (- / value / +) at the bottom of the GUI SETTINGS
# column on the SETTINGS tab, saved as [ARCRUNNER] FRAME_SPEED in the prefs.
# This file runs before QtPlasmaC sets up the user buttons, so the controller
# wraps self.user_button_setup() and sets self.frFeed from FRAME SPEED after
# every call: at startup and after each user button SAVE or RELOAD.
# BOX FRAME and BAND FRAME both use self.frFeed through frame_job().
# user_periodic.py calls self.arcrunnerFrameSpeed.tick() to follow MM / INCH.
try:
    import os as _ar_fs_os
    import sys as _ar_fs_sys
    _ar_fs_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_fs_os.getcwd()
    if _ar_fs_dir and _ar_fs_dir not in _ar_fs_sys.path:
        _ar_fs_sys.path.insert(0, _ar_fs_dir)
    import frame_speed as _ar_fs_mod
    self.arcrunnerFrameSpeed = _ar_fs_mod.FrameSpeedController(self, STATUS)
except Exception as _ar_fs_err:
    self.arcrunnerFrameSpeed = None
    try:
        STATUS.emit('update-machine-log', 'Frame speed init error: {}'.format(_ar_fs_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner FRAME SPEED ----

# ---- ArcRunner preview cut-parameter readout (param_overlay.py) ----
# Replaces the stock white abbreviation column (FR / PH / PD / CH / KW) in the
# top-left of the preview with one green row of full words and units, e.g.
# "Feed Rate 6325 mm/min    Pierce Height 3.80 mm    ...". Wraps to a second
# row if the preview is too narrow. Stock files are not modified.
try:
    import os as _ar_cpo_os
    import sys as _ar_cpo_sys
    _ar_cpo_dir = getattr(self.PATHS, 'CONFIGPATH', '') or _ar_cpo_os.getcwd()
    if _ar_cpo_dir and _ar_cpo_dir not in _ar_cpo_sys.path:
        _ar_cpo_sys.path.insert(0, _ar_cpo_dir)
    import param_overlay as _ar_cpo_mod
    self.arcrunnerParamOverlay = _ar_cpo_mod.ParamOverlayController(self, STATUS)
except Exception as _ar_cpo_err:
    self.arcrunnerParamOverlay = None
    try:
        STATUS.emit('update-machine-log', 'Cut parameter readout init error: {}'.format(_ar_cpo_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner preview cut-parameter readout ----
