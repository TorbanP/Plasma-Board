# shop_calc.py - ArcRunner CALC button (user button slot 20) for QtPlasmaC 2.9.10
#
# Slot 20 of the BUTTONS panel used to be the disabled SPARE placeholder.
# It is now CALC: pressing it opens LinuxCNC's built-in qtvcp calculator
# (qtvcp.widgets.calculator.Calculator) as a general shop calculator.
#
# The slot keeps an external no-op code (%/bin/true) so QtPlasmaC treats the
# button as an "always on" external-command button: it stays enabled while a
# job runs and while the machine is off, and pressing it never moves the
# machine. The press itself is handled inside the screen: CalcController
# replaces the handler's user_button_down for slot 20, so the no-op command is
# not run and the calculator opens instead.
#
# The calculator is modal, stays on top and is centred on the 1920x1080 screen.
# Apply is hidden because there is nothing to apply the result to; EXIT, directly
# below the = key, closes the calculator. It is shown non-blocking (show, not exec_), so the
# screen keeps updating while it is open.
#
# Axis positions: LinuxCNC's calculator has one "AXIS X" tool button whose
# axis is picked from a press-and-hold drop-down menu. That menu is hard to
# open on a touchscreen, and because the menu has no parent widget it does not
# get this dialog's stylesheet (it shows up tiny). The button is hidden and
# replaced, in the same row, by one plain button per axis, "X POS", "Y POS"
# and "Z POS" (only axes listed in INFO.AVAILABLE_AXES). Each one pastes that
# axis's current work-coordinate position, the same way the original button
# did. They only read the position and never move the machine.
# The display's right-click / long-press edit menu (Undo, Copy, Paste...) is
# rebuilt with touch-sized entries in the same theme.
#
# Loaded from qtplasmac_custom.py at startup; user_periodic.py calls
# self.arcrunnerCalc.tick() about every 100 ms.

from PyQt5.QtCore import Qt, QObject, QEvent, QTimer
from PyQt5.QtWidgets import (QApplication, QDialogButtonBox, QPushButton, QWidget,
                              QToolButton, QSizePolicy)

SLOT = 20
FG = '#5cff8d'
HL = '#00FF66'
BG = '#0A0F0D'
BG_ALT = '#0b140d'
FRAME = '#2ee06b'
ESTOP = '#ff4d4d'

# Touch-size keys. The app stylesheet's "QDialog QPushButton { width: 80px;
# height: 30px; margin: 4 }" sets a fixed content size, so the override has to
# set width/height too (min-width alone would not beat a fixed width).
KEY_W = 124
KEY_H = 60

CALC_QSS = '''
QDialog#arcrunner_calc {{
    background-color: {bg};
    border: 2px solid {hl};
    border-radius: 6px;
    margin: 0px;
}}
QDialog#arcrunner_calc QLineEdit {{
    color: {hl};
    background-color: {bgalt};
    border: 2px solid {frame};
    border-radius: 4px;
    font-family: "IBM Plex Mono", monospace;
    font-size: 30pt;
    font-weight: 600;
    min-height: 64px;
    height: 64px;
    padding: 2px 12px;
    margin: 0px;
    selection-color: {bg};
    selection-background-color: {hl};
}}
QDialog#arcrunner_calc QPushButton, QDialog#arcrunner_calc QToolButton {{
    color: {fg};
    background-color: {bgalt};
    border: 2px solid {frame};
    border-radius: 6px;
    font-family: "IBM Plex Mono", monospace;
    font-size: 20pt;
    font-weight: 600;
    width: {kw}px;
    height: {kh}px;
    min-width: {kw}px;
    min-height: {kh}px;
    margin: 3px;
    padding: 0px;
}}
QDialog#arcrunner_calc QToolTip {{
    color: {fg};
    background-color: {bg};
    border: 1px solid {frame};
    font-family: "IBM Plex Sans", sans-serif;
    font-size: 13pt;
    padding: 4px 8px;
}}
QDialog#arcrunner_calc QPushButton:pressed, QDialog#arcrunner_calc QToolButton:pressed {{
    background-color: {hl};
    color: {bg};
}}
QDialog#arcrunner_calc QPushButton:disabled, QDialog#arcrunner_calc QToolButton:disabled {{
    color: #2a6b40;
    border-color: #1d4a2c;
}}
QDialog#arcrunner_calc QToolButton::menu-indicator {{
    subcontrol-position: right center;
    subcontrol-origin: padding;
    right: 6px;
}}
QDialog#arcrunner_calc QMenu {{
    color: {fg};
    background-color: {bg};
    border: 2px solid {frame};
    font-family: "IBM Plex Sans", sans-serif;
    font-size: 18pt;
}}
QDialog#arcrunner_calc QMenu::item {{ padding: 10px 30px; }}
QDialog#arcrunner_calc QMenu::item:selected {{ color: {bg}; background-color: {hl}; }}
'''.format(fg=FG, hl=HL, bg=BG, bgalt=BG_ALT, frame=FRAME,
           kw=KEY_W, kh=KEY_H)

# The display's edit menu is a popup. Its own stylesheet is set on it so the
# entries are touch sized whatever the app stylesheet says (the app stylesheet
# gives menu entries a fixed width of 68 px, which makes "Select All" run into
# its shortcut text).
MENU_QSS = '''
QMenu {{
    background-color: {bg};
    border: 2px solid {frame};
}}
QMenu::item {{
    color: {fg};
    background-color: {bgalt};
    border: 2px solid {frame};
    border-radius: 6px;
    font-family: "IBM Plex Sans", sans-serif;
    font-size: 18pt;
    width: 260px;
    padding: 12px 24px;
    margin: 4px;
}}
QMenu::item:selected {{ color: {bg}; background-color: {hl}; }}
QMenu::item:disabled {{ color: #2a6b40; border-color: #1d4a2c; }}
QMenu::separator {{ height: 2px; background: #1d4a2c; margin: 4px 8px; }}
'''.format(fg=FG, hl=HL, bg=BG, bgalt=BG_ALT, frame=FRAME)

# Axis index in STATUS.get_position(), as in the stock calculator.
AXIS_INDEX = {'X': 0, 'Y': 1, 'Z': 2, 'A': 3, 'B': 4, 'C': 5, 'U': 6, 'V': 7, 'W': 8}
POS_AXES = ('X', 'Y', 'Z')


def _make_calc_class():
    from qtvcp.widgets.calculator import Calculator

    class ShopCalculator(Calculator):
        """LinuxCNC's built-in calculator, set up as a standalone shop calculator."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName('arcrunner_calc')
            self.setWindowTitle('CALC')
            self.setModal(True)
            self.setWindowModality(Qt.ApplicationModal)
            self.setWindowFlags((self.windowFlags() | Qt.Dialog
                                 | Qt.WindowStaysOnTopHint)
                                & ~Qt.WindowContextHelpButtonHint)
            # Remove the stock bottom button box. EXIT sits directly below "=",
            # which is the unused right-hand cell of the conversion row.
            self.layout().removeWidget(self.bBox)
            for b in self.bBox.buttons():
                b.hide()
            self.bBox.hide()
            grid = self._grid()
            row, col, rowspan, colspan = grid.getItemPosition(grid.indexOf(self.equalButton))
            assert grid.itemAtPosition(row + rowspan, col) is None
            self.exitButton = QPushButton('EXIT', self)
            self.exitButton.setObjectName('arcrunner_calc_exit')
            self.exitButton.setSizePolicy(self.equalButton.sizePolicy())
            # Enter/Return must keep calculating, not close the calculator.
            self.exitButton.setAutoDefault(False)
            self.exitButton.clicked.connect(self.reject)
            grid.addWidget(self.exitButton, row + rowspan, col, 1, colspan)
            self._replace_axis_button()
            for b in self.findChildren(QPushButton) + self.findChildren(QToolButton):
                b.setFocusPolicy(Qt.NoFocus)
            self.layout().invalidate()
            self.setStyleSheet(CALC_QSS)
            # Apply has nothing to apply to in a standalone calculator: hide it.
            # (Done after setStyleSheet, which shows the button box buttons again.)
            self.hide_apply()
            self._size_filter = _SizeKeeper(self)
            for b in self.findChildren(QPushButton) + self.findChildren(QToolButton):
                b.installEventFilter(self._size_filter)

        def _grid(self):
            # The calculator's key grid is the first item of the dialog layout.
            return self.layout().itemAt(0).layout()

        def _replace_axis_button(self):
            """Hide the stock AXIS X tool button (and its press-and-hold menu)
            and put one plain button per axis, "X POS" / "Y POS" / "Z POS", in
            the same row."""
            grid = self._grid()
            self.axisButton.hide()
            self.axisButton.setMenu(None)
            grid.removeWidget(self.axisButton)
            # Row 1 was: BKSP | AXIS X (2 columns) | CLR | CLR ALL (2 columns).
            # CLR ALL fits in one column, so the row becomes:
            # BKSP | X POS | Y POS | Z POS | CLR | CLR ALL
            grid.removeWidget(self.clearButton)
            grid.removeWidget(self.clearAllButton)
            grid.addWidget(self.clearButton, 1, 4, 1, 1)
            grid.addWidget(self.clearAllButton, 1, 5, 1, 1)
            try:
                from qtvcp.widgets import calculator as _calc
                available = [str(a).upper() for a in _calc.INFO.AVAILABLE_AXES]
            except Exception:
                available = list(POS_AXES)
            self.axisPosButtons = {}
            col = 1
            for axis in POS_AXES:
                if axis not in available:
                    continue
                b = QPushButton('%s POS' % axis, self)
                b.setObjectName('arcrunner_calc_pos_%s' % axis.lower())
                b.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
                b.setToolTip('Paste the current %s position (work coordinates)' % axis)
                b.clicked.connect(lambda checked=False, a=axis: self.paste_axis_position(a))
                grid.addWidget(b, 1, col, 1, 1)
                self.axisPosButtons[axis] = b
                col += 1
            # Same rule as the stock axis button: usable only once homed.
            self._sync_axis_enabled()
            try:
                from qtvcp.widgets import calculator as _calc
                _calc.STATUS.connect('all-homed', lambda w: self._sync_axis_enabled())
                _calc.STATUS.connect('not-all-homed', lambda w, data: self._sync_axis_enabled())
            except Exception:
                pass
            # Touch-sized edit menu for the display.
            self._menu_filter = _DisplayMenuFilter(self)
            self.display.installEventFilter(self._menu_filter)

        def _sync_axis_enabled(self):
            try:
                en = self.axisButton.isEnabled()
                for b in self.axisPosButtons.values():
                    b.setEnabled(en)
            except (RuntimeError, AttributeError):
                pass

        def paste_axis_position(self, axis):
            """Paste the current work-coordinate position of one axis, using the
            same logic as the stock calculator's axisClicked."""
            from qtvcp.widgets import calculator as _calc
            digitValue = 0.0
            try:
                p, relp, dtg = _calc.STATUS.get_position()
                digitValue = round(relp[AXIS_INDEX[axis]], 5)
            except Exception as e:
                print(e)
                return
            if self.display.text() == '0' and digitValue == 0.0:
                return
            if self.waitingForOperand:
                self.display.clear()
                self.waitingForOperand = False
            self.display.setText(str(digitValue))

        def hide_apply(self):
            self.bBox.hide()
            for b in self.bBox.buttons():
                if not b.isHidden():
                    b.hide()

        def keyPressEvent(self, event):
            # Escape closes the calculator like EXIT.
            super().keyPressEvent(event)

        def showEvent(self, event):
            super().showEvent(event)
            self.axisButton.hide()
            self.hide_apply()
            self._sync_axis_enabled()
            self.adjustSize()
            centre_on_screen(self)


    return ShopCalculator


class _DisplayMenuFilter(QObject):
    """Shows the display's edit menu (right-click or touch long-press) with
    touch-sized entries in the calculator theme."""

    def __init__(self, dlg):
        super().__init__(dlg)
        self._dlg = dlg

    def eventFilter(self, obj, event):
        if event.type() == QEvent.ContextMenu:
            try:
                menu = obj.createStandardContextMenu()
                menu.setStyleSheet(MENU_QSS)
                menu.exec_(event.globalPos())
                menu.deleteLater()
                return True
            except Exception:
                return False
        return False


class _SizeKeeper(QObject):
    """Re-applies the calculator stylesheet if a press makes Qt restyle one button."""
    _WATCH = frozenset((QEvent.StyleChange, QEvent.Polish, QEvent.PolishRequest))

    def __init__(self, dlg):
        super().__init__(dlg)
        self._dlg = dlg
        self._pending = False

    def eventFilter(self, obj, event):
        if event.type() in self._WATCH and not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._restore)
        return False

    def _restore(self):
        self._pending = False
        try:
            d = self._dlg
            if d.styleSheet() != CALC_QSS:
                d.setStyleSheet(CALC_QSS)
            d.axisButton.hide()
            d.hide_apply()
        except RuntimeError:
            pass


def centre_on_screen(dlg):
    """Centre the dialog on the 1920x1080 screen (primary screen geometry)."""
    scr = QApplication.primaryScreen()
    geo = scr.geometry() if scr is not None else None
    if geo is None:
        return
    fg = dlg.frameGeometry()
    fg.moveCenter(geo.center())
    dlg.move(fg.topLeft())


class CalcController:
    """Turns BUTTONS slot 20 into CALC and opens the calculator on press."""

    def __init__(self, handler):
        self.h = handler
        self.dialog = None
        self._cls = None
        self._hooked = False
        self.hook()

    def _button(self):
        name = 'button_{}'.format(SLOT)
        try:
            return self.h.w[name]
        except Exception:
            pass
        try:
            return getattr(self.h.w, name)
        except Exception:
            return None

    def hook(self):
        if self._hooked:
            return
        h = self.h
        orig = getattr(h, 'user_button_down', None)
        if orig is None:
            return
        ctl = self

        def user_button_down(bNum, _orig=orig, _ctl=ctl):
            if bNum == SLOT and _ctl.is_calc_slot():
                _ctl.open_calc()
                return
            return _orig(bNum)

        h.user_button_down = user_button_down
        self._hooked = True

    def is_calc_slot(self):
        b = self._button()
        if b is None:
            return False
        return b.text().replace('\n', ' ').strip().upper() in ('CALC', 'SPARE', '')

    def tick(self):
        self.hook()
        b = self._button()
        if b is None:
            return
        if b.text().strip() == 'SPARE':
            b.setText('CALC')
        if self.is_calc_slot():
            if not b.isEnabled():
                b.setEnabled(True)

    def open_calc(self):
        # One calculator is created and reused for the whole session. It is
        # hidden on EXIT, never deleted: the stock Calculator connects STATUS
        # 'all-homed' / 'not-all-homed' to lambdas that touch its own buttons,
        # and those connections cannot be removed, so deleting the dialog made
        # the next homing raise "wrapped C/C++ object ... has been deleted".
        d = self.dialog
        if d is not None:
            try:
                d.isVisible()
            except RuntimeError:
                d = self.dialog = None
        if d is None:
            if self._cls is None:
                self._cls = _make_calc_class()
            parent = None
            try:
                if isinstance(self.h.w, QWidget):
                    parent = self.h.w
            except Exception:
                parent = None
            d = self._cls(parent)
            d.setAttribute(Qt.WA_DeleteOnClose, False)
            self.dialog = d
        d.show()
        d.raise_()
        d.activateWindow()
        return d
