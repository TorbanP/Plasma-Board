# preview_goto.py - ArcRunner safe "tap the preview to go there" controller (QtPlasmaC 2.9.10)
#
# Loaded once at startup by qtplasmac_custom.py. Adds a small checkable target
# button to the preview's right-edge button strip (right under Z in
# preview_buttons / verticalLayout_3, falling back to a top-right overlay on
# gcodegraphics if the strip is not found).
#
# Safety-first one-shot flow:
#   1. Tap the target button to arm a single pick. The preview switches to top
#      view (preserving zoom/pan if already in top view) and shows a status-bar
#      hint. Refuses with an operator error unless on, homed, and idle.
#   2. Tap anywhere on the preview to pick a point. No machine motion happens
#      on pick! A crosshair marker appears at the picked spot (drawn via
#      gcodegraphics.user_plot so it tracks pan and zoom) and a small floating
#      panel appears at the bottom of the preview with the work X/Y coordinates,
#      amber MOVE LASER HERE (when laser offset is configured), amber
#      MOVE TORCH HERE, and CANCEL. Tapping the preview again re-picks.
#   3. A move happens ONLY on an explicit amber button press: checks soft
#      limits in machine coordinates, raises Z to safe height (G53 G0 Z), then
#      rapids XY (G90 G0 X.. Y..) so the chosen head lands on the picked spot,
#      and immediately disarms.
#   4. Auto-disarms on CANCEL, pressing the target button again, 30 s timeout,
#      tab change, program load/run, ESTOP, machine off, or losing homed/idle.

import math

IDLE = 'idle'
ARMED = 'armed'
PICKED = 'picked'

TIMEOUT_MS = 30000
SAFE_Z_MARGIN_MM = 5.0
LIMIT_EPS = 1e-4


# ---------------------------------------------------------------------------
# Pure-Python OpenGL & LinuxCNC coordinate math (no GL context required)
# ---------------------------------------------------------------------------

def _flatten_4x4(mat):
    """Return a flat 16-float list in OpenGL column-major order."""
    if len(mat) == 16 and not hasattr(mat[0], '__len__'):
        return [float(v) for v in mat]
    out = []
    for row in mat:
        for v in row:
            out.append(float(v))
    if len(out) != 16:
        raise ValueError('Expected 4x4 matrix, got {} elements'.format(len(out)))
    return out


def _mul_4x4_col(a, b):
    """Multiply two OpenGL column-major 4x4 matrices: out = a * b."""
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + row] * b[col * 4 + k]
            out[col * 4 + row] = s
    return out


def _mul_mat4_vec4_col(m, v):
    """Multiply column-major 4x4 matrix m by 4-vector v."""
    return [
        m[0] * v[0] + m[4] * v[1] + m[8] * v[2] + m[12] * v[3],
        m[1] * v[0] + m[5] * v[1] + m[9] * v[2] + m[13] * v[3],
        m[2] * v[0] + m[6] * v[1] + m[10] * v[2] + m[14] * v[3],
        m[3] * v[0] + m[7] * v[1] + m[11] * v[2] + m[15] * v[3],
    ]


def invert_4x4(mat):
    """Invert a column-major 4x4 matrix using Gauss-Jordan elimination.
    Returns a flat 16-float column-major list, or None if singular."""
    m = _flatten_4x4(mat)
    # Build 4x8 row-major augmented matrix [M | I]
    aug = []
    for r in range(4):
        row = [m[c * 4 + r] for c in range(4)]
        row += [1.0 if c == r else 0.0 for c in range(4)]
        aug.append(row)

    for col in range(4):
        pivot_row = max(range(col, 4), key=lambda r: abs(aug[r][col]))
        pivot = aug[pivot_row][col]
        if abs(pivot) < 1e-15:
            return None
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        inv_p = 1.0 / aug[col][col]
        for j in range(8):
            aug[col][j] *= inv_p
        for r in range(4):
            if r == col:
                continue
            factor = aug[r][col]
            if factor != 0.0:
                for j in range(8):
                    aug[r][j] -= factor * aug[col][j]

    # Convert inverse back to column-major flat list
    inv = [0.0] * 16
    for r in range(4):
        for c in range(4):
            inv[c * 4 + r] = aug[r][4 + c]
    return inv


def unproject_point(win_x, win_y, win_z, modelview, projection, viewport):
    """Equivalent to gluUnProject(win_x, win_y, win_z, mv, proj, vp).
    Returns (obj_x, obj_y, obj_z) or None if matrices/viewport are invalid."""
    vx, vy, vw, vh = [float(v) for v in viewport]
    if vw <= 0.0 or vh <= 0.0:
        return None
    mv = _flatten_4x4(modelview)
    proj = _flatten_4x4(projection)
    mvp = _mul_4x4_col(proj, mv)
    inv = invert_4x4(mvp)
    if inv is None:
        return None
    ndc_x = ((float(win_x) - vx) / vw) * 2.0 - 1.0
    ndc_y = ((float(win_y) - vy) / vh) * 2.0 - 1.0
    ndc_z = float(win_z) * 2.0 - 1.0
    out = _mul_mat4_vec4_col(inv, [ndc_x, ndc_y, ndc_z, 1.0])
    if abs(out[3]) < 1e-15:
        return None
    return (out[0] / out[3], out[1] / out[3], out[2] / out[3])


def project_point(obj_x, obj_y, obj_z, modelview, projection, viewport):
    """Equivalent to gluProject(obj_x, obj_y, obj_z, mv, proj, vp).
    Returns (win_x, win_y, win_z) or None if invalid."""
    vx, vy, vw, vh = [float(v) for v in viewport]
    if vw <= 0.0 or vh <= 0.0:
        return None
    mv = _flatten_4x4(modelview)
    proj = _flatten_4x4(projection)
    mvp = _mul_4x4_col(proj, mv)
    clip = _mul_mat4_vec4_col(mvp, [float(obj_x), float(obj_y), float(obj_z), 1.0])
    if abs(clip[3]) < 1e-15:
        return None
    ndc_x = clip[0] / clip[3]
    ndc_y = clip[1] / clip[3]
    ndc_z = clip[2] / clip[3]
    win_x = vx + vw * (ndc_x + 1.0) * 0.5
    win_y = vy + vh * (ndc_y + 1.0) * 0.5
    win_z = (ndc_z + 1.0) * 0.5
    return (win_x, win_y, win_z)


def screen_to_gl_xy(sx, sy, widget_w, widget_h, modelview, projection, viewport, z_plane=0.0):
    """Convert Qt widget pixel (sx, sy) (top-left origin) to glcanon internal
    (ix, iy) on horizontal plane z = z_plane. Returns (ix, iy) or None."""
    if widget_w <= 0 or widget_h <= 0:
        return None
    vx, vy, vw, vh = [float(v) for v in viewport]
    if vw <= 0.0 or vh <= 0.0:
        return None
    win_x = vx + float(sx) * (vw / float(widget_w))
    win_y = vy + vh - float(sy) * (vh / float(widget_h))
    p0 = unproject_point(win_x, win_y, 0.0, modelview, projection, viewport)
    p1 = unproject_point(win_x, win_y, 1.0, modelview, projection, viewport)
    if p0 is None or p1 is None:
        return None
    dz = p1[2] - p0[2]
    if abs(dz) > 1e-12:
        t = (float(z_plane) - p0[2]) / dz
        return (p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1]))
    return (p0[0], p0[1])


def gl_to_screen_xy(ix, iy, iz, widget_w, widget_h, modelview, projection, viewport):
    """Project glcanon internal (ix, iy, iz) back to Qt widget pixel (sx, sy)."""
    if widget_w <= 0 or widget_h <= 0:
        return None
    vx, vy, vw, vh = [float(v) for v in viewport]
    if vw <= 0.0 or vh <= 0.0:
        return None
    win = project_point(ix, iy, iz, modelview, projection, viewport)
    if win is None:
        return None
    sx = (win[0] - vx) * (float(widget_w) / vw)
    sy = (vy + vh - win[1]) * (float(widget_h) / vh)
    return (sx, sy)


def gl_to_machine_xy(ix, iy, linear_units):
    """Convert glcanon internal units (inches) to LinuxCNC machine units."""
    lu = (float(linear_units) or 1.0) * 25.4
    return (float(ix) * lu, float(iy) * lu)


def machine_to_gl_xy(mx, my, linear_units):
    """Convert LinuxCNC machine units to glcanon internal units (inches)."""
    lu = (float(linear_units) or 1.0) * 25.4
    return (float(mx) / lu, float(my) / lu)


def machine_to_work_xy(mx, my, g5x_offset, g92_offset, tool_offset, rotation_xy_deg):
    """Convert machine X/Y to current work X/Y (both in machine units).
    Matches LinuxCNC: work = R(-rot) * (machine - g5x - tool) - g92."""
    dx = float(mx) - float(g5x_offset[0]) - float(tool_offset[0])
    dy = float(my) - float(g5x_offset[1]) - float(tool_offset[1])
    rad = math.radians(float(rotation_xy_deg or 0.0))
    c = math.cos(-rad)
    s = math.sin(-rad)
    wx = c * dx - s * dy - float(g92_offset[0])
    wy = s * dx + c * dy - float(g92_offset[1])
    return (wx, wy)


def work_to_machine_xy(wx, wy, g5x_offset, g92_offset, tool_offset, rotation_xy_deg):
    """Convert work X/Y to machine X/Y (both in machine units).
    Inverse of machine_to_work_xy."""
    rx = float(wx) + float(g92_offset[0])
    ry = float(wy) + float(g92_offset[1])
    rad = math.radians(float(rotation_xy_deg or 0.0))
    c = math.cos(rad)
    s = math.sin(rad)
    mx = c * rx - s * ry + float(g5x_offset[0]) + float(tool_offset[0])
    my = s * rx + c * ry + float(g5x_offset[1]) + float(tool_offset[1])
    return (mx, my)


def check_xy_limits(target_mach_x, target_mach_y, x_limits, y_limits, eps=LIMIT_EPS):
    """Check target machine X/Y against soft limits.
    Returns '' if within limits, else a plain operator error message."""
    x_min, x_max = float(x_limits[0]), float(x_limits[1])
    y_min, y_max = float(y_limits[0]), float(y_limits[1])
    if target_mach_x < x_min - eps:
        return 'Target X is {:.1f} below the X minimum soft limit.'.format(x_min - target_mach_x)
    if target_mach_x > x_max + eps:
        return 'Target X is {:.1f} above the X maximum soft limit.'.format(target_mach_x - x_max)
    if target_mach_y < y_min - eps:
        return 'Target Y is {:.1f} below the Y minimum soft limit.'.format(y_min - target_mach_y)
    if target_mach_y > y_max + eps:
        return 'Target Y is {:.1f} above the Y maximum soft limit.'.format(target_mach_y - y_max)
    return ''


def safe_z_machine(z_min, z_max, linear_units, margin_mm=SAFE_Z_MARGIN_MM):
    """Return safe Z height in machine units: z_max - margin_mm, clamped to [z_min, z_max]."""
    lu = float(linear_units) or 1.0
    z = float(z_max) - float(margin_mm) * lu
    return max(float(z_min), min(float(z_max), z))


def build_move_mdi(target_work_x, target_work_y, safe_z_mach, linear_units, program_units):
    """Build (z_cmd, xy_cmd) MDI strings in current interpreter units.
    program_units: 1 = G20 inches, 2 = G21 mm."""
    lu = float(linear_units) or 1.0
    inch = (int(program_units) == 1)
    scale = (1.0 / lu) / (25.4 if inch else 1.0)
    unit_code = 'G20' if inch else 'G21'
    prec = 4 if inch else 3
    z_cmd = '{} G53 G0 Z{:.{p}f}'.format(unit_code, float(safe_z_mach) * scale, p=prec)
    xy_cmd = '{} G90 G0 X{:.{p}f} Y{:.{p}f}'.format(
        unit_code, float(target_work_x) * scale, float(target_work_y) * scale, p=prec)
    return (z_cmd, xy_cmd)


def format_coords(wx_disp, wy_disp, inch=False):
    """Format picked work coordinates for the floating panel."""
    if inch:
        return 'X {:.3f}   Y {:.3f} in'.format(wx_disp, wy_disp)
    return 'X {:.1f}   Y {:.1f} mm'.format(wx_disp, wy_disp)

def build_ortho_projection(w, h, distance):
    """Exact mirror of qt5_graphics.redraw_ortho() lines 899-907:
        k = (abs(distance or 1)) ** 0.55555
        l = k * h / w
        glOrtho(-k, k, -l, l, -1000, 1000.0)
        gluLookAt(0, 0, 1, 0, 0, 0, 0, 1, 0)
    Returns a flat 16-float OpenGL column-major projection matrix."""
    w = float(w)
    h = float(h)
    if w <= 0.0 or h <= 0.0:
        return None
    ztran = float(distance) if distance else 1.0
    k = (abs(ztran) or 1.0) ** 0.55555
    l = k * h / w
    near, far = -1000.0, 1000.0
    # glOrtho(-k, k, -l, l, near, far)
    ortho = [
        1.0 / k, 0.0, 0.0, 0.0,
        0.0, 1.0 / l, 0.0, 0.0,
        0.0, 0.0, -2.0 / (far - near), 0.0,
        0.0, 0.0, -(far + near) / (far - near), 1.0,
    ]
    # gluLookAt(0, 0, 1, 0, 0, 0, 0, 1, 0) is translate(0, 0, -1)
    look = [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, -1.0, 1.0,
    ]
    return _mul_4x4_col(ortho, look)



# ---------------------------------------------------------------------------
# Qt icon & widgets
# ---------------------------------------------------------------------------

def _make_target_icon():
    """Draw a crisp crosshair-target QIcon (green when idle, dark when checked)."""
    from PyQt5.QtCore import Qt, QPointF
    from PyQt5.QtGui import QIcon, QPixmap, QPainter, QPen, QColor

    def _render(color_hex):
        size = 20
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(color_hex), 1.8)
        p.setPen(pen)
        c = size / 2.0
        r = 5.5
        p.drawEllipse(QPointF(c, c), r, r)
        # Four crosshair ticks extending slightly past the circle
        p.drawLine(QPointF(c, 1.5), QPointF(c, c - 2.5))
        p.drawLine(QPointF(c, c + 2.5), QPointF(c, size - 1.5))
        p.drawLine(QPointF(1.5, c), QPointF(c - 2.5, c))
        p.drawLine(QPointF(c + 2.5, c), QPointF(size - 1.5, c))
        # Center dot
        p.setBrush(QColor(color_hex))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(c, c), 1.3, 1.3)
        p.end()
        return pm

    icon = QIcon()
    icon.addPixmap(_render('#00FF66'), QIcon.Normal, QIcon.Off)
    icon.addPixmap(_render('#050906'), QIcon.Normal, QIcon.On)
    icon.addPixmap(_render('#3A5A46'), QIcon.Disabled, QIcon.Off)
    return icon


def _make_panel_class():
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

    class PreviewGotoPanel(QFrame):
        """Floating confirmation bar over the bottom of the preview."""

        def __init__(self, controller, parent=None):
            super(PreviewGotoPanel, self).__init__(parent)
            self.ctl = controller
            self.setObjectName('preview_goto_panel')
            self.setFrameShape(QFrame.StyledPanel)
            self.setAttribute(Qt.WA_StyledBackground, True)

            lay = QHBoxLayout(self)
            lay.setContentsMargins(12, 8, 12, 8)
            lay.setSpacing(10)

            self.lbl_coords = QLabel('X 0.0   Y 0.0 mm', self)
            self.lbl_coords.setObjectName('preview_goto_coords')
            self.lbl_coords.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            lay.addWidget(self.lbl_coords)

            self.btn_laser = QPushButton('MOVE LASER HERE', self)
            self.btn_laser.setObjectName('preview_goto_laser')
            self.btn_laser.setFocusPolicy(Qt.NoFocus)
            self.btn_laser.setMinimumHeight(44)
            self.btn_laser.clicked.connect(lambda: self.ctl.execute_move(use_laser=True))
            lay.addWidget(self.btn_laser)

            self.btn_torch = QPushButton('MOVE TORCH HERE', self)
            self.btn_torch.setObjectName('preview_goto_torch')
            self.btn_torch.setFocusPolicy(Qt.NoFocus)
            self.btn_torch.setMinimumHeight(44)
            self.btn_torch.clicked.connect(lambda: self.ctl.execute_move(use_laser=False))
            lay.addWidget(self.btn_torch)

            self.btn_cancel = QPushButton('CANCEL', self)
            self.btn_cancel.setObjectName('preview_goto_cancel')
            self.btn_cancel.setFocusPolicy(Qt.NoFocus)
            self.btn_cancel.setMinimumHeight(44)
            self.btn_cancel.clicked.connect(lambda: self.ctl.disarm())
            lay.addWidget(self.btn_cancel)

            self.hide()

        def set_coords(self, text, show_laser):
            self.lbl_coords.setText(text)
            self.btn_laser.setVisible(bool(show_laser))
            self.adjustSize()

    return PreviewGotoPanel


def _make_event_filter_class():
    from PyQt5.QtCore import QObject, QEvent, Qt

    class _PreviewEventFilter(QObject):
        def __init__(self, controller, parent=None):
            super(_PreviewEventFilter, self).__init__(parent)
            self.ctl = controller

        def eventFilter(self, obj, event):
            etype = event.type()
            if etype == QEvent.Resize:
                self.ctl._reposition_overlays()
                return False
            if self.ctl.state in (ARMED, PICKED):
                if etype == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                    pos = event.pos()
                    self.ctl.pick_at_pixel(pos.x(), pos.y())
                    return True
                if etype == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                    return True
                if etype == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
                    return True
            return False

    return _PreviewEventFilter


# ---------------------------------------------------------------------------
# Main controller
# ---------------------------------------------------------------------------

class PreviewGotoController:
    """Safe one-shot preview click-to-go controller for QtPlasmaC."""

    def __init__(self, handler, hal_mod, status_obj, linuxcnc_mod, action_obj=None):
        self.h = handler
        self.hal = hal_mod
        self.STATUS = status_obj
        self.linuxcnc = linuxcnc_mod
        self.ACTION = action_obj

        self.state = IDLE
        self.btn = None
        self.panel = None
        self._event_filter = None
        self._timer = None
        self._built = False
        self._overlay_btn = False

        # Captured OpenGL matrices from gcodegraphics.user_plot()
        self._gl_matrices = None   # (modelview, projection, viewport)
        self._orig_user_plot = None

        # Picked point (machine units, work units, and glcanon internal units)
        self.picked_mach = None       # (mx, my)
        self.picked_work = None       # (wx, wy)
        self.picked_internal = None   # (ix, iy, iz)

        # Pending MDI restore (G91 / task mode), handled in tick()
        self._pending = None

        try:
            self.build()
        except Exception:
            # Widget tree may not be fully ready yet; tick() will retry once.
            pass

    # ------------------------------------------------------------------ setup
    def build(self):
        if self._built:
            return True
        from PyQt5.QtCore import Qt, QTimer
        from PyQt5.QtWidgets import QPushButton

        w = self.h.w
        gg = getattr(w, 'gcodegraphics', None)
        if gg is None:
            try:
                gg = w['gcodegraphics']
            except Exception:
                gg = None
        if gg is None:
            return False

        self.gg = gg

        # 1. Create the checkable target button
        btn = QPushButton('', None)
        btn.setObjectName('preview_goto_btn')
        btn.setCheckable(True)
        btn.setAutoExclusive(False)
        btn.setFocusPolicy(Qt.NoFocus)
        btn.setFixedSize(40, 28)
        btn.setIcon(_make_target_icon())
        btn.setToolTip('Tap preview to go to a spot (one-shot, confirms before moving)')
        btn.clicked.connect(self.on_target_clicked)
        self.btn = btn

        placed = False
        try:
            strip = getattr(w, 'preview_buttons', None)
            if strip is None:
                strip = w['preview_buttons']
            lay = strip.layout() if strip is not None else None
            if strip is not None and lay is not None:
                btn.setParent(strip)
                # Insert right under view_z (before view_spacer_1)
                idx = -1
                view_z = getattr(w, 'view_z', None)
                if view_z is None:
                    try:
                        view_z = w['view_z']
                    except Exception:
                        view_z = None
                if view_z is not None:
                    idx = lay.indexOf(view_z)
                if idx >= 0:
                    lay.insertWidget(idx + 1, btn)
                else:
                    lay.addWidget(btn)
                placed = True
        except Exception:
            placed = False

        if not placed:
            btn.setParent(gg)
            btn.show()
            btn.raise_()
            self._overlay_btn = True

        try:
            w['preview_goto_btn'] = btn
        except Exception:
            pass

        # 2. Floating bottom confirmation panel (child of gcodegraphics)
        panel_cls = _make_panel_class()
        self.panel = panel_cls(self, gg)

        # 3. Event filter on gcodegraphics (intercepts clicks when armed, tracks resize)
        ef_cls = _make_event_filter_class()
        self._event_filter = ef_cls(self, gg)
        gg.installEventFilter(self._event_filter)

        # 4. Wrap gcodegraphics.user_plot to capture GL matrices and draw crosshair
        self._hook_user_plot()

        # 5. Inactivity auto-disarm timer (30 s)
        self._timer = QTimer(gg)
        self._timer.setSingleShot(True)
        self._timer.setInterval(TIMEOUT_MS)
        self._timer.timeout.connect(self._on_timeout)

        # 6. Auto-disarm signals: tab change, file load, run, estop, machine off, not homed
        try:
            tabs = getattr(w, 'main_tab_widget', None)
            if tabs is None:
                tabs = w['main_tab_widget']
            if tabs is not None:
                tabs.currentChanged.connect(lambda _idx: self.disarm())
        except Exception:
            pass

        try:
            view_p = getattr(w, 'view_p', None)
            if view_p is None:
                view_p = w['view_p']
            if view_p is not None:
                view_p.clicked.connect(lambda *_a: self.disarm())
        except Exception:
            pass

        for sig in ('file-loaded', 'interp-run', 'state-estop', 'state-off', 'not-all-homed'):
            try:
                self.STATUS.connect(sig, lambda *_a: self.disarm())
            except Exception:
                pass

        self._reposition_overlays()
        self._built = True
        return True

    def _hook_user_plot(self):
        gg = self.gg
        if getattr(gg, '_arcrunnerPreviewGotoHooked', False):
            return
        orig = getattr(gg, 'user_plot', None)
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
            gg._arcrunnerPreviewGotoHooked = True
        except Exception:
            pass

    def _on_gl_user_plot(self):
        """Called inside glcanon.redraw() while the OpenGL context is current."""
        try:
            from OpenGL import GL
            mv = GL.glGetDoublev(GL.GL_MODELVIEW_MATRIX)
            proj = GL.glGetDoublev(GL.GL_PROJECTION_MATRIX)
            vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
            self._gl_matrices = (_flatten_4x4(mv), _flatten_4x4(proj), tuple(int(v) for v in vp))
            if self.state == PICKED and self.picked_internal is not None:
                self._draw_gl_crosshair(GL, self.picked_internal, self._gl_matrices)
        except Exception:
            pass

    def _draw_gl_crosshair(self, GL, pt, mats):
        ix, iy, iz = pt
        mv, proj, vp = mats
        # Compute world-space radius corresponding to ~16 screen pixels
        win = project_point(ix, iy, iz, mv, proj, vp)
        r = 0.25
        if win is not None:
            p_edge = unproject_point(win[0] + 16.0, win[1], win[2], mv, proj, vp)
            if p_edge is not None:
                r = max(1e-4, math.hypot(p_edge[0] - ix, p_edge[1] - iy))
        tick_out = r * 1.6
        tick_in = r * 0.45

        GL.glPushAttrib(GL.GL_ENABLE_BIT | GL.GL_LINE_BIT | GL.GL_CURRENT_BIT)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_LIGHTING)
        GL.glLineWidth(2.2)
        GL.glColor3f(1.0, 0.69, 0.0)  # Amber #FFB000

        # Circle
        GL.glBegin(GL.GL_LINE_LOOP)
        segs = 28
        for k in range(segs):
            a = 2.0 * math.pi * k / segs
            GL.glVertex3f(ix + r * math.cos(a), iy + r * math.sin(a), iz)
        GL.glEnd()

        # Crosshair ticks
        GL.glBegin(GL.GL_LINES)
        GL.glVertex3f(ix - tick_out, iy, iz)
        GL.glVertex3f(ix - tick_in, iy, iz)
        GL.glVertex3f(ix + tick_in, iy, iz)
        GL.glVertex3f(ix + tick_out, iy, iz)
        GL.glVertex3f(ix, iy - tick_out, iz)
        GL.glVertex3f(ix, iy - tick_in, iz)
        GL.glVertex3f(ix, iy + tick_in, iz)
        GL.glVertex3f(ix, iy + tick_out, iz)
        GL.glEnd()

        GL.glPopAttrib()

    def _reposition_overlays(self):
        gg = getattr(self, 'gg', None)
        if gg is None:
            return
        gw = gg.width()
        gh = gg.height()
        if self._overlay_btn and self.btn is not None:
            self.btn.move(max(4, gw - self.btn.width() - 8), 8)
            self.btn.raise_()
        if self.panel is not None and self.panel.isVisible():
            self.panel.adjustSize()
            pw = self.panel.width()
            ph = self.panel.height()
            # Right-handed operators: keep the panel at the bottom-right of the preview.
            x = max(8, gw - pw - 12)
            y = max(8, gh - ph - 12)
            self.panel.move(x, y)
            self.panel.raise_()

    # --------------------------------------------------------------- helpers
    def _stat(self):
        s = self.STATUS.stat
        s.poll()
        return s

    def ready(self):
        try:
            st = self.STATUS
            return bool(
                st.machine_is_on()
                and st.is_all_homed()
                and st.is_on_and_idle()
                and not st.is_interp_running()
            )
        except Exception:
            return False

    def display_inch(self):
        try:
            dro = self.h.w['dro_x']
            if hasattr(dro, 'display_units_mm'):
                return not dro.display_units_mm
        except Exception:
            pass
        try:
            return self._stat().program_units == 1
        except Exception:
            return False

    def _display_per_machine(self):
        s = self._stat()
        lu = float(s.linear_units) or 1.0
        per_mm = 1.0 / lu
        return (per_mm / 25.4) if self.display_inch() else per_mm

    def has_laser_offset(self):
        lx = float(getattr(self.h, 'laserOffsetX', 0.0) or 0.0)
        ly = float(getattr(self.h, 'laserOffsetY', 0.0) or 0.0)
        return bool(lx or ly)

    def laser_offset(self):
        return (
            float(getattr(self.h, 'laserOffsetX', 0.0) or 0.0),
            float(getattr(self.h, 'laserOffsetY', 0.0) or 0.0),
        )

    def message(self, text, error=False, timeout_ms=8000):
        """Show normal confirmations in the status bar with auto-clear; errors as operator pop-ups."""
        shown = False
        if not error:
            try:
                sb = self.h.w.statusbar
                if sb is not None:
                    sb.showMessage(text, timeout_ms)
                    shown = True
            except Exception:
                shown = False
        if not shown:
            kind = self.linuxcnc.OPERATOR_ERROR if error else self.linuxcnc.OPERATOR_TEXT
            try:
                self.STATUS.emit('error', kind, text)
            except Exception:
                pass
        try:
            self.STATUS.emit('update-machine-log', text, 'TIME')
        except Exception:
            pass

    def _clear_status_hint(self):
        try:
            sb = self.h.w.statusbar
            if sb is not None and sb.currentMessage() == 'Tap the preview where you want to go':
                sb.clearMessage()
        except Exception:
            pass

    def _is_top_view(self):
        gg = self.gg
        persp = bool(getattr(gg, 'perspective', False))
        lat = float(getattr(gg, 'lat', 0.0) or 0.0)
        lon = float(getattr(gg, 'lon', 0.0) or 0.0)
        return (not persp) and abs(lat) < 1e-3 and abs(lon) < 1e-3

    def _ensure_top_view(self):
        """Switch to top view only if not already in top view (keeps zoom & pan)."""
        if self._is_top_view():
            return
        try:
            if hasattr(self.h, 'view_z_pressed'):
                self.h.view_z_pressed()
            elif hasattr(self.gg, 'set_view'):
                self.gg.set_view('Z')
            view_z = getattr(self.h.w, 'view_z', None)
            if view_z is not None and hasattr(view_z, 'setChecked'):
                view_z.setChecked(True)
        except Exception:
            pass

    def _redraw_preview(self):
        gg = getattr(self, 'gg', None)
        if gg is None:
            return
        try:
            if hasattr(gg, 'updateGL'):
                gg.updateGL()
            else:
                gg.update()
        except Exception:
            try:
                gg.update()
            except Exception:
                pass

    def _debug_enabled(self):
        import os
        return bool(os.environ.get('ARCRUNNER_PREVIEW_GOTO_DEBUG') or os.path.exists('/tmp/preview_goto_debug'))

    def _debug_log(self, msg):
        if not self._debug_enabled():
            return
        try:
            import time
            with open('/tmp/preview_goto_debug.log', 'a') as fh:
                fh.write('{:.3f} {}\n'.format(time.time(), msg))
        except Exception:
            pass

    def _get_matrices(self):
        """Return fresh (modelview, projection, viewport) matching qt5_graphics.redraw_ortho().
        Computes projection directly from qt5_graphics's live (winfo_width, winfo_height, distance)
        and reads live GL_MODELVIEW_MATRIX inside makeCurrent() so a stale cache, resizeGL(),
        or the DRO overlay ortho matrix can never corrupt a pick."""
        gg = getattr(self, 'gg', None)
        if gg is None:
            return None
        # Allow a test/mock widget to expose matrices directly
        if hasattr(gg, 'get_gl_matrices'):
            try:
                return gg.get_gl_matrices()
            except Exception:
                pass
        # Compute directly from live GL_MODELVIEW_MATRIX + qt5_graphics.redraw_ortho() formula
        try:
            from OpenGL import GL
            if hasattr(gg, 'makeCurrent'):
                gg.makeCurrent()
            mv = _flatten_4x4(GL.glGetDoublev(GL.GL_MODELVIEW_MATRIX))
            w = int(gg.winfo_width() if hasattr(gg, 'winfo_width') else gg.width())
            h = int(gg.winfo_height() if hasattr(gg, 'winfo_height') else gg.height())
            if w > 0 and h > 0 and not bool(getattr(gg, 'perspective', False)) and hasattr(gg, 'distance'):
                proj = build_ortho_projection(w, h, getattr(gg, 'distance', 1.0))
                vp = (0, 0, w, h)
                if proj is not None:
                    self._debug_log(
                        'live_mats w={} h={} dpr={} dist={} mv_t={} proj05=({:.6f},{:.6f}) cached_up={}'.format(
                            w, h,
                            getattr(gg, 'devicePixelRatioF', lambda: 1.0)(),
                            getattr(gg, 'distance', None),
                            [round(v, 4) for v in mv[12:16]],
                            proj[0], proj[5],
                            self._gl_matrices is not None,
                        )
                    )
                    return (mv, proj, vp)
        except Exception as err:
            self._debug_log('live_mats err={}'.format(err))
        if self._gl_matrices is not None:
            return self._gl_matrices
        return None

    # --------------------------------------------------------- state machine
    def on_target_clicked(self, _checked=False):
        if self.state != IDLE:
            self.disarm()
            return
        self.arm()

    def arm(self):
        if not self.ready():
            if self.btn is not None:
                self.btn.setChecked(False)
            self.message('Preview Go-To:\nMachine must be on, homed, and idle.', error=True)
            return False

        self._ensure_top_view()
        self.state = ARMED
        self.picked_mach = None
        self.picked_work = None
        self.picked_internal = None

        if self.btn is not None:
            self.btn.setChecked(True)
        if self.panel is not None:
            self.panel.hide()
        try:
            from PyQt5.QtCore import Qt
            self.gg.setCursor(Qt.CrossCursor)
        except Exception:
            pass
        if self._timer is not None:
            self._timer.start(TIMEOUT_MS)

        self.message('Tap the preview where you want to go', error=False, timeout_ms=TIMEOUT_MS)
        self._redraw_preview()
        return True

    def disarm(self, reason=None):
        was_active = (self.state != IDLE)
        self.state = IDLE
        self.picked_mach = None
        self.picked_work = None
        self.picked_internal = None

        if self._timer is not None and self._timer.isActive():
            self._timer.stop()
        if self.btn is not None:
            try:
                self.btn.blockSignals(True)
                self.btn.setChecked(False)
            finally:
                self.btn.blockSignals(False)
            self.btn.update()
        if self.panel is not None:
            self.panel.hide()
        try:
            self.gg.unsetCursor()
        except Exception:
            pass
        if was_active:
            if reason:
                self.message(reason, error=False, timeout_ms=4000)
            else:
                self._clear_status_hint()
        else:
            self._clear_status_hint()
        self._redraw_preview()

    def _on_timeout(self):
        if self.state != IDLE:
            self.disarm('Preview Go-To disarmed (timed out)')

    def pick_at_pixel(self, sx, sy):
        """Convert a preview tap at Qt pixel (sx, sy) to X/Y and show the confirmation panel.
        Never sends MDI or moves the machine."""
        if self.state not in (ARMED, PICKED):
            return False
        if not self.ready():
            self.disarm()
            self.message('Preview Go-To:\nMachine must be on, homed, and idle.', error=True)
            return False

        mats = self._get_matrices()
        if mats is None:
            self.message('Preview Go-To:\nPreview view matrices are not ready yet.', error=True)
            return False

        mv, proj, vp = mats
        gw = self.gg.width()
        gh = self.gg.height()
        s = self._stat()
        lu = float(s.linear_units) or 1.0

        # Intersect ray with work Z=0 plane in glcanon internal units
        z_plane_mach = float(s.g5x_offset[2]) + float(s.g92_offset[2]) + float(s.tool_offset[2])
        z_plane_gl = z_plane_mach / (lu * 25.4)

        gl_xy = screen_to_gl_xy(sx, sy, gw, gh, mv, proj, vp, z_plane=z_plane_gl)
        if gl_xy is None:
            self.message('Preview Go-To:\nCould not map tapped point to table coordinates.', error=True)
            return False

        ix, iy = gl_xy
        mx, my = gl_to_machine_xy(ix, iy, lu)
        wx, wy = machine_to_work_xy(
            mx, my,
            s.g5x_offset, s.g92_offset, s.tool_offset,
            float(s.rotation_xy or 0.0),
        )

        self._debug_log(
            'pick sx={} sy={} gw={} gh={} gl=({:.4f},{:.4f}) mach=({:.2f},{:.2f}) work=({:.2f},{:.2f}) g5x={} rot={}'.format(
                sx, sy, gw, gh, ix, iy, mx, my, wx, wy, list(s.g5x_offset[:3]), s.rotation_xy
            )
        )
        self.picked_internal = (ix, iy, z_plane_gl)
        self.picked_mach = (mx, my)
        self.picked_work = (wx, wy)
        self.state = PICKED

        # Reset inactivity timeout on every pick / re-pick
        if self._timer is not None:
            self._timer.start(TIMEOUT_MS)

        scale = self._display_per_machine()
        coord_text = format_coords(wx * scale, wy * scale, inch=self.display_inch())
        if self.panel is not None:
            self.panel.set_coords(coord_text, show_laser=self.has_laser_offset())
            self.panel.show()
            self._reposition_overlays()

        self._redraw_preview()
        return True

    def execute_move(self, use_laser=False):
        """Perform the actual safe-Z + XY rapid move after an explicit amber button press."""
        if self.state != PICKED or self.picked_mach is None:
            return False
        if not self.ready():
            self.disarm()
            self.message('Preview Go-To:\nMachine must be on, homed, and idle.', error=True)
            return False

        s = self._stat()
        lu = float(s.linear_units) or 1.0
        mx, my = self.picked_mach
        if use_laser:
            lx, ly = self.laser_offset()
            target_mach_x = mx + lx
            target_mach_y = my + ly
            head = 'laser'
        else:
            target_mach_x = mx
            target_mach_y = my
            head = 'torch'

        # Check machine soft limits before any motion
        x_lim = (float(s.axis[0]['min_position_limit']), float(s.axis[0]['max_position_limit']))
        y_lim = (float(s.axis[1]['min_position_limit']), float(s.axis[1]['max_position_limit']))
        z_lim = (float(s.axis[2]['min_position_limit']), float(s.axis[2]['max_position_limit']))

        err = check_xy_limits(target_mach_x, target_mach_y, x_lim, y_lim)
        if err:
            self.message('Preview Go-To Limit Error:\n{}'.format(err), error=True)
            return False

        target_wx, target_wy = machine_to_work_xy(
            target_mach_x, target_mach_y,
            s.g5x_offset, s.g92_offset, s.tool_offset,
            float(s.rotation_xy or 0.0),
        )
        safe_z = safe_z_machine(z_lim[0], z_lim[1], lu)
        z_cmd, xy_cmd = build_move_mdi(
            target_wx, target_wy, safe_z, lu, int(s.program_units or 2)
        )

        # Format confirmation text before disarm clears picked_work
        scale = self._display_per_machine()
        disp_coords = format_coords(
            self.picked_work[0] * scale, self.picked_work[1] * scale, inch=self.display_inch()
        )
        prev_mode = s.task_mode
        g91 = 910 in tuple(s.gcodes)

        # Disarm immediately so later preview taps behave normally
        self.disarm()

        action = self.ACTION
        if action is None:
            from qtvcp.core import Action
            action = Action()
            self.ACTION = action

        try:
            res = action.CALL_MDI_WAIT(z_cmd)
            if res is not None and res != 0:
                self.message('Preview Go-To:\nSafe-Z lift did not complete; XY move skipped.', error=True)
                return False
            if not self.STATUS.machine_is_on():
                return False
            action.CALL_MDI(xy_cmd)
        except Exception as e:
            self.message('Preview Go-To error:\n{}'.format(e), error=True)
            return False

        self._pending = {'mode': prev_mode, 'g91': g91, 'seen_busy': False, 'ticks': 0}
        self.message('Moving {} to {}'.format(head, disp_coords), error=False, timeout_ms=8000)
        return True

    def _finish_pending(self):
        p = self._pending
        if p is None:
            return
        st = self.STATUS
        p['ticks'] += 1
        if not st.is_interp_idle():
            p['seen_busy'] = True
            return
        s = self._stat()
        if not getattr(s, 'inpos', True) and p['ticks'] < 6000:
            p['seen_busy'] = True
            return
        if not p['seen_busy'] and p['ticks'] < 3:
            return
        self._pending = None
        action = self.ACTION
        lc = self.linuxcnc
        try:
            if p['g91']:
                action.CALL_MDI_WAIT('G91')
            if p['mode'] == lc.MODE_MANUAL:
                action.SET_MANUAL_MODE()
            elif p['mode'] == lc.MODE_AUTO:
                action.SET_AUTO_MODE()
        except Exception:
            pass

    # -------------------------------------------------------------- periodic
    def tick(self):
        if not self._built:
            try:
                self.build()
            except Exception as err:
                self._built = True
                try:
                    self.STATUS.emit('update-machine-log',
                                     'Preview Go-To init error: {}'.format(err), 'TIME')
                except Exception:
                    pass
                return
        if self.state != IDLE and not self.ready():
            self.disarm()
        try:
            self._finish_pending()
        except Exception:
            self._pending = None
