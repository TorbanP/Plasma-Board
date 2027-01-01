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
#    mouse clicks, but that alone does NOT open the list: an editable combo box
#    only opens its drop-down when the arrow is clicked, and the ArcRunner
#    stylesheet makes every combo box arrow 0 px wide. So a click filter on
#    CONTINUOUS (below) opens the drop-down list on any tap.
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

    # Click filter: open the step list on a tap anywhere on CONTINUOUS.
    # Installed once; the reference is kept on the combo box so it is not
    # garbage-collected.
    if getattr(_ji, '_arcrunner_popup_filter', None) is None:
        from PyQt5.QtCore import QObject, QEvent

        class _ArcRunnerJogIncPopupFilter(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.MouseButtonPress:
                    if ev.button() == Qt.LeftButton and obj.isEnabled():
                        obj.showPopup()
                    return True
                if ev.type() == QEvent.MouseButtonRelease:
                    return True
                return False

        _ji._arcrunner_popup_filter = _ArcRunnerJogIncPopupFilter(_ji)
        _ji.installEventFilter(_ji._arcrunner_popup_filter)

    # Taller rows in the step list (at least 48 px, easy to tap). The
    # stylesheet rule for these rows is ignored by Qt while the combo box is
    # editable, but an editable combo box does honour a per-item size hint.
    from PyQt5.QtCore import QSize
    for _i in range(_ji.count()):
        _sh = _ji.itemData(_i, Qt.SizeHintRole)
        if _sh is None or _sh.height() < 48:
            _ji.setItemData(_i, QSize(0, 48), Qt.SizeHintRole)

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
        ('band_frame.py', 'Trace a rubber-band outline (the tightest outline) around the cut paths of the loaded program with the torch off'),
        ('cut_setup.py', 'Open the ArcRunner Cut Setup window to review kerf offsets, cut directions, and lead-ins for the loaded LightBurn file'),
        ('framing', 'Dry-run the outer bounding box (rectangle) of the loaded part with the torch off'),
        ('change-consumables', 'Move the torch to the change-tip position (safe Z then XY when idle; press again to return when paused)'),
        ('toggle-halpin qtplasmac.ext_out_0', 'Open the sub-tank air valve (OUT4) to raise the water table level'),
        ('toggle-halpin qtplasmac.ext_out_1', 'Open the drain/vent valve (OUT5) to lower the water table level'),
        ('toggle-halpin qtplasmac.ext_out_2', 'Toggle automatic water-table drain after the job completes'),
        ('toggle-halpin qtplasmac.units_toggle', 'Switch DRO and jog units between millimeters (G21) and inches (G20)'),
        ('open_manual.py', 'Open the ArcRunner Operator & Setup Manual (PDF)'),
        ('user-manual', 'Open the built-in LinuxCNC QtPlasmaC documentation'),
        ('gcode_reference.py', 'Open the G-code cheat sheet: a plain-language reference of the LinuxCNC and QtPlasmaC G-codes (reference only)'),
        ('toggle-halpin qtplasmac.laser_touch', 'Toggle between Plasma Torch mode and 5 V Alignment Laser mode (applies the laser X/Y offset; synced with gamepad LB+A / LB+B)'),
    ]
    # G-code buttons are matched by name, because their coordinates can change.
    _tip_by_name = {
        'GOTO HOME': 'Rapid the torch to machine zero (X0 Y0) at safe Z height',
        'PARK': 'Move the gantry out of the way to a safe position for loading and unloading material',
        'SAFE PARK': 'Move the gantry out of the way to a safe position for loading and unloading material',
        'CALC': 'Open the calculator: LinuxCNC built-in calculator for shop maths (no machine motion)',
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
            _ub.setText('UNITS\nMM')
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
        _want = 'UNITS\nINCH' if _inch else 'UNITS\nMM'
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
            # Units switch through an MDI command, so only allow it while the machine is on and idle.
            _en = bool(STATUS.is_on_and_idle())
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

# ---- ArcRunner wider axis zero menu ----
# The stock stylesheet fixes menu items at 68 px wide, which clips
# "Divide By 2" and "Set To Last" in the 0 menu beside each axis.
try:
    if not getattr(self, '_arcrunner_axis_menu_wide', False):
        for _ax in ('touch_x', 'touch_y', 'touch_z', 'touch_a', 'touch_b'):
            _menu = self.w[_ax].menu()
            if _menu is not None:
                _menu.setStyleSheet('QMenu::item { width: 130px; padding: 8px 10px 8px 10px; }')
        self._arcrunner_axis_menu_wide = True
except Exception:
    pass
# ---- end ArcRunner wider axis zero menu ----

# ---- ArcRunner BUTTONS panel (8 rows of 2 below EDIT / MDI, plus a bottom row) ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# With LASER HEIGHT removed and UNITS MM moved to the DRO top bar, the BUTTONS
# panel has 16 user buttons (slots 1-16, 8 rows of 2) plus EDIT / MDI.
# Slots 17 and 18 (GOTO HOME, CUT SETUP) live in the DRO top bar, so grid row 9
# is empty.
# Dec 28, 2026: slots 19 and 20 (grid row 10) are the new bottom row:
#   19 = G-CODE REF, opens gcode_reference.py (the G-code cheat sheet)
#   20 = CALC, opens LinuxCNC's built-in calculator as a shop calculator
#        (shop_calc.py). It replaced the old disabled SPARE placeholder.
# So the panel now shows 10 rows: EDIT / MDI + 8 rows of slots 1-16 + the new row.
# The BUTTONS section keeps its size, so the 10 rows share the height that 9 rows
# used before and each button gets a little shorter (about 57 px instead of about
# 64 px on a 1080p screen).
# Every button in the grid is locked to at most 40 px high in qtplasmac.ui, which
# left an empty gap under the last row. This lifts that limit on EDIT, MDI,
# button_1..button_16, button_19 and button_20, lets them expand vertically, and
# gives their grid rows the same stretch, so the rows share the height evenly and
# fill the panel down to the bottom. The minimum height stays 40 px, because the
# buttons are still taller than that.
# QtPlasmaC hides user buttons itself when the BUTTONS panel is resized
# (size_changed, based on the EDIT button height). With the rows sharing the
# height it would think fewer rows fit and hide some slots, so size_changed is
# replaced once by a version that always shows slots 1-16 and 19-20.
# Nothing under /usr/share/qtvcp is modified.
try:
    from PyQt5.QtWidgets import QSizePolicy as _QSP
    if not getattr(self, '_arcrunner_btn_size_hooked', False):
        def _arcrunner_size_changed(_obj, _self=self):
            for _n in range(1, 17):
                _self.w['button_{}'.format(_n)].show()
            _self.w['button_17'].show()
            _self.w['button_18'].show()
            _self.w['button_19'].show()
            _self.w['button_20'].show()
        self.size_changed = _arcrunner_size_changed
        self._arcrunner_btn_size_hooked = True
    _tall = ([self.w['file_edit'], self.w['mdi_show']]
             + [self.w['button_{}'.format(_n)] for _n in range(1, 17)]
             + [self.w['button_19'], self.w['button_20']])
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
    # Slot 20 is CALC (shop_calc.py). Its code is an external no-op, so
    # QtPlasmaC keeps it enabled; the press opens the calculator.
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
    # Rows 0-8: EDIT / MDI and slots 1-16. Row 9: empty (slots 17-18 moved out).
    # Row 10: slots 19-20, the new bottom row.
    for _r in list(range(0, 9)) + [10]:
        if _bg.rowStretch(_r) != 1:
            _bg.setRowStretch(_r, 1)
    if _bg.rowStretch(9) != 0:
        _bg.setRowStretch(9, 0)
except Exception:
    pass
# ---- end ArcRunner BUTTONS panel ----

# ---- ArcRunner EDIT button label ----
# The stock EDIT button at the top of the BUTTONS panel (file_edit, next to MDI)
# is relabelled "EDIT\nG-CODE" so it is clear it opens the G-code editor.
# QtPlasmaC rewrites that label itself in preview_stack_changed(): it sets
# "EDIT\nCLOSE" while the editor is open and "EDIT" whenever the preview goes
# back to any other view. So the label is checked on every periodic tick (about
# every 100 ms) and put back when QtPlasmaC has reset it to "EDIT". While the
# editor is open the stock "EDIT\nCLOSE" is left alone.
try:
    _fe = self.w['file_edit']
    if _fe.text() == 'EDIT':
        _fe.setText('EDIT\nG-CODE')
except Exception:
    pass
# ---- end ArcRunner EDIT button label ----


# ---- ArcRunner GOTO HOME in the DRO top bar ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# GOTO HOME moved out of the BUTTONS panel into the top row of the DRO panel,
# directly right of HOME ALL. It is still the real user button in slot 17, so
# QtPlasmaC runs its G-code and enables it only when the machine is on, idle and
# homed, exactly as before. Once, this block takes button_17 out of the BUTTONS
# grid and puts it into frame_10's row (WCS, spacer, UNITS MM, spacer, CAMERA,
# LASER) in front of WCS. It is sized like HOME ALL and copies its font.
# The taller-buttons block above keeps slot 17 shown.
# Nothing under /usr/share/qtvcp is modified.
try:
    _gh = self.w['button_17']
    if not getattr(self, '_arcrunner_goto_home_moved', False):
        _row = self.w['frame_10'].layout()
        _wcs_i = -1
        for _i in range(_row.count()):
            if _row.itemAt(_i).widget() is self.w['wcs_button']:
                _wcs_i = _i
                break
        if _wcs_i >= 0:
            _grid = self.w['button_grid']
            _grid.removeWidget(_gh)
            _gh.setParent(self.w['frame_10'])
            _ha = self.w['home_all']
            _gh.setFixedHeight(_ha.height() if _ha.height() >= 30 else 40)
            _gh.setMinimumWidth(76)
            _gh.setMaximumWidth(76)
            _gh.setFont(_ha.font())
            _row.insertWidget(_wcs_i, _gh)
            _gh.show()
            self._arcrunner_goto_home_moved = True
    if getattr(self, '_arcrunner_goto_home_moved', False) and _gh.isHidden():
        _gh.show()
except Exception:
    pass
# ---- end ArcRunner GOTO HOME in the DRO top bar ----

# ---- ArcRunner BAND FRAME button ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# Once, connects the BAND FRAME button's pressed signal to the handler in
# qtplasmac_custom.py, which runs QtPlasmaC's frame_job() with the rubber-band
# outline. BAND FRAME is enabled exactly when BOX FRAME (the framing button) is
# enabled: a program is loaded and the machine is on, idle and homed.
try:
    _band = getattr(self, 'arcrunnerBand', None)
    if _band is not None:
        if _band['slot'] is None:
            _band['slot'] = self.arcrunnerBandButton()
        _bn = _band['slot']
        if _bn is not None:
            _bb = self.w['button_{}'.format(_bn)]
            if not _band['hooked']:
                _bb.pressed.connect(self.arcrunnerBandPressed)
                _band['hooked'] = True
            _fb = getattr(self, 'frButton', '')
            if _fb:
                _en = bool(self.w[_fb].isEnabled())
                if _bb.isEnabled() != _en:
                    _bb.setEnabled(_en)
except Exception:
    pass
# ---- end ArcRunner BAND FRAME button ----

# ---- ArcRunner larger top bars and CONTROL enable boxes ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# The thin green bars across the top (MATERIAL, MACHINE, ARC, CLEAR / OPEN /
# RELOAD) are locked to about 16 px in qtplasmac.ui, which is hard to hit on a
# touchscreen. This lifts those locks and sets them to about 44 px.
# The extra height comes from the preview on the left and from CONTROL on the
# right. The preview scales with its WIDTH, so a shorter preview keeps the table
# the same size on screen (there is black margin above and below the table).
# CONTROL has spare vertical gaps, so its ENABLE boxes can grow too.
# BUTTONS and JOGGING keep their size: the MACHINE column frame stays 364 px,
# so a taller MACHINE title only shortens the feed/rapid/jog sliders a little.
# Colours, borders and the drop-down arrow are in qtplasmac_custom.qss.
try:
    if not getattr(self, '_arcrunner_topbars_done', False):
        _H = 44
        for _name in ('material_label', 'material_selector', 'velocity_label', 'velocity_show',
                      'machine_label', 'arc_label', 'file_clear', 'file_open', 'file_reload'):
            _w = self.w[_name]
            _w.setMinimumHeight(_H)
            _w.setMaximumHeight(_H)
        self.w['frame_22'].setMinimumHeight(_H)
        self.w['frame_22'].setMaximumHeight(_H + 4)
        self.w['frame_21'].setMinimumHeight(_H)
        # ESTOP / POWER are already 40 px; match the 44 px bars.
        for _name in ('estop', 'power'):
            self.w[_name].setMinimumHeight(_H)
            self.w[_name].setMaximumHeight(_H)
        # Larger labels in CONTROL / SENSOR / THC.
        for _name in ('torch_enable', 'cornerlock_enable', 'voidlock_enable', 'use_auto_volts',
                      'ohmic_probe_enable', 'mesh_enable', 'ignore_arc_ok', 'pmx485_enable',
                      'thc_enable'):
            try:
                _cb = self.w[_name]
                _cb.setMinimumHeight(40)
            except Exception:
                pass
        for _name in ('frame_28', 'frame_29', 'frame_27', 'voidlock_frm', 'frame_30', 'pmx485_frame'):
            try:
                self.w[_name].setMinimumHeight(42)
            except Exception:
                pass
        self._arcrunner_topbars_done = True
except Exception:
    pass
# ---- end ArcRunner larger top bars and CONTROL enable boxes ----

# ---- ArcRunner RELOAD width and DRO top-row alignment ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# RELOAD is locked to 60 px wide. With the taller 13 pt top-bar font the word
# RELOAD is wider than that, so the last letter was cut off. This widens RELOAD
# to 80 px (OPEN gives up the space). CLEAR stays 60 px; its text already fits.
#
# In the DRO top row, frame_10 sits exactly over the coordinate readouts.
# It holds GOTO HOME, WCS G54, UNITS MM, CAMERA and LASER. Two expanding
# spacers beside UNITS MM left uneven gaps. This removes those spacers, sets
# the gap to the same 4 px used between the DRO boxes, and gives the five
# buttons the same stretch so they share the width equally. Their outer edges
# stay flush with the left and right edges of the coordinate boxes.
# HOME ALL stays over the HOME column and the axis-letter column, and X0Y0
# stays over the zero buttons, so the row lines up with the columns below.
try:
    from PyQt5.QtWidgets import QSizePolicy as _QSP2
    _rel = self.w['file_reload']
    if _rel.minimumWidth() != 80 or _rel.maximumWidth() != 80:
        _rel.setMinimumWidth(80)
        _rel.setMaximumWidth(80)
    # Keep RELOAD off the right edge of the screen. The top-bar layout had a
    # 0 px right margin, so the button sat flush against the edge.
    _rel_lay = _rel.parentWidget().layout() if _rel.parentWidget() is not None else None
    if _rel_lay is not None:
        _m = _rel_lay.contentsMargins()
        if _m.right() != 10:
            _rel_lay.setContentsMargins(_m.left(), _m.top(), 10, _m.bottom())
    _row = self.w['frame_10'].layout()
    if _row is not None:
        # Five buttons in frame_10: GOTO HOME, WCS G54, UNITS MM, CAMERA, LASER.
        # Spacing 0 and margins 0 put them edge to edge. Equal stretch and an
        # Ignored horizontal policy keep the widths equal even when labels differ.
        # One fixed height matches HOME ALL. HOME ALL, X0Y0 and grid spacing stay.
        if _row.spacing() != 0:
            _row.setSpacing(0)
        _rm = _row.contentsMargins()
        if (_rm.left(), _rm.top(), _rm.right(), _rm.bottom()) != (0, 0, 0, 0):
            _row.setContentsMargins(0, 0, 0, 0)
        for _i in reversed(range(_row.count())):
            _sp = _row.itemAt(_i).spacerItem()
            if _sp is not None:
                _row.takeAt(_i)
        _hh = self.w['home_all'].height()
        _btns = [self.w['button_17'], self.w['button_18'], self.w['wcs_button'], getattr(self, '_arcrunner_units_btn', None),
                 self.w['camera'], self.w['laser']]
        for _b in _btns:
            if _b is None:
                continue
            if _b.minimumWidth() != 0:
                _b.setMinimumWidth(0)
            if _b.maximumWidth() != 16777215:
                _b.setMaximumWidth(16777215)
            if _hh >= 30:
                if _b.minimumHeight() != _hh:
                    _b.setMinimumHeight(_hh)
                if _b.maximumHeight() != _hh:
                    _b.setMaximumHeight(_hh)
            _pol = _b.sizePolicy()
            if _pol.horizontalPolicy() != _QSP2.Ignored:
                _pol.setHorizontalPolicy(_QSP2.Ignored)
                _b.setSizePolicy(_pol)
        for _i in range(_row.count()):
            if _row.itemAt(_i).widget() is not None and _row.stretch(_i) != 1:
                _row.setStretch(_i, 1)
except Exception:
    pass
# ---- end ArcRunner RELOAD width and DRO top-row alignment ----




# ---- ArcRunner wider material dropdown scrollbar ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# The scrollbar in the MATERIAL dropdown is the stock narrow bar, hard to grab
# with a finger. This sets that scrollbar to 38 px wide. The popup is as wide
# as the material bar, so the material names still fit beside the wider bar.
# Colours are in qtplasmac_custom.qss and match the other scrollbars.
try:
    _mv = self.w['material_selector'].view()
    _sb = _mv.verticalScrollBar()
    if _sb.minimumWidth() != 38 or _sb.maximumWidth() != 38:
        _sb.setMinimumWidth(38)
        _sb.setMaximumWidth(38)
        _sb.setFixedWidth(38)
    # The stock stylesheet sets QScrollBar:vertical { width: 20px }, which wins
    # over setFixedWidth. A stylesheet on this scrollbar itself overrides that,
    # so the groove and the handle are both drawn about 38 px wide.
    if not getattr(self, '_arcrunner_mat_sb_styled', False):
        _sb.setStyleSheet(
            'QScrollBar:vertical { width: 38px; background: #0b140d; border: 0px; margin: 0px; }'
            'QScrollBar::handle:vertical { background: #5cff8d; border: 2px solid #5cff8d;'
            ' border-radius: 6px; margin: 3px; min-height: 48px; }'
            'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }'
            'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #0b140d; }'
        )
        self._arcrunner_mat_sb_styled = True
except Exception:
    pass
# ---- end ArcRunner wider material dropdown scrollbar ----

# ---- ArcRunner BOX FRAME / BAND FRAME mode labels ----
# QtPlasmaC runs user_periodic.py about every 100 ms, inside the screen.
# BOX FRAME and BAND FRAME follow the shared Torch/Laser mode latch
# (arcrunner.mode.out, 1 = Laser Mode). A third line on each button says
# which head will trace: TORCH or LASER. The font is reduced only if needed
# so the three lines fit in the current button height.
try:
    try:
        _frame_laser = bool(hal.get_value('arcrunner.mode.out'))
    except Exception:
        _frame_laser = False
    _mode_word = 'LASER' if _frame_laser else 'TORCH'
    try:
        _fcodes = self.iniButtonCodes
    except Exception:
        _fcodes = []
    for _n in range(1, len(_fcodes)):
        _c = (_fcodes[_n] or '').lower()
        if 'band_frame.py' in _c:
            _want = 'BAND\nFRAME\n' + _mode_word
            _tip = ('Trace a rubber-band outline around the cut paths of the loaded program '
                    'with the alignment laser, using the laser X/Y offset. If the laser path '
                    'would go outside the axis limits, QtPlasmaC offers to trace with the torch instead.'
                    if _frame_laser else
                    'Trace a rubber-band outline around the cut paths of the loaded program '
                    'with the torch, with no laser offset.')
        elif 'framing' in _c:
            _want = 'BOX\nFRAME\n' + _mode_word
            _tip = ('Dry-run the outer bounding box of the loaded part with the alignment laser, '
                    'using the laser X/Y offset. If the laser path would go outside the axis limits, '
                    'QtPlasmaC offers to trace with the torch instead.'
                    if _frame_laser else
                    'Dry-run the outer bounding box of the loaded part with the torch, with no laser offset.')
        else:
            continue
        _fb = self.w['button_{}'.format(_n)]
        if _fb.text() != _want:
            _fb.setText(_want)
        try:
            if self.w.chk_tool_tips.isChecked():
                if _fb.toolTip() != _tip:
                    _fb.setToolTip(_tip)
        except Exception:
            pass
        if not getattr(_fb, '_arcrunner_three_line_font', False):
            _f = _fb.font()
            if _f.pointSize() > 9:
                _f.setPointSize(9)
                _fb.setFont(_f)
            _fb._arcrunner_three_line_font = True
except Exception:
    pass
# ---- end ArcRunner BOX FRAME / BAND FRAME mode labels ----

# ---- ArcRunner laser offset pins ----
# Copy the saved laser offset onto qtplasmac.laser_offset_x / _y in millimetres.
# QtPlasmaC keeps self.laserOffsetX/Y in the current program units, so convert
# from inches when the DRO is in inches (program_units == 1).
try:
    _lox = float(self.laserOffsetX)
    _loy = float(self.laserOffsetY)
    if STATUS.stat.program_units == 1:
        _lox *= 25.4
        _loy *= 25.4
    self.arcrunnerLaserOffsetXPin.set(_lox)
    self.arcrunnerLaserOffsetYPin.set(_loy)
except Exception:
    pass
# ---- end ArcRunner laser offset pins ----


# ---- ArcRunner laser crosshair in the preview ----
# Preview only. In LASER MODE, draw a crosshair where the laser actually is.
# QtPlasmaC stores [LASER_OFFSET] as the machine move that puts the laser on
# the torch spot, so the laser position is the torch position minus that offset.
# The torch marker, the G-code, and the offsets are not changed.
# Hidden in TORCH MODE. Drawn from glcanon's user_plot(), which runs while the
# preview's view transform is still applied, so zoom, pan, and the existing
# zoom correction stay in effect. user_plot exceptions are ignored by glcanon,
# so a drawing error cannot blank the preview.
try:
    _gg = self.w['gcodegraphics']
    if not getattr(self, '_arcrunner_laser_crosshair_hooked', False):
        # Chain to whatever user_plot is already installed (the always-on
        # preview overlay and the tap-to-go marker). Replacing it outright
        # would silently drop those drawings.
        _ar_prev_user_plot = getattr(_gg, 'user_plot', None)
        def _arcrunner_laser_crosshair(_gg=_gg, _self=self, _prev=_ar_prev_user_plot):
            if callable(_prev):
                try:
                    _prev()
                except Exception:
                    pass
            try:
                # The always-on overlay already draws the green laser crosshair
                # in both modes; skip the fallback one so they are not doubled.
                if getattr(_self, 'arcrunnerPreviewOverlay', None) is not None:
                    return
                if not bool(hal.get_value('arcrunner.mode.out')):
                    return
                from OpenGL import GL
                _gg.stat.poll()
                pos = None
                try:
                    pos = _gg.lp.last(_gg.get_show_live_plot())
                except Exception:
                    pos = None
                if pos is None:
                    pos = list(_gg.stat.actual_position)
                # laserOffsetX/Y are in the current program units.
                _ox = float(_self.laserOffsetX)
                _oy = float(_self.laserOffsetY)
                if _gg.stat.program_units == 1:
                    _ox *= 25.4
                    _oy *= 25.4
                # Preview internal coordinates are inches. Position from the
                # live plot is in machine units (mm on this metric machine).
                _lu = (_gg.stat.linear_units or 1) * 25.4
                _x = (float(pos[0]) - _ox) / _lu
                _y = (float(pos[1]) - _oy) / _lu
                _z = float(pos[2]) / _lu
                # Crosshair size: about 8 mm, in internal inches.
                _arm = 8.0 / 25.4
                _gap = 2.0 / 25.4
                GL.glPushAttrib(GL.GL_ENABLE_BIT | GL.GL_LINE_BIT | GL.GL_CURRENT_BIT | GL.GL_DEPTH_BUFFER_BIT)
                GL.glDisable(GL.GL_LIGHTING)
                GL.glDisable(GL.GL_DEPTH_TEST)
                GL.glLineWidth(2.0)
                # Green #00FF66, matching the green alignment laser.
                GL.glColor3f(0.0, 1.0, 0.4)
                GL.glBegin(GL.GL_LINES)
                GL.glVertex3f(_x - _arm, _y, _z)
                GL.glVertex3f(_x - _gap, _y, _z)
                GL.glVertex3f(_x + _gap, _y, _z)
                GL.glVertex3f(_x + _arm, _y, _z)
                GL.glVertex3f(_x, _y - _arm, _z)
                GL.glVertex3f(_x, _y - _gap, _z)
                GL.glVertex3f(_x, _y + _gap, _z)
                GL.glVertex3f(_x, _y + _arm, _z)
                GL.glEnd()
                GL.glBegin(GL.GL_LINE_LOOP)
                import math
                for _i in range(24):
                    _a = 2.0 * math.pi * _i / 24.0
                    GL.glVertex3f(_x + _gap * 1.6 * math.cos(_a), _y + _gap * 1.6 * math.sin(_a), _z)
                GL.glEnd()
                GL.glPopAttrib()
            except Exception:
                pass
        _gg.user_plot = _arcrunner_laser_crosshair
        self._arcrunner_laser_crosshair_hooked = True
    _gg.updateGL()
except Exception:
    pass
# ---- end ArcRunner laser crosshair ----

# ---- ArcRunner plasma duty-cycle limiter ----
try:
    if getattr(self, 'arcrunnerDuty', None) is not None:
        self.arcrunnerDuty.tick()
except Exception:
    pass
# ---- end ArcRunner plasma duty-cycle limiter ----

# ---- ArcRunner tip-change reset prompts ----
try:
    if getattr(self, 'arcrunnerTipChange', None) is not None:
        self.arcrunnerTipChange.tick()
except Exception:
    pass
# ---- end ArcRunner tip-change reset prompts ----

# ---- ArcRunner job time estimate ----
try:
    if getattr(self, 'arcrunnerJobEstimate', None) is not None:
        self.arcrunnerJobEstimate.tick()
except Exception:
    pass
# ---- end ArcRunner job time estimate ----

# ---- ArcRunner CUT SETUP button (slot 18) in the DRO top bar ----
try:
    _cs = self.w['button_18']
    if not getattr(self, '_arcrunner_cut_setup_moved', False):
        _row = self.w['frame_10'].layout()
        _wcs_i = -1
        for _i in range(_row.count()):
            if _row.itemAt(_i).widget() is self.w['wcs_button']:
                _wcs_i = _i
                break
        if _wcs_i >= 0:
            _grid = self.w['button_grid']
            _grid.removeWidget(_cs)
            _cs.setParent(self.w['frame_10'])
            _ha = self.w['home_all']
            _cs.setFixedHeight(_ha.height() if _ha.height() >= 30 else 40)
            _cs.setFont(_ha.font())
            _row.insertWidget(_wcs_i, _cs)
            _cs.show()
            self._arcrunner_cut_setup_moved = True
except Exception:
    pass
# ---- end ArcRunner CUT SETUP button ----

# ---- ArcRunner LightBurn kerf filter tick ----
try:
    if getattr(self, 'arcrunnerKerf', None) is not None:
        self.arcrunnerKerf.tick()
except Exception:
    pass
# ---- end ArcRunner LightBurn kerf filter tick ----



# ---- ArcRunner bright current G-code line ----
# While a program runs, QtPlasmaC marks the current G-code line in the G-code
# display with a "background" marker. qtplasmac_handler.py set_color_styles()
# paints that marker with COLOR_OPTIONS "Background Alt" (#0b140d), which is
# almost the same as the display background (#050906), so the line is very hard
# to see. This block makes the current line a solid phosphor-green bar
# (#5cff8d) with dark text (#050906), like an inverted (lit) button.
#
# How it works:
#   - The current-line marker (marker 0) background is set to #5cff8d. A
#     background marker cannot change the text colour, so the text would be
#     green on green.
#   - A Scintilla indicator of style INDIC_TEXTFORE (indicator 20) is laid over
#     the text of the marked line and draws that text in #050906.
#   - Every pass, the block asks Scintilla which line carries marker 0
#     (SCI_MARKERNEXT). That follows moveMarker(), highlight_line(), clicks on
#     a line, and the marker being removed when a file is loaded or the
#     display is cleared, without replacing any QtPlasmaC method.
#   - The marker colour is re-applied every pass, so a SETTINGS colour change
#     (which calls set_color_styles() again) cannot bring the dark colour back
#     for longer than one ~100 ms cycle.
# Only gcode_display is changed; the G-code editor keeps its stock look.
# Background Alt itself is not changed. Everything is wrapped in try/except,
# and if anything fails the block turns itself off and leaves the stock look.
try:
    if not getattr(self, '_arcrunnerGcodeHLOff', False) and \
            getattr(getattr(self, 'w', None), 'gcode_display', None) is not None:
        from PyQt5.QtGui import QColor as _ArQColor

        _ar_hl = getattr(self, '_arcrunnerGcodeHL', None)
        if _ar_hl is None:
            _ar_hl = {'bar': '#5cff8d', 'text': '#050906', 'indic': 20,
                      'styled': False, 'line': None, 'start': -1, 'end': -1}
            self._arcrunnerGcodeHL = _ar_hl
        _ar_gd = self.w.gcode_display
        _ar_S = _ar_gd.SendScintilla
        _ar_marker = int(_ar_gd.CURRENT_MARKER_NUM)
        _ar_indic = _ar_hl['indic']

        if not _ar_hl['styled']:
            _ar_S(_ar_gd.SCI_INDICSETSTYLE, _ar_indic, _ar_gd.INDIC_TEXTFORE)
            _ar_tc = _ArQColor(_ar_hl['text'])
            # Scintilla colours are 0xBBGGRR
            _ar_S(_ar_gd.SCI_INDICSETFORE, _ar_indic, _ar_tc.red() | (_ar_tc.green() << 8) | (_ar_tc.blue() << 16))
            _ar_S(_ar_gd.SCI_INDICSETUNDER, _ar_indic, 0)
            _ar_hl['styled'] = True

        # Keep the bar colour, even after set_color_styles() reset it.
        _ar_want = _ArQColor(_ar_hl['bar'])
        # Set every pass: QScintilla 2.14 cannot read a marker colour back, and
        # setting the same colour again does not repaint anything.
        _ar_gd.setMarkerBackgroundColor(_ar_want, _ar_marker)

        # Which line carries the current-line marker (-1 = none)?
        _ar_line = _ar_S(_ar_gd.SCI_MARKERNEXT, 0, 1 << _ar_marker)
        if _ar_line is None or _ar_line < 0:
            _ar_start = _ar_end = -1
        else:
            _ar_start = _ar_S(_ar_gd.SCI_POSITIONFROMLINE, _ar_line)
            _ar_end = _ar_S(_ar_gd.SCI_GETLINEENDPOSITION, _ar_line)

        # Is the dark-text indicator already exactly on that line?
        _ar_ok = True
        if _ar_start != _ar_hl['start'] or _ar_end != _ar_hl['end']:
            _ar_ok = False
        elif _ar_start >= 0 and _ar_end > _ar_start:
            if _ar_S(_ar_gd.SCI_INDICATORVALUEAT, _ar_indic, _ar_start) != 1 or \
                    _ar_S(_ar_gd.SCI_INDICATOREND, _ar_indic, _ar_start) < _ar_end:
                _ar_ok = False
        elif _ar_start < 0:
            # No marked line: make sure no dark text is left anywhere.
            if _ar_S(_ar_gd.SCI_INDICATORALLONFOR, 0) & (1 << _ar_indic):
                _ar_ok = False

        if not _ar_ok:
            _ar_S(_ar_gd.SCI_SETINDICATORCURRENT, _ar_indic)
            _ar_S(_ar_gd.SCI_INDICATORCLEARRANGE, 0, _ar_S(_ar_gd.SCI_GETLENGTH))
            if _ar_start >= 0 and _ar_end > _ar_start:
                _ar_S(_ar_gd.SCI_SETINDICATORVALUE, 1)
                _ar_S(_ar_gd.SCI_INDICATORFILLRANGE, _ar_start, _ar_end - _ar_start)
            _ar_hl['line'], _ar_hl['start'], _ar_hl['end'] = _ar_line, _ar_start, _ar_end
except Exception as _ar_hl_err:
    self._arcrunnerGcodeHLOff = True
    try:
        _ar_gd = self.w.gcode_display
        _ar_gd.SendScintilla(_ar_gd.SCI_SETINDICATORCURRENT, 20)
        _ar_gd.SendScintilla(_ar_gd.SCI_INDICATORCLEARRANGE, 0, _ar_gd.SendScintilla(_ar_gd.SCI_GETLENGTH))
    except Exception:
        pass
    try:
        STATUS.emit('update-machine-log', 'G-code line highlight error: {}'.format(_ar_hl_err), 'TIME')
    except Exception:
        pass
# ---- end ArcRunner bright current G-code line ----

# ---- ArcRunner per-axis GO buttons ----
# axis_goto.py (loaded by qtplasmac_custom.py at startup) adds the GO buttons
# and keeps them enabled only while the machine is on, homed and idle.
# A session started before axis_goto.py was installed has no controller, so
# this does nothing until QtPlasmaC is restarted.
try:
    if getattr(self, 'arcrunnerAxisGoto', None) is not None:
        self.arcrunnerAxisGoto.tick()
    if getattr(self, 'arcrunnerCalc', None) is not None:
        self.arcrunnerCalc.tick()
except Exception:
    pass
# ---- end ArcRunner per-axis GO buttons ----

# ---- ArcRunner plasma machine selector ----
# Keeps the PLASMA MACHINE button (SETTINGS -> UTILITIES) enabled only while idle.
try:
    if getattr(self, 'arcrunnerMachineSelector', None) is not None:
        self.arcrunnerMachineSelector.tick()
except Exception:
    pass
# ---- end ArcRunner plasma machine selector ----

# ---- ArcRunner preview overlay ----
# Polls arcrunner_fixtures.gc mtime (~2 s), tracks stock comments, and keeps
# live torch/laser crosshairs repainted during jogs.
try:
    if getattr(self, 'arcrunnerPreviewOverlay', None) is not None:
        self.arcrunnerPreviewOverlay.tick()
except Exception:
    pass
# ---- end ArcRunner preview overlay ----

# ---- ArcRunner preview tap-to-go ----
# Keeps PreviewGotoController built, disarms if machine leaves ready state,
# and restores G91/task mode after a move completes.
try:
    if getattr(self, 'arcrunnerPreviewGoto', None) is not None:
        self.arcrunnerPreviewGoto.tick()
except Exception:
    pass
# ---- end ArcRunner preview tap-to-go ----

# ---- ArcRunner FRAME SPEED ----
# Updates the FRAME SPEED readout when the DRO switches between MM and INCH,
# and keeps the framing feed on the setting.
try:
    if getattr(self, 'arcrunnerFrameSpeed', None) is not None:
        self.arcrunnerFrameSpeed.tick()
except Exception:
    pass
# ---- end ArcRunner FRAME SPEED ----

# ---- ArcRunner colour rule: amber = moves the machine, red = stop (CP-69) ----
# QtPlasmaC puts its own per-button stylesheet on the user buttons, the jog
# buttons and the cut-recovery buttons, and a per-button stylesheet overrides
# qtplasmac_custom.qss. This block runs about every 100 ms and keeps the
# ArcRunner colours on those buttons, re-applying them if QtPlasmaC repaints.
#   amber #FFB000 / black text / #CC8D00 pressed: PROBE TEST, BOX FRAME,
#         BAND FRAME, CHANGE TIP, SAFE PARK, GOTO HOME, cut-recovery moves.
#   red   #FF3B3B: CYCLE STOP and E-STOP (styled in qtplasmac_custom.qss).
# Nothing under /usr/share/qtvcp is modified.
try:
    _AR_AMBER_QSS = (
        'QPushButton { color: #0A0F0D; background-color: #FFB000; border: 1px solid #FFB000; font-weight: 700; } '
        'QPushButton:hover { color: #0A0F0D; background-color: #FFC233; border: 1px solid #FFC233; } '
        'QPushButton:pressed { color: #0A0F0D; background-color: #CC8D00; border: 1px solid #CC8D00; } '
        'QPushButton:disabled { color: #6b5426; background-color: #3a2c0c; border: 1px solid #4a3815; }'
    )
    try:
        _ar_codes = self.iniButtonCodes
    except Exception:
        _ar_codes = []
    for _n in range(1, len(_ar_codes)):
        _c = (_ar_codes[_n] or '').strip().lower()
        _moves = (_c.startswith('probe-test') or _c.startswith('framing')
                  or 'band_frame.py' in _c or _c.startswith('change-consumables')
                  or ('g53' in _c and ('g0' in _c or 'g00' in _c)))
        if not _moves:
            continue
        try:
            _mb = self.w['button_{}'.format(_n)]
        except Exception:
            continue
        # CHANGE TIP: tip_change.py gives it its own amber stylesheet (same
        # colours, slightly different disabled shade). Leave that one alone so
        # the two do not overwrite each other; otherwise apply the amber here.
        if _c.startswith('change-consumables') and '#FFB000' in _mb.styleSheet():
            continue
        if _mb.styleSheet() != _AR_AMBER_QSS:
            _mb.setStyleSheet(_AR_AMBER_QSS)
    # Cut-recovery direction arrows: stock per-button stylesheet locks the background.
    for _rn in ('cut_rec_n', 'cut_rec_ne', 'cut_rec_e', 'cut_rec_se',
                'cut_rec_s', 'cut_rec_sw', 'cut_rec_w', 'cut_rec_nw'):
        try:
            _rb = self.w[_rn]
        except Exception:
            continue
        if _rb.styleSheet() != '':
            _rb.setStyleSheet('')
except Exception:
    pass
# ---- end ArcRunner colour rule ----

# ---- ArcRunner anti-dive on at startup, and MESH MODE reminders (CP-70) ----
# QtPlasmaC 2.9.10 restores the VELOCITY ANTI DIVE (cornerlock_enable) and
# VOID ANTI DIVE (voidlock_enable) ENABLE boxes from the .prefs file at startup
# (prefs keys 'Corner lock enable' and 'Void lock enable', section
# ENABLE_OPTIONS), and saves them again on exit. ArcRunner turns both boxes on
# once, on the first periodic run after startup, whatever was saved last time.
# After that the operator can switch either one off by hand for this session;
# the next start turns them back on. The boxes drive the HAL pins
# qtplasmac.cornerlock_enable -> plasmac.cornerlock-enable and
# qtplasmac.voidlock_enable -> plasmac.voidlock-enable.
try:
    if not getattr(self, '_arcrunner_antidive_done', False):
        _ad_c = self.w['cornerlock_enable']
        _ad_v = self.w['voidlock_enable']
        if not _ad_c.isChecked():
            _ad_c.setChecked(True)
        if not _ad_v.isChecked():
            _ad_v.setChecked(True)
        self._arcrunner_antidive_done = True
except Exception:
    pass

# MESH MODE (mesh_enable) reminder. When the operator turns MESH MODE on, a
# reminder in the ArcRunner style says to set the plasma cutter to its
# continuous pilot arc (expanded metal) mode; when it is turned off, a matching
# reminder says to set the cutter back to its normal mode. The dialog is not
# modal, so it never stops the checkbox from changing. The signal is connected
# on the first periodic run, after startup, so the state at startup never pops
# up a reminder. The cutter name and mode wording come from the optional
# "mesh_reminder" block of the active plasma machine profile; without it the
# generic "plasma cutter" wording is used.
try:
    if not getattr(self, '_arcrunner_mesh_hook_done', False):
        self._arcrunner_mesh_hook_done = True
        self._arcrunner_mesh_dialogs = []

        def _ar_mesh_profile():
            import os as _os, sys as _sys, json as _json
            try:
                _dir = getattr(self.PATHS, 'CONFIGPATH', '') or _os.getcwd()
            except Exception:
                _dir = _os.getcwd()
            _prof = None
            try:
                _ms = getattr(self, 'arcrunnerMachineSelector', None)
                if _ms is not None:
                    _prof = _ms.active_profile
            except Exception:
                _prof = None
            if not isinstance(_prof, dict):
                try:
                    if _dir not in _sys.path:
                        _sys.path.insert(0, _dir)
                    import plasma_machine as _pm
                    _prof = _pm.load_machine_profile(config_dir=_dir)
                except Exception:
                    _prof = None
            if not isinstance(_prof, dict):
                try:
                    _prof = _json.load(open(_os.path.join(_dir, 'plasma_machines', 'powermax45xp.json')))
                except Exception:
                    _prof = None
            return _prof if isinstance(_prof, dict) else {}

        def _ar_mesh_text(on):
            _p = _ar_mesh_profile()
            _mr = _p.get('mesh_reminder') if isinstance(_p.get('mesh_reminder'), dict) else {}
            _name = str(_p.get('name') or '').strip()
            if on:
                _t = str(_mr.get('on') or '').strip()
                if not _t:
                    _t = ('Set the %s to its continuous pilot arc (expanded metal) mode, then press OK.'
                          % (_name or 'plasma cutter'))
                return 'MESH MODE ON', 'MESH MODE ON. ' + _t
            _t = str(_mr.get('off') or '').strip()
            if not _t:
                _t = ('Set the %s back to its normal (non-continuous) mode, then press OK.'
                      % (_name or 'plasma cutter'))
            return 'MESH MODE OFF', 'MESH MODE OFF. ' + _t

        def _ar_mesh_show(on):
            from PyQt5.QtCore import Qt
            from PyQt5.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout, QHBoxLayout
            _title, _msg = _ar_mesh_text(bool(on))
            for _old in list(self._arcrunner_mesh_dialogs):
                try:
                    _old.close()
                except Exception:
                    pass
            self._arcrunner_mesh_dialogs = []
            try:
                _parent = self.w['mesh_enable'].window()
            except Exception:
                _parent = None
            _dlg = QDialog(_parent)
            _dlg.setObjectName('arcrunner_tip_dialog')
            _dlg.setWindowTitle(_title)
            _dlg.setModal(False)
            _dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            try:
                import tip_change as _tc
                _dlg.setStyleSheet(_tc.DIALOG_QSS)
            except Exception:
                _dlg.setStyleSheet(
                    'QDialog { background-color: #0A0F0D; border: 2px solid #00FF66; }'
                    'QLabel { color: #d8ffe4; font-family: "IBM Plex Sans"; font-size: 14pt; }'
                    'QPushButton { color: #5cff8d; background-color: #0b140d; border: 2px solid #5cff8d;'
                    ' border-radius: 6px; font-size: 13pt; min-width: 140px; min-height: 54px; }')
            _lay = QVBoxLayout(_dlg)
            _lay.setContentsMargins(24, 18, 24, 18)
            _lay.setSpacing(10)
            _t = QLabel(_title, _dlg)
            _t.setObjectName('arcrunner_tip_title')
            _t.setAlignment(Qt.AlignCenter)
            _lay.addWidget(_t)
            _m = QLabel(_msg, _dlg)
            _m.setObjectName('arcrunner_mesh_message')
            _m.setWordWrap(True)
            _m.setAlignment(Qt.AlignCenter)
            _m.setMinimumWidth(520)
            _lay.addWidget(_m)
            _row = QHBoxLayout()
            _row.addStretch(1)
            _ok = QPushButton('OK', _dlg)
            _ok.setObjectName('arcrunner_mesh_ok')
            _ok.setAutoDefault(False)
            _ok.clicked.connect(_dlg.close)
            _row.addWidget(_ok)
            _lay.addLayout(_row)
            _dlg.setAttribute(Qt.WA_DeleteOnClose, True)
            self._arcrunner_mesh_dialogs.append(_dlg)
            self._arcrunner_mesh_last_dialog = _dlg
            _dlg.show()
            _dlg.raise_()
            return _dlg

        def _ar_mesh_changed(state):
            try:
                _ar_mesh_show(bool(state))
            except Exception:
                pass

        self._arcrunner_mesh_show = _ar_mesh_show
        self._arcrunner_mesh_text = _ar_mesh_text
        self.w['mesh_enable'].toggled.connect(_ar_mesh_changed)
except Exception:
    pass
# ---- end ArcRunner anti-dive on at startup, and MESH MODE reminders ----

# ---- ArcRunner default material per plasma machine (CP-71) ----
# QtPlasmaC 2.9.10 has a built-in default material: the SETTINGS tab
# 'Default material' drop-down, saved as 'Default material' in [GUI_OPTIONS]
# of the .prefs file. It is selected at startup, after CLEAR, and by
# M190 P-1. ArcRunner makes that default come from the active plasma machine
# profile's "default_material" (8 for the Powermax 45XP) instead of the saved
# prefs value. self.defaultMaterial is set in memory only; the prefs file is
# not written. If the profile has no default_material, or that number is not
# in the material table, QtPlasmaC's own default is kept (stock behaviour).
# The selected material is changed only when it is still QtPlasmaC's own
# default at startup or right after a plasma machine switch, and only while
# idle, so a material picked in the MATERIAL drop-down or CUT SETUP is kept.
try:
    def _ar_dm_profile():
        import os as _os, sys as _sys
        _ms = getattr(self, 'arcrunnerMachineSelector', None)
        try:
            if _ms is not None and isinstance(_ms.active_profile, dict):
                return _ms.active_profile
        except Exception:
            pass
        try:
            _dir = getattr(self.PATHS, 'CONFIGPATH', '') or _os.getcwd()
            if _dir not in _sys.path:
                _sys.path.insert(0, _dir)
            import plasma_machine as _pm
            return _pm.load_machine_profile(config_dir=_dir)
        except Exception:
            return None

    def _ar_dm_current():
        return int(self.w['materials_box'].currentText().split(': ', 1)[0])

    def _ar_dm_stock():
        try:
            _v = int(self.PREFS.getpref('Default material', self.materialList[0], int, 'GUI_OPTIONS'))
        except Exception:
            _v = int(self.materialList[0])
        if _v not in self.materialList:
            _v = int(self.materialList[0])
        return _v

    def _ar_dm_idle():
        try:
            _st = STATUS.stat
            _st.poll()
            return _st.interp_state == linuxcnc.INTERP_IDLE and not getattr(_st, 'paused', False)
        except Exception:
            return False

    def _ar_dm_select(num):
        _idx = self.materialList.index(num)
        if self.w['materials_box'].currentIndex() != _idx:
            self.w['materials_box'].setCurrentIndex(_idx)
        for _n in ('material_selector', 'conv_material'):
            try:
                if self.w[_n].currentIndex() != _idx:
                    self.w[_n].setCurrentIndex(_idx)
            except Exception:
                pass

    if getattr(self, 'materialList', None):
        _dm_prof = _ar_dm_profile()
        _dm_id = str((_dm_prof or {}).get('id') or '')
        _dm_want = None
        try:
            _dm_cfg = (_dm_prof or {}).get('default_material', None)
            if _dm_cfg is not None and int(_dm_cfg) in self.materialList:
                _dm_want = int(_dm_cfg)
        except Exception:
            _dm_want = None
        _dm_stock = _ar_dm_stock()
        _dm_target = _dm_want if _dm_want is not None else _dm_stock
        _dm_prev_id = getattr(self, '_arcrunner_dm_machine', None)
        if _dm_prev_id is None or _dm_prev_id != _dm_id:
            # Startup, or the plasma machine was switched (which reloads the
            # material table and resets QtPlasmaC's default from prefs).
            if _ar_dm_idle():
                _dm_before = _ar_dm_current()
                if self.defaultMaterial != _dm_target:
                    self.defaultMaterial = _dm_target
                try:
                    _dm_cb = self.w['default_material']
                    _dm_ci = self.materialList.index(_dm_target)
                    if _dm_cb.currentIndex() != _dm_ci:
                        _gb = self.getMaterialBusy
                        self.getMaterialBusy = True
                        _dm_cb.setCurrentIndex(_dm_ci)
                        self.getMaterialBusy = _gb
                except Exception:
                    pass
                if _dm_before == _dm_stock and _dm_before != _dm_target:
                    _ar_dm_select(_dm_target)
                self._arcrunner_dm_machine = _dm_id
        elif self.defaultMaterial != _dm_target:
            # Keep QtPlasmaC's default (used by CLEAR and M190 P-1) on the
            # profile value if something reset it. Does not change the selection.
            self.defaultMaterial = _dm_target
except Exception:
    pass
# ---- end ArcRunner default material per plasma machine ----
