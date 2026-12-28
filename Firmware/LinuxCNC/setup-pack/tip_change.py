# tip_change.py - ArcRunner tip-change consumable-life reset prompts (QtPlasmaC 2.9.10)
#
# Two prompts that offer to reset the consumable-life STATISTICS totals:
#
#   1. After CHANGE TIP (button 9, change-consumables). CHANGE TIP only works
#      while paused. When the torch has come back from the tip-change position
#      (CHANGE TIP pressed again, CYCLE RESUME, or CYCLE STOP) the prompt asks
#      whether to reset the consumable life. If CYCLE RESUME was used, the
#      program is paused again while the torch is still travelling back, so the
#      torch cannot fire until the operator answers; after the answer the
#      program is resumed again.
#
#   2. At job start (CYCLE START button, keyboard Ctrl+R, external HAL
#      qtplasmac.ext_run / qtplasmac.ext_run_pause). Asks whether the tip was
#      changed. YES resets and starts, NO keeps the totals and starts, CANCEL
#      does not start. NO has the default focus. Skipped on dry runs (TORCH ON
#      ENABLE off) and on run-from-line. Never shown on CYCLE RESUME.
#
# Reset touches only Pierce count, Torch on time, Cut time and Cut length.
#
# Consumable wear warning (warning only, never blocks or pauses a job):
# based on the same consumable totals (Torch on time = arc-on time, plus an
# optional pierce-count limit). When usage is at or over a limit, the CYCLE
# START and after-CHANGE TIP prompts add a warning line with usage / limit, a
# compact "TIP used/limit" readout next to the duty-cycle readout in the bottom
# status bar turns amber, and the machine log gets one line when it trips.
# Resetting the consumable totals clears the warning.
# Paused time, Probe time, Program run time and Rapid time are left alone.
#
# Mid-job the plasmac.* statistics pins still hold the whole current job, and
# statistics_save() adds them to the saved totals when the job ends. So a
# mid-job reset records the pin values at that moment as a baseline, and the
# baseline is subtracted when the totals are saved or shown. Only usage after
# the reset is counted. The baseline is kept in the prefs file
# ([ARCRUNNER_TIP] section) so it also survives a GUI restart.
#
# Loaded by qtplasmac_custom.py; user_periodic.py calls tick() about every 100 ms.
# No system .ui or handler file is modified.

import os

PREFS_SECTION = 'ARCRUNNER_TIP'

# ============================================================================
# CONSUMABLE WEAR LIMITS - edit here, or override in the [ARCRUNNER_TIP] prefs
# ============================================================================
# Hypertherm Powermax 45XP manual: mechanized consumables last about 3 to 5
# hours of actual arc-on time. Torch on time is the arc-on measure; the default
# is the low end, 3 hours. 0 disables the torch-time limit.
WEAR_TORCH_HOURS = 3.0
# Optional pierce-count limit. 0 = disabled (Hypertherm gives no pierce number).
WEAR_PIERCE_LIMIT = 0

# Prefs keys in [ARCRUNNER_TIP] (optional; add them only to override the values
# above. Close QtPlasmaC before editing the prefs file):
#   Wear limit torch hours = 3.0
#   Wear limit pierce count = 0
PREF_WEAR_TORCH_HOURS = 'Wear limit torch hours'
PREF_WEAR_PIERCE_LIMIT = 'Wear limit pierce count'

# key -> (prefs name, HAL pin, statsSaved key, kind)
CONSUMABLE_STATS = (
    ('pierce', 'Pierce count', 'plasmac.pierce-count', 'pierce', 'int'),
    ('torch', 'Torch on time', 'plasmac.torch-time', 'torch', 'time'),
    ('cut', 'Cut time', 'plasmac.cut-time', 'cut', 'time'),
    ('length', 'Cut length', 'plasmac.cut-length', 'length', 'length'),
)

DIALOG_QSS = '''
QDialog#arcrunner_tip_dialog {
    background-color: #050906;
    border: 2px solid #5cff8d;
}
QDialog#arcrunner_tip_dialog QLabel {
    color: #5cff8d;
    background: transparent;
    font-family: "IBM Plex Sans";
    font-size: 13pt;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_title {
    color: #00ff66;
    font-family: "Oxanium";
    font-size: 17pt;
    font-weight: 600;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_stats {
    color: #5cff8d;
    background-color: #0b140d;
    border: 1px solid #2ee06b;
    border-radius: 4px;
    font-family: "IBM Plex Mono";
    font-size: 13pt;
    padding: 8px 14px;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_wear {
    color: #ffb020;
    background-color: #1a1206;
    border: 2px solid #ffb020;
    border-radius: 4px;
    font-family: "IBM Plex Mono";
    font-size: 13pt;
    font-weight: 600;
    padding: 8px 14px;
}
QDialog#arcrunner_tip_dialog QPushButton {
    color: #5cff8d;
    background-color: #0b140d;
    border: 2px solid #5cff8d;
    border-radius: 6px;
    font-family: "IBM Plex Sans";
    font-size: 13pt;
    font-weight: 600;
    min-width: 190px;
    min-height: 52px;
    padding: 4px 14px;
    margin: 4px;
}
QDialog#arcrunner_tip_dialog QPushButton:hover {
    color: #66ffa6;
    border: 2px solid #66ffa6;
    background-color: #0f2a1a;
}
QDialog#arcrunner_tip_dialog QPushButton:focus {
    color: #050906;
    background-color: #5cff8d;
    border: 2px solid #b9ffd6;
}
QDialog#arcrunner_tip_dialog QPushButton:pressed {
    color: #050906;
    background-color: #00ff66;
    border: 2px solid #b9ffd6;
}
'''


def _hms(seconds):
    try:
        seconds = max(0.0, float(seconds))
    except Exception:
        seconds = 0.0
    s = int(round(seconds))
    return '{}:{:02d}:{:02d}'.format(s // 3600, (s % 3600) // 60, s % 60)


def _hm(seconds):
    """Seconds as H:MM, rounded down so the readout never shows the limit early."""
    try:
        seconds = max(0.0, float(seconds))
    except Exception:
        seconds = 0.0
    m = int(seconds // 60)
    return '{}:{:02d}'.format(m // 60, m % 60)


class TipChangeController:
    def __init__(self, handler, hal_mod, status_obj, linuxcnc_mod, action_obj):
        self.h = handler
        self.hal = hal_mod
        self.status = status_obj
        self.linuxcnc = linuxcnc_mod
        self.action = action_obj

        self._hooks_done = False
        self._orig_run = None
        self._orig_save = None

        # CHANGE TIP tracking
        self._cc_active = False
        self._cc_prompt_pending = False
        self._resume_held = False
        self._dialog_open = False
        self._resume_filter = None

        self._baseline = self._load_baseline()

        # Consumable wear warning state
        self._wear_tripped = False
        self._wear_ui_ready = False
        self._wear_label = None
        self._wear_last_text = None
        self._wear_last_mode = None

    # ------------------------------------------------------------------ utils
    def _log(self, msg):
        try:
            self.status.emit('update-machine-log', msg, 'TIME')
        except Exception:
            pass

    def _pin(self, name, default=0):
        try:
            return self.hal.get_value(name)
        except Exception:
            return default

    def _prefs(self):
        return self.h.PREFS

    def _job_active(self):
        """True while a program is loaded and running or paused (pins hold this job)."""
        try:
            st = self.status.stat
            st.poll()
            return st.interp_state != self.linuxcnc.INTERP_IDLE
        except Exception:
            return False

    def _paused(self):
        try:
            return bool(self.status.is_interp_paused())
        except Exception:
            return False

    def _idle(self):
        try:
            return bool(self.status.is_interp_idle())
        except Exception:
            return True

    # --------------------------------------------------------------- baseline
    def _load_baseline(self):
        base = {}
        try:
            p = self._prefs()
            if int(p.getpref('Baseline active', 0, int, PREFS_SECTION)):
                for key, name, pin, sk, kind in CONSUMABLE_STATS:
                    base[key] = float(p.getpref('Baseline ' + name, 0.0, float, PREFS_SECTION))
        except Exception:
            base = {}
        return base

    def _store_baseline(self):
        try:
            p = self._prefs()
            p.putpref('Baseline active', 1 if self._baseline else 0, int, PREFS_SECTION)
            for key, name, pin, sk, kind in CONSUMABLE_STATS:
                p.putpref('Baseline ' + name, '{:.3f}'.format(self._baseline.get(key, 0.0)), float, PREFS_SECTION)
        except Exception:
            pass

    def _job_part(self, key, pin):
        """Current job usage of one statistic since the last mid-job reset."""
        live = float(self._pin(pin, 0) or 0)
        base = float(self._baseline.get(key, 0.0)) if self._baseline else 0.0
        if not self._baseline:
            return live
        if live + 1e-6 < base:
            # Pins were zeroed (new job started) without a save: baseline is stale.
            return live
        return max(0.0, live - base)

    def current_totals(self):
        """Consumable totals including the current job so far."""
        out = {}
        in_job = self._job_active()
        for key, name, pin, sk, kind in CONSUMABLE_STATS:
            try:
                saved = float(self.h.statsSaved.get(sk, 0) or 0)
            except Exception:
                saved = 0.0
            if in_job:
                saved += self._job_part(key, pin)
            if kind == 'int':
                saved = int(round(saved))
            out[key] = max(0, saved) if kind == 'int' else max(0.0, saved)
        return out

    def _length_text(self, value):
        div = float(getattr(self.h, 'statsDivisor', 1) or 1)
        unit = 'm' if div == 1000 else 'in'
        return '{:.2f} {}'.format(value / div, unit)

    def totals_lines(self):
        t = self.current_totals()
        return [
            ('Pierce count', '{:d}'.format(int(t['pierce']))),
            ('Torch on time', _hms(t['torch'])),
            ('Cut time', _hms(t['cut'])),
            ('Cut length', self._length_text(t['length'])),
        ]

    # ------------------------------------------------------- wear warning
    def _wear_limits(self):
        """(torch-time limit in seconds, pierce-count limit); 0 means disabled."""
        # Only a key that is actually present in the prefs overrides the
        # constants above. (QtVCP's getpref writes its default into the file
        # when a key is missing, which would freeze the constants after the
        # first start.)
        hours, pierces = WEAR_TORCH_HOURS, WEAR_PIERCE_LIMIT
        p = None
        try:
            p = self._prefs()
        except Exception:
            p = None
        if p is not None and self._pref_has(p, PREF_WEAR_TORCH_HOURS):
            try:
                hours = float(p.getpref(PREF_WEAR_TORCH_HOURS, WEAR_TORCH_HOURS, float, PREFS_SECTION))
            except Exception:
                hours = WEAR_TORCH_HOURS
        if p is not None and self._pref_has(p, PREF_WEAR_PIERCE_LIMIT):
            try:
                pierces = int(float(p.getpref(PREF_WEAR_PIERCE_LIMIT, WEAR_PIERCE_LIMIT, float, PREFS_SECTION)))
            except Exception:
                pierces = WEAR_PIERCE_LIMIT
        if hours != hours or hours < 0:      # NaN or negative: fall back
            hours = WEAR_TORCH_HOURS
        if pierces < 0:
            pierces = WEAR_PIERCE_LIMIT
        return hours * 3600.0, pierces

    @staticmethod
    def _pref_has(p, key):
        try:
            return bool(p.has_option(PREFS_SECTION, key))
        except Exception:
            return False

    def wear_status(self):
        """Consumable usage against the wear limits (uses the mid-job baseline)."""
        t = self.current_totals()
        torch_limit, pierce_limit = self._wear_limits()
        torch_over = torch_limit > 0 and t['torch'] >= torch_limit - 1e-6
        pierce_over = pierce_limit > 0 and int(t['pierce']) >= pierce_limit
        return {
            'torch': float(t['torch']), 'torch_limit': torch_limit, 'torch_over': torch_over,
            'pierce': int(t['pierce']), 'pierce_limit': pierce_limit, 'pierce_over': pierce_over,
            'over': bool(torch_over or pierce_over),
        }

    def wear_warning_lines(self, st=None):
        st = st or self.wear_status()
        if not st['over']:
            return []
        lines = ['WARNING: consumables have passed the wear limit.']
        if st['torch_limit'] > 0:
            lines.append('Torch on time  {} / {}{}'.format(
                _hms(st['torch']), _hms(st['torch_limit']), '  (over)' if st['torch_over'] else ''))
        if st['pierce_limit'] > 0:
            lines.append('Pierce count   {} / {}{}'.format(
                st['pierce'], st['pierce_limit'], '  (over)' if st['pierce_over'] else ''))
        lines.append('Replace the consumables and reset the totals if needed.')
        return lines

    def _wear_indicator_text(self, st):
        if st['torch_limit'] > 0:
            text = 'TIP {}/{}'.format(_hm(st['torch']), _hm(st['torch_limit']))
            if st['pierce_limit'] > 0 and st['pierce_over'] and not st['torch_over']:
                text += ' P{}/{}'.format(st['pierce'], st['pierce_limit'])
            return text
        if st['pierce_limit'] > 0:
            return 'TIP P{}/{}'.format(st['pierce'], st['pierce_limit'])
        return ''

    def _ensure_wear_ui(self):
        if self._wear_ui_ready:
            return True
        try:
            from PyQt5.QtCore import Qt
            from PyQt5.QtWidgets import QFrame, QLabel

            sb = self.h.w.statusbar
            if sb is None:
                return False
            lbl = QLabel('TIP 0:00/3:00', sb)
            lbl.setObjectName('arcrunner_tip_wear_label')
            lbl.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            sep = QFrame(sb)
            sep.setObjectName('arcrunner_tip_wear_sep')
            sep.setFrameShape(QFrame.VLine)
            sep.setFrameShadow(QFrame.Sunken)

            # Right after the duty-cycle readout (duty inserts a separator at
            # permanent index 1 and its widget at 2). Fall back to index 1.
            idx = 1
            duty = sb.findChild(QLabel, 'arcrunner_duty_label')
            if duty is not None:
                lay = sb.layout()
                for i in range(lay.count()):
                    item = lay.itemAt(i)
                    wdg = item.widget() if item is not None else None
                    if wdg is not None and (wdg is duty or wdg.isAncestorOf(duty)):
                        idx = i + 1
                        break
                else:
                    idx = 3
            sb.insertPermanentWidget(idx, sep)
            sb.insertPermanentWidget(idx + 1, lbl)
            self._wear_label = lbl
            self._wear_sep = sep
            self._wear_ui_ready = True
            return True
        except Exception:
            return False

    def _update_wear(self):
        st = self.wear_status()
        if st['over'] and not self._wear_tripped:
            self._wear_tripped = True
            parts = []
            if st['torch_over']:
                parts.append('Torch on time {} / {}'.format(_hms(st['torch']), _hms(st['torch_limit'])))
            if st['pierce_over']:
                parts.append('Pierce count {} / {}'.format(st['pierce'], st['pierce_limit']))
            self._log('Consumable wear warning: ' + ', '.join(parts) +
                      ' - consumables have passed the wear limit (warning only)')
        elif not st['over'] and self._wear_tripped:
            # Totals reset (or limit raised): re-arm so the next trip is logged.
            self._wear_tripped = False

        if not self._ensure_wear_ui():
            return
        text = self._wear_indicator_text(st)
        mode = 'off' if not text else ('warn' if st['over'] else 'normal')
        if mode == 'off':
            self._wear_label.hide()
            self._wear_sep.hide()
            return
        self._wear_label.show()
        self._wear_sep.show()
        if mode != self._wear_last_mode:
            if mode == 'warn':
                self._wear_label.setStyleSheet(
                    'font-family: "IBM Plex Mono"; font-size: 9.5pt; font-weight: 600; '
                    'color: #ffb020; background: transparent; padding: 1px 2px;')
            else:
                self._wear_label.setStyleSheet(
                    'font-family: "IBM Plex Mono"; font-size: 9.5pt; font-weight: 500; '
                    'color: #5cff8d; background: transparent; padding: 1px 2px;')
            self._wear_last_mode = mode
        if text != self._wear_last_text:
            self._wear_label.setText(text)
            self._wear_last_text = text
        tip = ['Consumable life (warning only, never pauses a job)']
        if st['torch_limit'] > 0:
            tip.append('Torch on time: {} / {}'.format(_hms(st['torch']), _hms(st['torch_limit'])))
        if st['pierce_limit'] > 0:
            tip.append('Pierce count: {} / {}'.format(st['pierce'], st['pierce_limit']))
        if st['over']:
            tip.append('Wear limit passed: replace the consumables and reset the totals.')
        tip.append('Limits: [ARCRUNNER_TIP] in the prefs file.')
        tip = '\n'.join(tip)
        if self._wear_label.toolTip() != tip:
            self._wear_label.setToolTip(tip)

    # ------------------------------------------------------------------ reset
    def reset_consumables(self, reason):
        before = self.totals_lines()
        p = self._prefs()
        for key, name, pin, sk, kind in CONSUMABLE_STATS:
            try:
                if kind == 'int':
                    p.putpref(name, 0, int, 'STATISTICS')
                else:
                    p.putpref(name, 0.0, float, 'STATISTICS')
            except Exception:
                pass
            try:
                self.h.statsSaved[sk] = 0
            except Exception:
                pass
        if self._job_active():
            self._baseline = {key: float(self._pin(pin, 0) or 0)
                              for key, name, pin, sk, kind in CONSUMABLE_STATS}
        else:
            self._baseline = {}
        self._store_baseline()
        try:
            self.h.statistics_load()
        except Exception:
            pass
        self._log('Consumable life reset ({}) - was: {}'.format(
            reason, ', '.join('{} {}'.format(n, v) for n, v in before)))

    def _correct_saved_totals(self):
        """Subtract the mid-job baseline from the totals statistics_save() wrote."""
        if not self._baseline:
            return
        p = self._prefs()
        for key, name, pin, sk, kind in CONSUMABLE_STATS:
            live = float(self._pin(pin, 0) or 0)
            base = float(self._baseline.get(key, 0.0))
            if live + 1e-6 < base:
                continue  # stale baseline from an earlier job
            try:
                saved = float(p.getpref(name, 0.0, float, 'STATISTICS'))
            except Exception:
                continue
            new = max(0.0, saved - min(base, live))
            try:
                if kind == 'int':
                    p.putpref(name, int(round(new)), int, 'STATISTICS')
                else:
                    p.putpref(name, '{:0.2f}'.format(new), float, 'STATISTICS')
            except Exception:
                pass
        self._baseline = {}
        self._store_baseline()
        try:
            self.h.statistics_load()
        except Exception:
            pass

    # ---------------------------------------------------------------- dialogs
    def _ask(self, title, question, buttons, default_index):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QDialog, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QGridLayout

        dlg = QDialog(self.h.w)
        dlg.setObjectName('arcrunner_tip_dialog')
        dlg.setWindowTitle(title)
        dlg.setModal(True)
        dlg.setStyleSheet(DIALOG_QSS)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(12)

        t = QLabel(title, dlg)
        t.setObjectName('arcrunner_tip_title')
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)

        q = QLabel(question, dlg)
        q.setAlignment(Qt.AlignCenter)
        q.setWordWrap(True)
        lay.addWidget(q)

        try:
            wear_lines = self.wear_warning_lines()
        except Exception:
            wear_lines = []
        if wear_lines:
            wl = QLabel('\n'.join(wear_lines), dlg)
            wl.setObjectName('arcrunner_tip_wear')
            wl.setAlignment(Qt.AlignCenter)
            lay.addWidget(wl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(28)
        head = QLabel('Current consumable totals', dlg)
        head.setAlignment(Qt.AlignCenter)
        lines = self.totals_lines()
        stats = QLabel('\n'.join('{:<15}{:>12}'.format(n, v) for n, v in lines), dlg)
        stats.setObjectName('arcrunner_tip_stats')
        box = QVBoxLayout()
        box.addWidget(head)
        box.addWidget(stats)
        lay.addLayout(box)

        row = QHBoxLayout()
        row.addStretch(1)
        result = {'value': None}
        btns = []
        for idx, (label, value) in enumerate(buttons):
            b = QPushButton(label, dlg)
            b.setAutoDefault(False)
            b.setDefault(False)
            def _click(_checked=False, v=value):
                result['value'] = v
                dlg.accept()
            b.clicked.connect(_click)
            row.addWidget(b)
            btns.append(b)
        row.addStretch(1)
        lay.addLayout(row)

        # Escape / window close = the safe choice (last button).
        safe_value = buttons[-1][1]
        dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        btns[default_index].setDefault(True)
        btns[default_index].setFocus(Qt.OtherFocusReason)
        self._dialog_open = True
        try:
            dlg.exec_()
        finally:
            self._dialog_open = False
        return result['value'] if result['value'] is not None else safe_value

    # -------------------------------------------------------- job start prompt
    def _run_wrapper(self, *a, **k):
        # The run button's clicked signal may pass a checked-state argument.
        a = ()
        k = {}
        h = self.h
        try:
            rfl_load = bool(getattr(h, 'startLine', 0) and getattr(h, 'rflSelected', False))
            rfl_restart = bool(getattr(h, 'rflActive', False)) or \
                'rfl.ngc' in str(getattr(h, 'lastLoadedProgram', '') or '')
            dry = not h.w.torch_enable.isChecked()
            idle = self._idle()
        except Exception:
            rfl_load = rfl_restart = dry = False
            idle = True
        if self._dialog_open:
            return None
        if idle and not rfl_load and not rfl_restart and not dry:
            choice = self._ask(
                'CYCLE START',
                'Was the tip changed before this job?',
                (('YES', 'yes'), ('NO', 'no'), ('CANCEL', 'cancel')),
                1)
            if choice == 'cancel':
                self._log('Cycle start cancelled at the tip-change prompt')
                return None
            if choice == 'yes':
                self.reset_consumables('CYCLE START')
        return self._orig_run(*a, **k)

    def _save_wrapper(self, *a, **k):
        r = self._orig_save(*a, **k)
        try:
            self._correct_saved_totals()
        except Exception as e:
            self._log('Tip-change statistics correction error: {}'.format(e))
        return r

    # ------------------------------------------------------------ hook install
    def _install_hooks(self):
        if self._hooks_done:
            return
        h = self.h
        # The run button's clicked signal was connected to the bound original
        # method after qtplasmac_custom.py ran, so reconnect it here.
        self._orig_run = h.run_clicked
        self._orig_save = h.statistics_save
        h.run_clicked = self._run_wrapper
        h.statistics_save = self._save_wrapper
        try:
            h.w.run.clicked.disconnect()
        except Exception:
            pass
        h.w.run.clicked.connect(h.run_clicked)
        self._install_resume_filter()
        self._hooks_done = True

    def _install_resume_filter(self):
        from PyQt5.QtCore import QObject, QEvent, Qt

        ctl = self

        class _ResumeFilter(QObject):
            def eventFilter(self, obj, ev):
                try:
                    et = ev.type()
                    press = et == QEvent.MouseButtonPress or et == QEvent.TouchBegin
                    if et == QEvent.KeyPress and ev.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                        press = True
                    if press and ctl._cc_active and ctl._paused() and not ctl._dialog_open:
                        ctl._hold_resume_from_button()
                        return True
                except Exception:
                    pass
                return False

        self._resume_filter = _ResumeFilter(self.h.w)
        self.h.w.pause.installEventFilter(self._resume_filter)

    def _changing(self):
        return bool(self._pin('plasmac.consumable-changing', False))

    def _hold_resume_from_button(self):
        # Send the torch back (same as pressing CHANGE TIP again) but remember
        # that the operator asked to resume.
        try:
            self.hal.set_p('plasmac.consumable-change', '0')
        except Exception:
            pass
        self._resume_held = True
        self._log('Cycle resume held until the tip-change prompt is answered')

    def _ext_resume_check(self):
        # External HAL pause/resume inputs call ACTION.PAUSE() directly.
        # If the program resumed while the torch was out for a tip change,
        # pause it again straight away and send the torch back.
        if self._cc_active and self._changing() and not self._paused() and not self._idle():
            try:
                self.action.PAUSE()
            except Exception:
                pass
            try:
                self.hal.set_p('plasmac.consumable-change', '0')
            except Exception:
                pass
            self._resume_held = True
            self._log('Cycle resume held until the tip-change prompt is answered')

    # ------------------------------------------------------------------- tick
    def tick(self):
        if not self._hooks_done:
            self._install_hooks()

        changing = self._changing()
        if changing and not self._cc_active:
            self._cc_active = True
            self._resume_held = False
        if self._cc_active and changing:
            self._ext_resume_check()
        if self._cc_active and not changing:
            # Torch is back (or the change was cancelled).
            self._cc_active = False
            self._cc_prompt_pending = True

        if self._cc_prompt_pending and not self._dialog_open:
            # Wait until the return move has finished and the machine is
            # settled: paused (wait or held resume) or idle (stopped).
            if self._changing():
                return
            if not (self._paused() or self._idle()):
                # Resumed by a path we did not catch: pause before the torch fires.
                try:
                    self.action.PAUSE()
                    self._resume_held = True
                except Exception:
                    pass
                return
            self._cc_prompt_pending = False
            self._after_tip_change()

        # Baseline left over after a job that did not save statistics (dry run).
        if self._baseline and self._idle() and not getattr(self.h, 'jobRunning', False):
            live = float(self._pin('plasmac.run-time', 0) or 0)
            if all(float(self._pin(pin, 0) or 0) + 1e-6 < self._baseline.get(key, 0.0)
                   for key, name, pin, sk, kind in CONSUMABLE_STATS):
                self._baseline = {}
                self._store_baseline()

        try:
            self._update_wear()
        except Exception:
            pass

    def _after_tip_change(self):
        resume_after = self._resume_held and self._paused()
        self._resume_held = False
        choice = self._ask(
            'TIP CHANGE',
            'The torch is back from the tip change.\nReset the consumable life totals?',
            (('RESET TOTALS', 'reset'), ('KEEP TOTALS', 'keep')),
            1)
        if choice == 'reset':
            self.reset_consumables('CHANGE TIP')
        else:
            self._log('Consumable life totals kept after tip change')
        if resume_after and self._paused():
            try:
                self.action.PAUSE()
                self._log('Cycle resumed after the tip-change prompt')
            except Exception:
                pass
