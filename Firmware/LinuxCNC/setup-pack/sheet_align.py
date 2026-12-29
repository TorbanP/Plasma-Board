# sheet_align.py - ArcRunner SHEET ALIGN flow for the QtPlasmaC DRO laser button (2.9.10)
#
# Loaded once at startup by qtplasmac_custom.py. It replaces the stock click
# action of the DRO button self.w.laser (stock label "LASER") with ArcRunner's
# own sheet alignment. Nothing under /usr is changed.
#
# The button has four states:
#   1. SHEET ALIGN    normal style, shown while the G54 rotation is 0.
#                     A tap arms the alignment. Nothing moves.
#   2. SET 1ST POINT  highlighted. The operator puts the laser crosshair on a
#                     spot on one sheet edge and taps. That records point 1
#                     (laser position = machine position - laser offset, the
#                     stock math). The old rotation is cleared here, not when
#                     arming.
#   3. SET 2ND POINT  highlighted. The operator jogs along the same edge and
#                     taps. The angle of the line from point 1 to point 2 is
#                     reduced to the smallest turn (within +/-45 degrees) that
#                     makes the edge parallel to X or Y. The work origin is put
#                     on point 1 and the rotation is applied. Nothing moves.
#                     The loaded file is reloaded so the preview shows the
#                     rotation. The button goes to state 4.
#   4. RESET ALIGN    amber, shown whenever the G54 rotation is not 0, also
#                     after a restart, because the label follows the actual
#                     rotation. A tap runs G10 L2 P0 R0, keeps the X/Y origin,
#                     moves nothing, reloads the preview and shows
#                     "Sheet alignment reset".
# A long press (the stock 750 ms laser timer) while armed cancels and goes back
# to state 1 (or state 4 if a rotation is active). A long press in state 1 or 4
# does nothing. While a cut is paused, the stock press action (laser cut
# recovery) is left alone.
#
# Origin math (LinuxCNC): the work position is
#   work = R(-rot) * (machine - g5x - tool) - g92
# so to put work (0, 0) on the laser point p1 with rotation rot:
#   g5x = p1 - tool - R(rot) * g92
# which is simply g5x = p1 when there is no G92 offset and no tool offset.
# G10 L2 P0 X.. Y.. R.. sets g5x and the rotation in machine coordinates.

import math

IDLE = 'idle'
FIRST = 'first'
SECOND = 'second'
RESET = 'reset'

MIN_POINT_DISTANCE_MM = 50.0


def normalize_angle(dx, dy):
    """Smallest rotation (degrees, within +/-45) that makes the line from
    point 1 to point 2 parallel to the X or the Y axis."""
    a = math.degrees(math.atan2(dy, dx))
    # Distance to the nearest multiple of 90 degrees.
    k = math.floor(a / 90.0 + 0.5)
    r = a - 90.0 * k
    if r > 45.0:
        r -= 90.0
    elif r <= -45.0:
        r += 90.0
    if abs(r) < 1e-9:
        r = 0.0
    return r


def nearest_axis_is_x(dx, dy):
    a = math.degrees(math.atan2(dy, dx)) % 180.0
    return not (45.0 < a < 135.0)


class SheetAlignController:
    def __init__(self, handler, hal, STATUS, linuxcnc, ACTION):
        self.h = handler
        self.hal = hal
        self.STATUS = STATUS
        self.linuxcnc = linuxcnc
        self.ACTION = ACTION
        self.state = IDLE
        self.p1 = None
        self.swallow_click = False
        self.shown = None
        self.btn = handler.w.laser
        self._install()

    # ------------------------------------------------------------------ setup
    def _install(self):
        h = self.h
        btn = self.btn
        # qtplasmac_custom.py runs before startup_timeout() connects the button
        # signals and the laser timer, so rebinding the handler methods here
        # makes every later connection and every external call use ours.
        # If a connection already exists, swap it.
        try:
            btn.clicked.disconnect(h.laser_clicked)
            btn.clicked.connect(self.clicked)
        except Exception:
            pass
        try:
            h.laserTimer.timeout.disconnect(h.laser_timeout)
            h.laserTimer.timeout.connect(self.timeout)
        except Exception:
            pass
        try:
            # A new press starts a new click, so forget a stale long-press flag
            # (for example if the button was released outside itself).
            btn.pressed.connect(self.pressed)
        except Exception:
            pass
        self.stock_clicked = h.laser_clicked
        self.stock_timeout = h.laser_timeout
        h.laser_clicked = self.clicked
        h.laser_timeout = self.timeout
        h.arcrunnerSheetAlign = self

        # Map any stock "LASER" text (English or translated) to our idle label,
        # in case stock code writes it.
        from PyQt5.QtCore import QCoreApplication
        self.idle_words = {'LASER'}
        for ctx in ('MainWindow', 'HandlerClass'):
            self.idle_words.add(QCoreApplication.translate(ctx, 'LASER'))
        self.stock_tips = {'Use laser to set origin/rotation',
                           QCoreApplication.translate('ToolTips', 'Use laser to set origin/rotation')}
        self._set_text = btn.setText
        self._set_tip = btn.setToolTip
        btn.setText = self._text_wrapper
        btn.setToolTip = self._tip_wrapper

        from PyQt5.QtCore import QTimer
        self.timer = QTimer(btn)
        self.timer.timeout.connect(self.tick)
        self.timer.start(150)
        self.refresh(force=True)

    # --------------------------------------------------------------- helpers
    def rotation(self):
        try:
            self.STATUS.stat.poll()
            return float(self.STATUS.stat.rotation_xy)
        except Exception:
            return 0.0

    def rotated(self):
        return abs(self.rotation()) > 1e-6

    def _text_wrapper(self, text):
        try:
            if isinstance(text, str) and text.strip() in self.idle_words:
                text = 'RESET\nALIGN' if (self.state in (IDLE, RESET) and self.rotated()) else 'SHEET\nALIGN'
        except Exception:
            pass
        return self._set_text(text)

    def _tip_wrapper(self, text):
        try:
            if isinstance(text, str) and text.strip() in self.stock_tips:
                text = self.tooltip_for(self.display_state())
        except Exception:
            pass
        return self._set_tip(text)

    def display_state(self):
        if self.state in (FIRST, SECOND):
            return self.state
        return RESET if self.rotated() else IDLE

    def tooltip_for(self, st):
        if st == IDLE:
            return 'Sheet align: tap, then set a 1st and a 2nd point on one sheet edge with the laser crosshair'
        if st == FIRST:
            return 'Put the laser crosshair on a spot on one sheet edge and tap. Hold to cancel'
        if st == SECOND:
            return 'Jog along the same edge to a second spot and tap. Hold to cancel'
        return 'Sheet rotation {:.2f}\u00b0 is active. Tap to reset the alignment (rotation 0, origin kept)'.format(self.rotation())

    def message(self, text, error=False):
        # Errors still raise QtPlasmaC's operator pop-up so they get noticed.
        # Normal confirmations go to the status bar for a few seconds and then
        # clear themselves, so the operator never has to dismiss them.
        shown = False
        if not error:
            try:
                sb = self.h.w.statusbar
                if sb is not None:
                    sb.showMessage(text, 8000)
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

    def set_style(self, st):
        btn = self.btn
        # Stock button_normal()/button_active() put a per-button stylesheet on
        # the laser button, and a per-button stylesheet overrides the QSS file.
        # Clear it so the alignState rules in torban_ca.qss can style it.
        if btn.styleSheet() != '':
            btn.setStyleSheet('')
        if btn.property('alignState') != st:
            btn.setProperty('alignState', st)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.update()

    def refresh(self, force=False):
        st = self.display_state()
        labels = {IDLE: 'SHEET\nALIGN', FIRST: 'SET 1ST\nPOINT',
                  SECOND: 'SET 2ND\nPOINT', RESET: 'RESET\nALIGN'}
        want = (st, round(self.rotation(), 3))
        if force or want != self.shown or self.btn.text() != labels[st] or self.btn.styleSheet() != '':
            self._set_text(labels[st])
            self.set_style(st)
            self.shown = want
        try:
            if self.h.w.chk_tool_tips.isChecked():
                tip = self.tooltip_for(st)
                if self.btn.toolTip() != tip:
                    self._set_tip(tip)
        except Exception:
            pass

    def tick(self):
        try:
            self.refresh()
        except Exception:
            pass

    def laser_on(self, on):
        try:
            self.h.laserOnPin.set(1 if on else 0)
        except Exception:
            pass

    def to_machine_units_mm(self):
        try:
            lu = float(self.STATUS.stat.linear_units) or 1.0
        except Exception:
            lu = 1.0
        return MIN_POINT_DISTANCE_MM * lu

    def gcode_scale(self):
        """Multiply machine-unit coordinates by this to get current G-code units."""
        s = self.STATUS.stat
        try:
            lu = float(s.linear_units) or 1.0
        except Exception:
            lu = 1.0
        scale = 1.0 / lu            # machine units -> mm
        if s.program_units == 1:    # G20 inches
            scale /= 25.4
        return scale

    def laser_point(self):
        p = self.STATUS.get_position()[0]
        return (p[0] - self.h.laserOffsetX, p[1] - self.h.laserOffsetY)

    def in_bounds(self):
        x, y = self.laser_point()
        h = self.h
        if x < h.xMin or x > h.xMax or y < h.yMin or y > h.yMax:
            self.message('Laser Error:\nLaser is outside the machine boundary', error=True)
            return False
        return True

    def mdi(self, cmd):
        self.ACTION.CALL_MDI_WAIT(cmd)
        self.ACTION.SET_MANUAL_MODE()

    def reload_preview(self):
        h = self.h
        try:
            if h.fileOpened is True:
                h.file_reload_clicked()
                h.w.gcodegraphics.logger.clear()
        except Exception as e:
            self.message('Sheet align: preview reload failed: {}'.format(e), error=True)

    def enable_others(self, on):
        for name in ('touch_xy', 'camera'):
            try:
                getattr(self.h.w, name).setEnabled(on)
            except Exception:
                pass

    # ---------------------------------------------------------------- actions
    def pressed(self):
        self.swallow_click = False

    def clicked(self):
        try:
            if self.STATUS.is_interp_paused():
                return
            if self.swallow_click:
                # Release after a long press: already handled by timeout().
                self.swallow_click = False
                return
            st = self.display_state()
            if st == IDLE:
                self.arm()
            elif st == FIRST:
                self.set_first()
            elif st == SECOND:
                self.set_second()
            elif st == RESET:
                self.reset_alignment()
        except Exception as e:
            self.message('Sheet align error: {}'.format(e), error=True)
        self.refresh(force=True)

    def arm(self):
        self.state = FIRST
        self.p1 = None
        self.laser_on(True)
        self.enable_others(False)

    def set_first(self):
        if not self.in_bounds():
            return
        self.p1 = self.laser_point()
        # Clear any old rotation now that point 1 is known (not when arming).
        if self.rotated():
            self.mdi('G10 L2 P0 R0')
        self.state = SECOND

    def set_second(self):
        if not self.in_bounds():
            return
        p2 = self.laser_point()
        p1 = self.p1
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        dist = math.hypot(dx, dy)
        if dist < self.to_machine_units_mm():
            self.message('Sheet align: the two points are only {:.1f} mm apart. '
                         'Place the 2nd point at least 50 mm from the 1st point, '
                         'then tap SET 2ND POINT again.'.format(dist / (self.to_machine_units_mm() / MIN_POINT_DISTANCE_MM)),
                         error=True)
            return
        angle = normalize_angle(dx, dy)
        self.apply(p1, angle)
        self.state = IDLE
        self.p1 = None
        self.laser_on(False)
        self.enable_others(True)
        self.reload_preview()
        axis = 'X' if nearest_axis_is_x(dx, dy) else 'Y'
        self.message('Sheet aligned: rotation {:.2f}\u00b0, origin at 1st point (edge parallel to {})'.format(angle, axis))

    def apply(self, p1, angle):
        s = self.STATUS.stat
        s.poll()
        tool = s.tool_offset
        g92 = s.g92_offset
        t = math.radians(angle)
        rgx = g92[0] * math.cos(t) - g92[1] * math.sin(t)
        rgy = g92[0] * math.sin(t) + g92[1] * math.cos(t)
        gx = p1[0] - tool[0] - rgx
        gy = p1[1] - tool[1] - rgy
        k = self.gcode_scale()
        self.ACTION.CALL_MDI_WAIT('G10 L2 P0 R0')
        self.ACTION.CALL_MDI_WAIT('G10 L2 P0 X{:.6f} Y{:.6f} R{:.6f}'.format(gx * k, gy * k, angle))
        self.ACTION.SET_MANUAL_MODE()

    def reset_alignment(self):
        old = self.rotation()
        self.mdi('G10 L2 P0 R0')
        self.state = IDLE
        self.reload_preview()
        self.message('Sheet alignment reset (was {:.2f}\u00b0, X/Y origin kept)'.format(old))

    def timeout(self):
        # Stock laser timer, 750 ms after the button was pressed.
        try:
            h = self.h
            if not (self.btn.isDown() or getattr(h, 'extLaserButton', False)):
                return
            self.swallow_click = True
            if self.state in (FIRST, SECOND):
                self.state = IDLE
                self.p1 = None
                self.laser_on(False)
                self.enable_others(True)
                self.message('Sheet align cancelled')
            # In SHEET ALIGN or RESET ALIGN a long press does nothing.
            h.laserButtonState = 'laser'
        except Exception as e:
            self.message('Sheet align error: {}'.format(e), error=True)
        self.refresh(force=True)
