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
# Apply is hidden because there is nothing to apply the result to; CANCEL stays
# and closes the calculator. It is shown non-blocking (show, not exec_), so the
# screen keeps updating while it is open.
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
QDialog#arcrunner_calc QPushButton#arcrunner_calc_cancel {{
    color: {estop};
    border-color: {estop};
    font-family: "IBM Plex Sans", sans-serif;
    font-size: 18pt;
    width: 150px;
    min-width: 150px;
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
'''.format(fg=FG, hl=HL, bg=BG, bgalt=BG_ALT, frame=FRAME, estop=ESTOP,
           kw=KEY_W, kh=KEY_H)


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
            # CANCEL stays and closes the calculator.
            for b in self.bBox.buttons():
                if self.bBox.buttonRole(b) == QDialogButtonBox.RejectRole:
                    b.setText('CANCEL')
                    b.setObjectName('arcrunner_calc_cancel')
            self.bBox.setLayoutDirection(Qt.LeftToRight)
            self.axisButton.setText(self.axisButton.text().upper())
            for b in self.findChildren(QPushButton) + self.findChildren(QToolButton):
                b.setFocusPolicy(Qt.NoFocus)
            self.setStyleSheet(CALC_QSS)
            # Apply has nothing to apply to in a standalone calculator: hide it.
            # (Done after setStyleSheet, which shows the button box buttons again.)
            self.hide_apply()
            self._size_filter = _SizeKeeper(self)
            for b in self.findChildren(QPushButton) + self.findChildren(QToolButton):
                b.installEventFilter(self._size_filter)

        def hide_apply(self):
            for b in self.bBox.buttons():
                if self.bBox.buttonRole(b) == QDialogButtonBox.AcceptRole and not b.isHidden():
                    b.hide()

        def keyPressEvent(self, event):
            # Escape closes the calculator like CANCEL.
            super().keyPressEvent(event)

        def showEvent(self, event):
            super().showEvent(event)
            self.adjustSize()
            centre_on_screen(self)


    return ShopCalculator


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
        if self.dialog is not None:
            try:
                if self.dialog.isVisible():
                    self.dialog.raise_()
                    self.dialog.activateWindow()
                    return self.dialog
            except RuntimeError:
                self.dialog = None
        if self._cls is None:
            self._cls = _make_calc_class()
        parent = None
        try:
            if isinstance(self.h.w, QWidget):
                parent = self.h.w
        except Exception:
            parent = None
        d = self._cls(parent)
        d.setAttribute(Qt.WA_DeleteOnClose, True)
        self.dialog = d
        d.show()
        d.raise_()
        d.activateWindow()
        return d
