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
#                            This button now sits in the DRO top bar (see the
#                            DRO top bar block further down), not in BUTTONS.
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

# ---- ArcRunner wide G-CODE / DRO column ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# In the stock 16:9 screen (qtplasmac.ui) the right-hand column that holds the
# G-CODE display and the DRO (dro_gcode_frame) is locked to exactly 320 px
# (minimum width = maximum width = 320). On a 1920x1080 screen that makes long
# G-code lines (G2/G3 arcs with X Y I J) hard to read.
# This raises that lock to 530 px. The extra 210 px comes from the preview
# column on the left (main_c1), which has wide black margins beside the square
# table view. (The preview drawing scales with its width, so the zoom is corrected below to keep the table the same size.) The two middle columns
# (BUTTONS 136 px, CONTROL / SENSOR / THC / JOGGING 268 px) keep their widths.
# Nothing under /usr/share/qtvcp is modified.
try:
    _dgf = self.w['dro_gcode_frame']
    if _dgf.maximumWidth() != 530:
        _dgf.setMinimumWidth(530)
        _dgf.setMaximumWidth(530)
except Exception:
    pass
# ---- end ArcRunner wide G-CODE / DRO column ----

# ---- ArcRunner preview zoom correction for the wider G-CODE / DRO column ----
# QtPlasmaC's preview scales its drawing with the preview WIDTH: in
# redraw_ortho() the horizontal half-span is k = distance ** 0.55555, spread
# across the whole widget width. Narrowing the preview from 1138 px to 928 px
# would therefore shrink the table view to about 82 %, even though there is
# black margin around it. To keep the table the same size on screen, the
# preview zoom distance is multiplied by (new width / old width) ** (1 / 0.55555).
# The old width is the current preview width plus the 210 px the column gained.
# It is applied once, after the preview width has stopped changing, and
# gcodegraphics.set_eyepoint (used by the Z / P / T view buttons and by program
# loads to fit the view) is wrapped so later automatic fits get the same
# correction. Zoom in / out and the mouse wheel change the distance directly,
# so they keep working from the corrected zoom.
try:
    _gg = self.w['gcodegraphics']
    _gw = _gg.width()
    if _gw > 300:
        if getattr(self, '_arcrunner_preview_last_w', None) == _gw:
            self._arcrunner_preview_stable = getattr(self, '_arcrunner_preview_stable', 0) + 1
        else:
            self._arcrunner_preview_stable = 0
        self._arcrunner_preview_last_w = _gw
        if self._arcrunner_preview_stable >= 10 and not getattr(self, '_arcrunner_preview_zoom_hooked', False):
            _factor = (_gw / float(_gw + 210)) ** (1.0 / 0.55555)
            _gg.distance = _gg.distance * _factor
            _orig_set_eyepoint = _gg.set_eyepoint
            def _arcrunner_set_eyepoint(distance, _o=_orig_set_eyepoint, _f=_factor):
                _o(distance * _f)
            _gg.set_eyepoint = _arcrunner_set_eyepoint
            _gg.updateGL()
            self._arcrunner_preview_zoom_hooked = True
except Exception:
    pass
# ---- end ArcRunner preview zoom correction ----

# ---- ArcRunner user-button hover tooltips ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# QtPlasmaC's own tooltips (qtvcp/lib/qtplasmac/tooltips.py) only say
# "User button #N configured in the SETTINGS tab" for every user button, and it
# rewrites them whenever the SETTINGS "Tool tips" checkbox changes.
# This block gives each ArcRunner user button a plain-English description.
# Buttons are matched by their code (then by their name), so moving a button to
# another slot keeps the right tooltip. Empty slots get no tooltip.
# When "Tool tips" is switched off, QtPlasmaC's cleared tooltips are left alone.
try:
    _tip_by_code = [
        ('window_ctl.py fullscreen', 'Toggle fullscreen window mode'),
        ('window_ctl.py close', 'Close ArcRunner (QtPlasmaC)'),
        ('probe-test', 'Touch off the sheet with the float switch and hold at pierce height for 10 s (no arc)'),
        ('single-cut', 'Quick straight-line cut without loading a G-code file'),
        ('cut-type', 'Return to normal G-code program cutting mode'),
        ('torch-pulse', 'Fire the plasma torch for 0.5 s in place to test arc and air'),
        ('framing', 'Dry-run the outer bounding box of the loaded part with the torch off'),
        ('change-consumables', 'While paused, move the torch to the front edge to change consumables; press again to return'),
        ('toggle-halpin qtplasmac.ext_out_0', 'Open the sub-tank air valve (OUT4) to raise the water table level'),
        ('toggle-halpin qtplasmac.ext_out_1', 'Open the drain/vent valve (OUT5) to lower the water table level'),
        ('toggle-halpin qtplasmac.ext_out_2', 'Toggle automatic water-table drain after the job completes'),
        ('toggle-halpin qtplasmac.units_toggle', 'Switch DRO and jog units between millimeters (G21) and inches (G20)'),
        ('open_manual.py', 'Open the ArcRunner Operator & Setup Manual (PDF)'),
        ('user-manual', 'Open the built-in LinuxCNC QtPlasmaC documentation'),
        ('toggle-halpin qtplasmac.laser_touch', 'Toggle between Plasma Torch mode and 5 V Alignment Laser mode (applies the laser X/Y offset; synced with gamepad LB+A / LB+B)'),
    ]
    # G-code buttons are matched by name, because their coordinates can change.
    _tip_by_name = {
        'GOTO HOME': 'Rapid the torch to machine zero (X0 Y0) at safe Z height',
        'PARK': 'Move the gantry out of the way to a safe position for loading and unloading material',
        'SAFE PARK': 'Move the gantry out of the way to a safe position for loading and unloading material',
    }
    if self.w.chk_tool_tips.isChecked():
        try:
            _tip_codes = self.iniButtonCodes
        except Exception:
            _tip_codes = []
        for _n in range(1, 21):
            _tb = self.w['button_{}'.format(_n)]
            _tc = ((_tip_codes[_n] if _n < len(_tip_codes) else '') or '').strip().lower()
            _tn = ' '.join(_tb.text().split()).upper()
            _want = ''
            if _tc:
                if _tn in _tip_by_name:
                    _want = _tip_by_name[_tn]
                else:
                    for _key, _txt in _tip_by_code:
                        if _key in _tc:
                            _want = _txt
                            break
            if _tb.toolTip() != _want:
                _tb.setToolTip(_want)
except Exception:
    pass
# ---- end ArcRunner user-button hover tooltips ----

# ---- ArcRunner UNITS MM / UNITS INCH button in the DRO top bar ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# The UNITS MM / UNITS INCH toggle used to be user button 14. It now lives in the
# top row of the DRO panel, in the gap between WCS G54 and CAMERA, so it sits
# right above the readout whose units it changes (and frees a BUTTONS slot).
# Once, this block creates a QPushButton named arcrunner_units_btn and puts it in
# frame_10's row (wcs_button, spacer, CAMERA, LASER), with a stretch on each side
# so it is centred in that gap. It copies CAMERA's height and font.
# A click flips qtplasmac.units_toggle through the screen's own pin object
# (self.unitsTogglePin, made by qtplasmac_custom.py). dro_units.py --watch sees
# the flip and switches G21 <-> G20 while the machine is on and idle.
# The label follows the interpreter units (G21 = UNITS MM, G20 = UNITS INCH), so
# it is also right after a G-code file changes units; inch lights the button up.
# It is enabled exactly when the WATER UP toggle button is enabled (machine on),
# the same rule the old user button followed.
# Nothing under /usr/share/qtvcp is modified.
try:
    from PyQt5.QtWidgets import QPushButton, QSpacerItem, QSizePolicy
    from PyQt5.QtCore import Qt as _QtNS
    _ub = getattr(self, '_arcrunner_units_btn', None)
    if _ub is None:
        _row = self.w['frame_10'].layout()
        _cam_i = -1
        for _i in range(_row.count()):
            if _row.itemAt(_i).widget() is self.w['camera']:
                _cam_i = _i
                break
        if _row is not None and _cam_i >= 0:
            _cam = self.w['camera']
            _ub = QPushButton(_cam.parentWidget())
            _ub.setObjectName('arcrunner_units_btn')
            _ub.setText('UNITS MM')
            _h = _cam.height() if _cam.height() >= 30 else 40
            _ub.setFixedHeight(_h)
            _ub.setMinimumWidth(112)
            _ub.setMaximumWidth(112)
            _ub.setFont(_cam.font())
            _ub.setFocusPolicy(_QtNS.NoFocus)
            _row.insertWidget(_cam_i, _ub)
            _row.insertSpacerItem(_cam_i + 1, QSpacerItem(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum))
            self._arcrunner_units_btn = _ub
            # Registered under its name so button_active() / button_normal() can colour it.
            try:
                self.w['arcrunner_units_btn'] = _ub
            except Exception:
                pass

            def _arcrunner_units_clicked(_checked=False, _self=self):
                try:
                    _pin = _self.unitsTogglePin
                    _pin.set(not _pin.get())
                except Exception:
                    pass
            _ub.clicked.connect(_arcrunner_units_clicked)
    if _ub is not None:
        # The stock spacer between WCS and the button has a 64 px size hint,
        # which would push the button off-centre. Drop that hint so the spacers
        # on both sides share the gap equally and the button sits in the middle.
        try:
            _row = self.w['frame_10'].layout()
            for _i in range(_row.count()):
                if _row.itemAt(_i).widget() is _ub and _i >= 1:
                    _lsp = _row.itemAt(_i - 1).spacerItem()
                    if _lsp is not None and _lsp.sizeHint().width() != 0:
                        _lsp.changeSize(0, 20, QSizePolicy.Expanding, QSizePolicy.Minimum)
                        _row.invalidate()
                    break
        except Exception:
            pass
        _want = 'UNITS INCH' if _inch else 'UNITS MM'
        if _ub.text() != _want:
            _ub.setText(_want)
        if getattr(self, '_arcrunner_units_inch_shown', None) != _inch:
            try:
                if _inch:
                    self.button_active('arcrunner_units_btn')
                else:
                    self.button_normal('arcrunner_units_btn')
                self._arcrunner_units_inch_shown = _inch
            except Exception:
                pass
        try:
            _en = bool(self.w['button_11'].isEnabled())
            if _ub.isEnabled() != _en:
                _ub.setEnabled(_en)
        except Exception:
            pass
        try:
            _tip_on = self.w.chk_tool_tips.isChecked()
        except Exception:
            _tip_on = True
        _tip = 'Switch DRO and jog units between millimeters (G21) and inches (G20)' if _tip_on else ''
        if _ub.toolTip() != _tip:
            _ub.setToolTip(_tip)
except Exception:
    pass
# ---- end ArcRunner UNITS MM / UNITS INCH button in the DRO top bar ----

# ---- ArcRunner taller BUTTONS panel (8 rows of 2 below EDIT / MDI) ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# With LASER HEIGHT removed and UNITS MM moved to the DRO top bar, the BUTTONS
# panel has 16 user buttons (slots 1-16, 8 rows of 2) plus EDIT / MDI.
# Slots 17-20 are empty; this hides them so their two rows take no space.
# Every button in the grid is locked to at most 40 px high in qtplasmac.ui, which
# left an empty gap under the last row. This lifts that limit on EDIT, MDI and
# button_1..button_16, lets them expand vertically, and gives grid rows 0-8 the
# same stretch, so the 9 rows grow evenly and fill the panel down to the bottom.
# QtPlasmaC hides user buttons itself when the BUTTONS panel is resized
# (size_changed, based on the EDIT button height). With taller buttons it would
# think fewer rows fit and hide slots 15-16, so size_changed is replaced once by
# a version that always shows slots 1-16 and hides 17-20.
# Nothing under /usr/share/qtvcp is modified.
try:
    from PyQt5.QtWidgets import QSizePolicy as _QSP
    if not getattr(self, '_arcrunner_btn_size_hooked', False):
        def _arcrunner_size_changed(_obj, _self=self):
            for _n in range(1, 17):
                _self.w['button_{}'.format(_n)].show()
            for _n in range(17, 21):
                _self.w['button_{}'.format(_n)].hide()
        self.size_changed = _arcrunner_size_changed
        self._arcrunner_btn_size_hooked = True
    for _n in range(17, 21):
        _hb = self.w['button_{}'.format(_n)]
        if not _hb.isHidden():
            _hb.hide()
    _tall = [self.w['file_edit'], self.w['mdi_show']] + [self.w['button_{}'.format(_n)] for _n in range(1, 17)]
    for _tb in _tall:
        if _tb.isHidden():
            _tb.show()
        if _tb.maximumHeight() != 16777215:
            _tb.setMaximumHeight(16777215)
        if _tb.minimumHeight() != 40:
            _tb.setMinimumHeight(40)
        _sp = _tb.sizePolicy()
        if _sp.verticalPolicy() != _QSP.Expanding:
            _sp.setVerticalPolicy(_QSP.Expanding)
            _tb.setSizePolicy(_sp)
    # The BUTTONS frame is a vertical box: title, button grid, then a vertical
    # spacer (verticalSpacer) that soaks up all spare height. Shrink that spacer
    # to nothing and give the grid the stretch, so the grid gets the full height.
    _bfl = self.w['button_frame'].layout()
    if _bfl is not None:
        for _i in range(_bfl.count()):
            _it = _bfl.itemAt(_i)
            if _it.layout() is not None and _it.layout().objectName() == 'button_grid':
                if _bfl.stretch(_i) != 1:
                    _bfl.setStretch(_i, 1)
            _spi = _it.spacerItem()
            if _spi is not None and _spi.sizeHint().height() != 0:
                _spi.changeSize(0, 0, _QSP.Minimum, _QSP.Fixed)
                _bfl.invalidate()
    _bg = self.w['button_grid']
    for _r in range(0, 9):
        if _bg.rowStretch(_r) != 1:
            _bg.setRowStretch(_r, 1)
    for _r in range(9, 11):
        if _bg.rowStretch(_r) != 0:
            _bg.setRowStretch(_r, 0)
except Exception:
    pass
# ---- end ArcRunner taller BUTTONS panel ----
