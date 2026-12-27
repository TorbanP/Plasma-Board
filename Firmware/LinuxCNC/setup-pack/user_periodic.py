# user_periodic.py - ArcRunner setup pack (QtPlasmaC 2.9.10)
#
# QtPlasmaC runs this file inside the screen about every 100 ms. It keeps two
# user-button labels in step with the machine state:
#
#   TORCH MODE / LASER MODE  follows the shared mode latch arcrunner.mode.out
#                            (1 = Laser Mode). The latch is changed by the
#                            touchscreen button and, later, by the gamepad
#                            (LB + A = Torch, LB + B = Laser), so the label
#                            stays right whichever one changed it.
#                            Laser Mode also lights the button up.
#   UNITS MM / UNITS INCH    follows the interpreter units (G21 = mm, G20 = inch),
#                            so it is also right after a G-code file changes units.
#
# Buttons are found by their code, so moving them to another slot is fine.
# QtPlasmaC 2.9.10 has no built-in two-state button label (the ";;" syntax is 2.10+).

try:
    _codes = self.iniButtonCodes
except Exception:
    _codes = []

try:
    _laser = bool(hal.get_value('arcrunner.mode.out'))
except Exception:
    # arcrunner_postgui.hal not loaded: fall back to the button's own pin
    try:
        _laser = bool(hal.get_value('qtplasmac.laser_touch'))
    except Exception:
        _laser = False

try:
    STATUS.stat.poll()
    _inch = (STATUS.stat.program_units == 1)   # 1 = inch, 2 = mm
except Exception:
    _inch = False

for _n in range(1, len(_codes)):
    _c = (_codes[_n] or '').lower()
    _b = 'button_{}'.format(_n)
    if 'qtplasmac.laser_touch' in _c:
        _want = 'LASER\nMODE' if _laser else 'TORCH\nMODE'
        if self.w[_b].text() != _want:
            self.w[_b].setText(_want)
        # Repaint every cycle: set_button_color() colours this toggle button from
        # its own pin (qtplasmac.laser_touch) just before this file runs, and that
        # pin can differ from the shared latch after the gamepad forces a mode.
        if _laser:
            self.button_active(_b)
        else:
            self.button_normal(_b)
    elif 'qtplasmac.units_toggle' in _c:
        _want = 'UNITS\nINCH' if _inch else 'UNITS\nMM'
        if self.w[_b].text() != _want:
            self.w[_b].setText(_want)
        # Repaint every cycle, after set_button_color() has coloured it from its pin.
        if _inch:
            self.button_active(_b)
        else:
            self.button_normal(_b)

# ---- ArcRunner jog buttons (append to user_periodic.py) ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen handler.
# The six jog buttons are QPushButtons whose stock look is a 40x40 SVG triangle
# icon that the handler installs, plus a per-button stylesheet that locks their
# background. This block, once the screen is up, clears that per-button
# stylesheet, removes the stock icon and puts a two-line label (arrow + axis)
# on each button. jog_buttons.qss (appended to torban_ca.qss) then styles them
# as 64x64 px square touch buttons. It re-applies itself if a SETTINGS colour
# change makes QtPlasmaC put the stock icon and stylesheet back.
# Nothing under /usr/share/qtvcp is modified.
try:
    from PyQt5.QtGui import QIcon
    _jog_labels = {
        'jog_y_plus': '▲\nY+',
        'jog_y_minus': '▼\nY-',
        'jog_x_minus': '◀\nX-',
        'jog_x_plus': '▶\nX+',
        'jog_z_plus': '▲\nZ+',
        'jog_z_minus': '▼\nZ-',
    }
    for _jn, _jt in _jog_labels.items():
        _jb = self.w[_jn]
        if _jb.text() != _jt or not _jb.icon().isNull() or _jb.styleSheet() != '':
            _jb.setStyleSheet('')
            _jb.setIcon(QIcon())
            _jb.setText(_jt)
except Exception:
    pass
# ---- end ArcRunner jog buttons ----

# ---- ArcRunner JOGGING panel layout (CONTINUOUS, FAST / SLOW, jog spacing) ----
# Runs about every 100 ms inside the screen, after the jog-button block above.
# 1. CONTINUOUS (#jogincrements): a plain combo box draws its text on the left.
#    Making it editable gives it a line edit, which is set read-only and centred,
#    so CONTINUOUS and the step sizes show in the middle. The line edit ignores
#    mouse clicks, so a tap anywhere on CONTINUOUS still opens the drop-down list.
# 2. Top row: CONTINUOUS is lined up with the left edge of the X- button and
#    FAST / SLOW with the right edge of the Z+ button (a stretch between them
#    pushes them apart). Their 64 px height comes from torban_ca.qss.
# 3. Jog buttons: the jog grid shares out spare height between its rows, which
#    makes the vertical gaps much bigger than the horizontal ones. The grid is
#    limited to the height of three 64 px rows plus two 8 px gaps and moved to
#    the bottom of the JOGGING panel, so the gaps match and the buttons sit lower.
# Nothing under /usr/share/qtvcp is modified.
try:
    from PyQt5.QtCore import Qt
    _ji = self.w['jogincrements']
    if not _ji.isEditable():
        _ji.setEditable(True)
        _ji.setInsertPolicy(_ji.NoInsert)
    _le = _ji.lineEdit()
    if _le is not None:
        if not _le.isReadOnly():
            _le.setReadOnly(True)
        if _le.alignment() != Qt.AlignCenter:
            _le.setAlignment(Qt.AlignCenter)
        if not _le.testAttribute(Qt.WA_TransparentForMouseEvents):
            _le.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        if _le.focusPolicy() != Qt.NoFocus:
            _le.setFocusPolicy(Qt.NoFocus)
        if _le.font() != _ji.font():
            _le.setFont(_ji.font())

    _top = self.w['frame_18'].layout()
    if not getattr(self, '_arcrunner_jog_top_done', False) and _top is not None:
        # frame_18 starts 1 px in from the JOGGING panel edge; X- starts at 5 px
        # and Z+ ends 2 px before the right edge.
        _top.setContentsMargins(4, 2, 1, 0)
        _top.setSpacing(6)
        _top.insertStretch(1, 1)
        self._arcrunner_jog_top_done = True

    _grid_frame = self.w['jog_grid']
    _grid = _grid_frame.layout()
    if _grid is not None:
        if _grid.verticalSpacing() != 8:
            _grid.setVerticalSpacing(8)
        _want_h = 3 * 64 + 2 * 8
        if _grid_frame.maximumHeight() != _want_h:
            _grid_frame.setMaximumHeight(_want_h)
        _vl = self.w['jog_frame'].layout()
        if _vl is not None and _vl.alignment() != Qt.AlignBottom:
            _vl.setAlignment(_grid_frame, Qt.AlignBottom)
except Exception:
    pass
# ---- end ArcRunner JOGGING panel layout ----
