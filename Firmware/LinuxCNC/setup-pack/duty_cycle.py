# duty_cycle.py - ArcRunner plasma duty-cycle limiter (QtPlasmaC 2.9.10)
#
# Tracks actual arc-on time over a rolling 10-minute window and pauses between
# cuts (never mid-cut) before the plasma cutter's duty-cycle limit is exceeded.
#
# ============================================================================
# CUTTER RATING TABLE — edit here for a different plasma cutter (e.g. 5x10)
# ============================================================================
# Hypertherm Powermax 45XP (Operator Manual 809240, 200-240 V 1-ph, 40 C / 104 F):
#   50% @ 45 A  (5:00 arc-on in any 10:00 rolling window)
#   60% @ 41 A  (6:00 arc-on in any 10:00 rolling window)
#  100% @ 32 A  (continuous)
try:
    import plasma_machine as _pm
except Exception:
    _pm = None

CUTTER_NAME = 'Hypertherm Powermax 45XP'
WINDOW_SEC = 600.0            # 10-minute rolling window (seconds)
DEFAULT_AMPS = 45.0           # Conservative fallback if CUT_AMPS is missing/invalid
DUTY_RATINGS = (
    (32.0, 1.00),             # (amps, duty_fraction) sorted ascending by amps
    (41.0, 0.60),
    (45.0, 0.50),
)


def reload_profile(profile=None):
    """Refresh module duty-cycle rating globals from the active machine profile."""
    global CUTTER_NAME, WINDOW_SEC, DEFAULT_AMPS, DUTY_RATINGS
    if _pm is None:
        return
    try:
        spec = _pm.duty_cycle_spec(profile)
        CUTTER_NAME = spec['cutter_name']
        WINDOW_SEC = spec['window_sec']
        DEFAULT_AMPS = spec['default_amps']
        DUTY_RATINGS = spec['ratings']
    except Exception:
        pass


reload_profile()

# Extra seconds added to each estimated cut for arc-establish + pierce-to-cut Z move
# while the arc is already lit.
ARC_OVERHEAD_SEC = 1.0

# Fallback cut estimate (seconds) if a loaded G-code file cannot be parsed.
FALLBACK_CUT_SEC = 15.0

# Tolerance (seconds) when waiting for full recovery before a single cut that
# is itself longer than the entire duty-cycle allowance.
FULL_RECOVERY_EPS_SEC = 0.5

# Usage fraction at which the indicator switches from green to amber warning.
WARN_FRACTION = 0.80

# Persistence filename inside the LinuxCNC config directory.
HISTORY_FILENAME = 'arcrunner_duty_history.json'

import json
import math
import os
import shutil
import tempfile
import time


def duty_for_amps(amps, ratings=None, default_amps=None):
    if ratings is None:
        ratings = DUTY_RATINGS
    if default_amps is None:
        default_amps = DEFAULT_AMPS
    """Return conservative duty-cycle fraction (0..1) for the given amperage.

    Between rated points, uses the next higher rated point's lower duty cycle.
    Missing, zero, or negative amperage falls back to default_amps (45 A).
    Amperage above the highest rated point scales conservatively downward.
    """
    try:
        a = float(amps)
    except (TypeError, ValueError):
        a = 0.0
    if a <= 0.0 or math.isnan(a) or math.isinf(a):
        a = float(default_amps)

    pts = sorted(ratings, key=lambda p: p[0])
    if not pts:
        return 0.50
    if a <= pts[0][0]:
        return float(pts[0][1])
    for rated_a, rated_duty in pts:
        if a <= rated_a:
            return float(rated_duty)
    # Above highest rated amperage: conservatively scale down from highest rating
    top_a, top_duty = pts[-1]
    return max(0.10, min(float(top_duty), float(top_duty) * (top_a / a)))


def format_mmss(seconds):
    """Format seconds as M:SS (rounded up for positive countdowns)."""
    s = max(0, int(math.ceil(seconds)))
    return '{}:{:02d}'.format(s // 60, s % 60)


def format_mmss_floor(seconds):
    """Format seconds as M:SS (rounded to nearest second for usage display)."""
    s = max(0, int(round(seconds)))
    return '{}:{:02d}'.format(s // 60, s % 60)


class RollingWindowTracker:
    """Tracks arc-on intervals [start_wall, end_wall] over a rolling window."""

    def __init__(self, window_sec=None, history_path=None):
        self.window_sec = float(WINDOW_SEC if window_sec is None else window_sec)
        self.history_path = history_path
        self.intervals = []          # completed [start_wall, end_wall] pairs
        self._active_start_wall = None
        self._active_start_mono = None
        self._last_save_mono = 0.0
        if self.history_path:
            self.load()

    def _active_interval(self, now_wall, now_mono):
        if self._active_start_wall is None:
            return None
        dur = max(0.0, now_mono - self._active_start_mono)
        end_w = self._active_start_wall + dur
        # Guard against large wall-clock jumps while keeping duration accurate
        if abs(end_w - now_wall) > 5.0:
            end_w = now_wall
            start_w = now_wall - dur
        else:
            start_w = self._active_start_wall
        return [start_w, end_w]

    def _all_intervals(self, now_wall, now_mono):
        out = list(self.intervals)
        act = self._active_interval(now_wall, now_mono)
        if act is not None and act[1] > act[0]:
            out.append(act)
        return out

    def prune(self, now_wall):
        cutoff = now_wall - self.window_sec
        kept = []
        for s, e in self.intervals:
            if e > cutoff and e > s:
                kept.append([max(s, cutoff), min(e, now_wall)])
        self.intervals = kept

    def update(self, arc_on, now_wall=None, now_mono=None):
        if now_wall is None:
            now_wall = time.time()
        if now_mono is None:
            now_mono = time.monotonic()

        if arc_on:
            if self._active_start_wall is None:
                self._active_start_wall = now_wall
                self._active_start_mono = now_mono
            elif now_mono - self._last_save_mono >= 5.0:
                self.save(now_wall, now_mono)
        else:
            if self._active_start_wall is not None:
                act = self._active_interval(now_wall, now_mono)
                self._active_start_wall = None
                self._active_start_mono = None
                if act is not None and (act[1] - act[0]) >= 0.02:
                    self.intervals.append(act)
                self.prune(now_wall)
                self.save(now_wall, now_mono)

        self.prune(now_wall)

    def used_sec(self, now_wall=None, now_mono=None):
        if now_wall is None:
            now_wall = time.time()
        if now_mono is None:
            now_mono = time.monotonic()
        cutoff = now_wall - self.window_sec
        total = 0.0
        for s, e in self._all_intervals(now_wall, now_mono):
            if e <= cutoff or s >= now_wall:
                continue
            total += min(e, now_wall) - max(s, cutoff)
        return max(0.0, min(self.window_sec, total))

    def cooldown_sec(self, allowance_sec, next_cut_sec, now_wall=None, now_mono=None):
        """Return (wait_sec, over_single_cut_limit).

        Computes the exact wait time (seconds) until enough old arc-on time
        ages out of the rolling window so that next_cut_sec fits inside
        allowance_sec. If next_cut_sec > allowance_sec, waits only until the
        window has fully recovered (used <= FULL_RECOVERY_EPS_SEC).
        """
        if now_wall is None:
            now_wall = time.time()
        if now_mono is None:
            now_mono = time.monotonic()

        allowance = max(0.0, float(allowance_sec))
        needed = max(0.0, float(next_cut_sec))
        over_limit = needed > allowance

        if allowance >= self.window_sec - 0.01:
            return (0.0, False)

        used = self.used_sec(now_wall, now_mono)
        if over_limit:
            target_used = FULL_RECOVERY_EPS_SEC
        else:
            target_used = max(0.0, allowance - needed)

        if used <= target_used:
            return (0.0, over_limit)

        # Need to shed 'excess' seconds from the oldest end of [now - W, now]
        excess = used - target_used
        cutoff = now_wall - self.window_sec
        clipped = []
        for s, e in self._all_intervals(now_wall, now_mono):
            cs = max(s, cutoff)
            ce = min(e, now_wall)
            if ce > cs:
                clipped.append((cs, ce))
        clipped.sort(key=lambda iv: iv[0])

        # Merge any overlapping clipped intervals
        merged = []
        for cs, ce in clipped:
            if merged and cs <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], ce))
            else:
                merged.append((cs, ce))

        rem = excess
        for cs, ce in merged:
            dur = ce - cs
            if dur < rem - 1e-9:
                rem -= dur
            else:
                new_cutoff = cs + rem
                return (max(0.0, new_cutoff - cutoff), over_limit)

        # Fallback: wait for the newest interval to age out
        if merged:
            return (max(0.0, merged[-1][1] - cutoff), over_limit)
        return (0.0, over_limit)

    def save(self, now_wall=None, now_mono=None):
        if not self.history_path:
            return
        if now_wall is None:
            now_wall = time.time()
        if now_mono is None:
            now_mono = time.monotonic()
        self._last_save_mono = now_mono
        cutoff = now_wall - self.window_sec
        data = {
            'version': 1,
            'cutter': CUTTER_NAME,
            'window_sec': self.window_sec,
            'saved_at': now_wall,
            'intervals': [
                [round(max(s, cutoff), 3), round(min(e, now_wall), 3)]
                for s, e in self._all_intervals(now_wall, now_mono)
                if e > cutoff and e > s
            ],
        }
        try:
            d = os.path.dirname(self.history_path) or '.'
            fd, tmp = tempfile.mkstemp(prefix='.duty_', suffix='.tmp', dir=d)
            try:
                with os.fdopen(fd, 'w') as f:
                    json.dump(data, f)
                os.replace(tmp, self.history_path)
            except Exception:
                try:
                    os.unlink(tmp)
                except Exception:
                    pass
        except Exception:
            pass

    def load(self):
        if not self.history_path or not os.path.isfile(self.history_path):
            return
        try:
            with open(self.history_path, 'r') as f:
                data = json.load(f)
            now_wall = time.time()
            cutoff = now_wall - self.window_sec
            raw = data.get('intervals', [])
            loaded = []
            for item in raw:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    s, e = float(item[0]), float(item[1])
                    if e > cutoff and e > s and s <= now_wall + 5.0:
                        loaded.append([max(s, cutoff), min(e, now_wall)])
            loaded.sort(key=lambda iv: iv[0])
            self.intervals = loaded
        except Exception:
            self.intervals = []


def parse_program_cuts(path, ini_path):
    """Interpret a G-code program and return a list of cuts in execution order.

    Each entry is a dict:
        {'index': int, 'start_line': int, 'end_line': int, 'length_mm': float}
    Returns None if the program cannot be parsed.
    """
    if not path or not os.path.isfile(path):
        return None
    try:
        import gcode
        import linuxcnc
        from rs274 import glcanon, interpret
    except Exception:
        return None

    class _NullProgress:
        def update(self, *a):
            pass

        def nextphase(self, *a):
            pass

    class _CutCanon(glcanon.GLCanon, interpret.StatMixin):
        def __init__(self, stat):
            glcanon.GLCanon.__init__(self, {}, 'xyz')
            interpret.StatMixin.__init__(self, stat, 0)
            self.progress = _NullProgress()
            self.cuts = []
            self._cur = None
            self._torch = False
            self._lineno = 0

        def next_line(self, state):
            glcanon.GLCanon.next_line(self, state)
            self._lineno = int(getattr(state, 'sequence_number', 0) or 0)
            torch_now = state.spindle in (3, 4)
            if torch_now and not self._torch:
                self._cur = {
                    'index': len(self.cuts),
                    'start_line': self._lineno,
                    'end_line': self._lineno,
                    'length_mm': 0.0,
                }
                self.cuts.append(self._cur)
            elif not torch_now and self._torch:
                if self._cur is not None and self._lineno > self._cur['end_line']:
                    self._cur['end_line'] = self._lineno
                self._cur = None
            self._torch = torch_now

        def straight_feed(self, *args):
            start = tuple(self.lo)
            glcanon.GLCanon.straight_feed(self, *args)
            end = tuple(self.lo)
            if self._torch and self._cur is not None:
                # GLCanon stores internal coordinates in inches
                dist_mm = math.hypot(end[0] - start[0], end[1] - start[1]) * 25.4
                self._cur['length_mm'] += dist_mm
                if self._lineno > self._cur['end_line']:
                    self._cur['end_line'] = self._lineno

        def arc_feed(self, *args):
            before = len(self.arcfeed)
            glcanon.GLCanon.arc_feed(self, *args)
            if self._torch and self._cur is not None:
                segs = self.arcfeed[before:]
                for _ln, s, e, _f, _t in segs:
                    self._cur['length_mm'] += math.hypot(e[0] - s[0], e[1] - s[1]) * 25.4
                if self._lineno > self._cur['end_line']:
                    self._cur['end_line'] = self._lineno

    tmpdir = tempfile.mkdtemp(prefix='arcrunner_duty_')
    try:
        stat = linuxcnc.stat()
        stat.poll()
        ini = linuxcnc.ini(ini_path) if ini_path else None
        param = ini.find('RS274NGC', 'PARAMETER_FILE') if ini else None
        tmp_param = os.path.join(tmpdir, os.path.basename(param or 'linuxcnc.var'))
        if param:
            if not os.path.isabs(param) and ini_path:
                param = os.path.join(os.path.dirname(ini_path), param)
            if os.path.isfile(param):
                shutil.copy(param, tmp_param)

        # Track temporary marking materials ((o=0, ... ca=, fr=) / ;ArcRunner:phase=mark)
        # so marking strokes use their own amps (10-16 A -> 100% duty) and speed.
        import re as _dc_re
        temp_meta_by_line = {}
        try:
            cur_meta = None
            with open(path, 'r', errors='replace') as mf:
                for i, ln in enumerate(mf, 1):
                    s = ln.strip()
                    up = s.upper()
                    if s.lower().startswith('(o=0'):
                        m_ca = _dc_re.search(r'\bca\s*=\s*([0-9]*\.?[0-9]+)', s, _dc_re.IGNORECASE)
                        m_fr = _dc_re.search(r'\bfr\s*=\s*([0-9]*\.?[0-9]+)', s, _dc_re.IGNORECASE)
                        m_pd = _dc_re.search(r'\bpd\s*=\s*([0-9]*\.?[0-9]+)', s, _dc_re.IGNORECASE)
                        cur_meta = {
                            'amps': float(m_ca.group(1)) if m_ca else None,
                            'feed_mm_min': float(m_fr.group(1)) if m_fr else None,
                            'pierce_delay': float(m_pd.group(1)) if m_pd else 0.0,
                        }
                    elif up.startswith('M190'):
                        m_p = _dc_re.search(r'P\s*(\d+)', up)
                        if m_p and int(m_p.group(1)) < 1000000:
                            cur_meta = None
                    elif _dc_re.match(r'^M0*65\b.*\bP0*2\b', up):
                        cur_meta = None
                    if cur_meta is not None:
                        temp_meta_by_line[i] = cur_meta
        except Exception:
            temp_meta_by_line = {}

        canon = _CutCanon(stat)
        canon.parameter_file = tmp_param
        unitcode = 'G%d' % (20 + (stat.linear_units == 1))

        # Comment out QtPlasmaC M190 / M66 lines in a temp copy so gcode.parse succeeds
        parse_path = path
        try:
            with open(path, 'r', errors='replace') as pf:
                src = pf.readlines()
            changed = False
            out = []
            for ln in src:
                up = ln.lstrip().upper()
                if up.startswith('M190') or up.startswith('M66'):
                    out.append('(' + ln.strip() + ')\n')
                    changed = True
                else:
                    out.append(ln)
            if changed:
                parse_path = os.path.join(tmpdir, 'duty_parse.ngc')
                with open(parse_path, 'w') as pf:
                    pf.writelines(out)
        except Exception:
            parse_path = path

        result, _seq = gcode.parse(parse_path, canon, unitcode, '')
        if result > gcode.MIN_ERROR:
            return None
        for c in canon.cuts:
            tm = temp_meta_by_line.get(c['start_line'])
            if tm:
                if tm.get('amps') is not None:
                    c['amps'] = tm['amps']
                if tm.get('feed_mm_min') is not None:
                    c['feed_mm_min'] = tm['feed_mm_min']
                if tm.get('pierce_delay') is not None:
                    c['pierce_delay'] = tm['pierce_delay']
        return canon.cuts
    except Exception:
        return None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


class DutyCycleController:
    """QtPlasmaC screen integration for ArcRunner plasma duty-cycle limiting."""

    def __init__(self, handler, hal_mod, status_obj, linuxcnc_mod):
        self.h = handler
        self.hal = hal_mod
        self.status = status_obj
        self.linuxcnc = linuxcnc_mod

        # Optional test-only override via environment variable; defaults to 600.0 s (10 min).
        try:
            env_win = os.environ.get('ARCRUNNER_DUTY_WINDOW_SEC')
            win_sec = float(env_win) if env_win else WINDOW_SEC
            if win_sec <= 0:
                win_sec = WINDOW_SEC
        except Exception:
            win_sec = WINDOW_SEC

        cfg_dir = getattr(handler.PATHS, 'CONFIGPATH', '') or '.'
        hist_path = os.path.join(cfg_dir, HISTORY_FILENAME)
        self.tracker = RollingWindowTracker(window_sec=win_sec, history_path=hist_path)

        # Create the HAL output pin that feeds arcrunner_postgui.hal's pre-pierce gate.
        self.dutyHoldPin = handler.h.newpin('duty_hold', hal_mod.HAL_BIT, hal_mod.HAL_OUT)
        self.dutyHoldPin.set(False)

        # Cached program cut list
        self._file_key = None
        self._cuts = None

        # Cooldown / hold state
        self._was_holding = False
        self._locked_cut_sec = None
        self._locked_over_limit = False
        self._warned_over_limit_for_cut = None

        # Statusbar UI widgets (created lazily once statusbar is ready)
        self._ui_ready = False
        self._container = None
        self._label = None
        self._bar = None
        self._last_style_mode = None
        self._last_text = None
        self._last_bar_val = -1

    def _hal_bool(self, pin_name, default=False):
        try:
            return bool(self.hal.get_value(pin_name))
        except Exception:
            return default

    def _hal_int(self, pin_name, default=0):
        try:
            return int(self.hal.get_value(pin_name))
        except Exception:
            return default

    def _read_amps(self):
        try:
            v = float(self.h.w.cut_amps.value())
            if v > 0:
                return v
        except Exception:
            pass
        return DEFAULT_AMPS

    def _read_cut_params(self):
        """Return (feed_mm_min, pierce_delay_s, puddle_delay_s, pause_end_s, feed_override)."""
        try:
            self.status.stat.poll()
            is_inch = (self.status.stat.program_units == 1)
            feed_ovr = float(getattr(self.status.stat, 'feedrate', 1.0) or 1.0)
        except Exception:
            is_inch = False
            feed_ovr = 1.0

        try:
            feed = float(self.h.w.cut_feed_rate.value())
            if is_inch:
                feed *= 25.4
        except Exception:
            feed = 1000.0
        if feed <= 1.0:
            feed = 1000.0

        try:
            pierce_delay = float(self.h.w.pierce_delay.value())
        except Exception:
            pierce_delay = 0.5
        try:
            puddle_delay = float(self.h.w.puddle_jump_delay.value())
        except Exception:
            puddle_delay = 0.0
        try:
            pause_end = float(self.h.w.pause_at_end.value())
        except Exception:
            pause_end = 0.0

        return (feed, max(0.0, pierce_delay), max(0.0, puddle_delay), max(0.0, pause_end), feed_ovr)

    def _estimate_cut_sec(self, cut):
        if cut is None:
            return FALLBACK_CUT_SEC
        feed, pierce_d, puddle_d, pause_e, feed_ovr = self._read_cut_params()
        if cut.get('feed_mm_min') and cut['feed_mm_min'] > 1.0:
            feed = float(cut['feed_mm_min'])
        if cut.get('pierce_delay') is not None:
            pierce_d = max(0.0, float(cut['pierce_delay']))
            puddle_d = 0.0
            pause_e = 0.0
        # Conservative: if operator lowered feed override below 100%, cut takes longer.
        eff_feed = feed * min(1.0, max(0.1, feed_ovr))
        move_sec = (cut['length_mm'] / eff_feed) * 60.0 if eff_feed > 0 else 0.0
        return max(0.5, move_sec + pierce_d + puddle_d + pause_e + ARC_OVERHEAD_SEC)

    def _refresh_program_cuts(self):
        try:
            path = self.status.stat.file or ''
        except Exception:
            path = ''
        if not path or not os.path.isfile(path):
            if self._file_key is not None:
                self._file_key = None
                self._cuts = None
                self._warned_over_limit_for_cut = None
            return
        try:
            mtime = os.path.getmtime(path)
        except Exception:
            mtime = 0
        key = (path, mtime)
        if key == self._file_key:
            return
        self._file_key = key
        self._warned_over_limit_for_cut = None
        ini_path = getattr(self.h.PATHS, 'INI', None) or os.environ.get('INI_FILE_NAME')
        self._cuts = parse_program_cuts(path, ini_path)

    def _find_next_cut(self, cut_active):
        """Return (cut_dict_or_None, has_more_cuts) for the upcoming cut."""
        if self._cuts is None:
            # Could not parse program; assume another cut may follow while running
            return (None, True)
        if not self._cuts:
            return (None, False)

        try:
            cur_line = int(self.status.stat.motion_line or self.status.stat.current_line or 0)
        except Exception:
            cur_line = 0
        pierces = self._hal_int('plasmac.pierce-count', 0)

        if cut_active:
            # Identify the cut currently executing, then return the one after it.
            cur_idx = None
            if cur_line > 0:
                for i, c in enumerate(self._cuts):
                    if c['start_line'] <= cur_line <= c['end_line']:
                        cur_idx = i
                        break
                if cur_idx is None:
                    for i, c in enumerate(self._cuts):
                        if c['start_line'] <= cur_line:
                            cur_idx = i
            if cur_idx is None and pierces > 0:
                cur_idx = min(pierces - 1, len(self._cuts) - 1)
            if cur_idx is None:
                cur_idx = 0
            nxt = cur_idx + 1
            if nxt < len(self._cuts):
                return (self._cuts[nxt], True)
            return (None, False)
        else:
            # Not currently cutting: find the cut at or after cur_line.
            if cur_line > 0:
                for c in self._cuts:
                    if c['end_line'] >= cur_line:
                        return (c, True)
                return (None, False)
            if 0 <= pierces < len(self._cuts):
                return (self._cuts[pierces], True)
            return (self._cuts[0], True)

    def _ensure_ui(self):
        if self._ui_ready:
            return True
        try:
            from PyQt5.QtCore import Qt
            from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

            sb = self.h.w.statusbar
            if sb is None:
                return False

            container = QWidget(sb)
            container.setObjectName('arcrunner_duty_widget')
            lay = QHBoxLayout(container)
            lay.setContentsMargins(6, 0, 6, 0)
            lay.setSpacing(6)

            lbl = QLabel('DUTY 45A  0%  0:00/5:00', container)
            lbl.setObjectName('arcrunner_duty_label')
            lbl.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            lay.addWidget(lbl)

            bar = QFrame(container)
            bar.setObjectName('arcrunner_duty_bar')
            bar.setFixedSize(64, 10)
            fill = QFrame(bar)
            fill.setObjectName('arcrunner_duty_bar_fill')
            fill.setGeometry(1, 1, 0, 8)
            lay.addWidget(bar)

            sep = QFrame(sb)
            sep.setFrameShape(QFrame.VLine)
            sep.setFrameShadow(QFrame.Sunken)

            # Insert right after error_label (index 0) and before TOOL:
            sb.insertPermanentWidget(1, sep)
            sb.insertPermanentWidget(2, container)

            self._container = container
            self._label = lbl
            self._bar = bar
            self._bar_fill = fill
            self._ui_ready = True
            return True
        except Exception:
            return False

    def _apply_ui(self, mode, text, bar_pct, tooltip):
        if not self._ensure_ui():
            return
        if mode != self._last_style_mode:
            if mode == 'cooldown':
                self._label.setStyleSheet(
                    'font-family: "IBM Plex Mono"; font-size: 9.5pt; font-weight: 700; '
                    'color: #050906; background-color: #ffb020; '
                    'padding: 1px 6px; border-radius: 3px;'
                )
                self._bar.setStyleSheet(
                    'background-color: #0b140d; border: 1px solid #ffb020; border-radius: 2px;'
                )
                self._bar_fill.setStyleSheet('background-color: #ffb020; border: none;')
            elif mode == 'warn':
                self._label.setStyleSheet(
                    'font-family: "IBM Plex Mono"; font-size: 9.5pt; font-weight: 600; '
                    'color: #ffb020; background: transparent; padding: 1px 2px;'
                )
                self._bar.setStyleSheet(
                    'background-color: #0b140d; border: 1px solid #ffb020; border-radius: 2px;'
                )
                self._bar_fill.setStyleSheet('background-color: #ffb020; border: none;')
            else:
                self._label.setStyleSheet(
                    'font-family: "IBM Plex Mono"; font-size: 9.5pt; font-weight: 500; '
                    'color: #5cff8d; background: transparent; padding: 1px 2px;'
                )
                self._bar.setStyleSheet(
                    'background-color: #0b140d; border: 1px solid #2ee06b; border-radius: 2px;'
                )
                self._bar_fill.setStyleSheet('background-color: #00ff66; border: none;')
            self._last_style_mode = mode

        if text != self._last_text:
            self._label.setText(text)
            self._last_text = text

        val = max(0, min(100, int(round(bar_pct))))
        if val != self._last_bar_val:
            fw = int(round(62 * val / 100.0))
            self._bar_fill.setGeometry(1, 1, fw, 8)
            self._last_bar_val = val

        try:
            if self._container.toolTip() != tooltip:
                self._container.setToolTip(tooltip)
        except Exception:
            pass

    def _log(self, msg):
        try:
            self.status.emit('update-machine-log', msg, 'TIME')
        except Exception:
            pass

    def reload_profile(self, profile=None):
        """Reload duty-cycle ratings and window from the active machine profile."""
        reload_profile(profile)
        try:
            env_win = os.environ.get('ARCRUNNER_DUTY_WINDOW_SEC')
            win_sec = float(env_win) if env_win else WINDOW_SEC
            if win_sec <= 0:
                win_sec = WINDOW_SEC
        except Exception:
            win_sec = WINDOW_SEC
        self.tracker.window_sec = float(win_sec)
        self._file_key = None
        self._cuts = None
        self._last_ui_key = None
        self._last_ui = None
        try:
            self.tick()
        except Exception:
            pass

    def tick(self):
        """Called ~every 100 ms from user_periodic.py."""
        now_wall = time.time()
        now_mono = time.monotonic()

        try:
            self.status.stat.poll()
        except Exception:
            pass

        # 1. Track actual arc-on time (requires torch-on + arc-ok so dry runs never count)
        torch_on = self._hal_bool('plasmac.torch-on', False)
        arc_ok = self._hal_bool('plasmac.arc-ok-out', False) or self._hal_bool('plasmac.arc-ok-in', False)
        arc_active = torch_on and arc_ok
        self.tracker.update(arc_active, now_wall, now_mono)

        # 2. Refresh parsed cuts if a new program was loaded/reloaded
        self._refresh_program_cuts()

        # 3. Compute current amperage, allowance, and usage
        amps = self._read_amps()
        duty_frac = duty_for_amps(amps)
        allowance_sec = self.tracker.window_sec * duty_frac
        used_sec = self.tracker.used_sec(now_wall, now_mono)
        pct = (used_sec / allowance_sec * 100.0) if allowance_sec > 0 else 100.0

        # 4. Read machine & HAL gate state
        torch_enabled = self._hal_bool('plasmac.torch-enable', False)
        prog_running = self._hal_bool('halui.program.is-running', False)
        prog_paused = self._hal_bool('halui.program.is-paused', False)
        cut_active = self._hal_bool('arcrunner.duty-cut-gate.out', False)
        hal_holding = self._hal_bool('arcrunner.duty-holding.out', False)

        try:
            is_auto = (self.status.stat.task_mode == self.linuxcnc.MODE_AUTO)
            machine_on = (self.status.stat.task_state == self.linuxcnc.STATE_ON)
        except Exception:
            is_auto = False
            machine_on = False

        # 5. Decide whether to assert qtplasmac.duty_hold
        wait_sec = 0.0
        over_limit = False
        next_cut_sec = None
        should_hold = False

        if not machine_on or not torch_enabled or not is_auto or (not prog_running and not prog_paused):
            # Idle, dry run, E-stop, aborted, or manual mode: never hold.
            should_hold = False
            if self._was_holding:
                self._log('Duty-cycle cooldown cancelled (job stopped/idle)')
            self._was_holding = False
            self._locked_cut_sec = None
            self._locked_over_limit = False
        else:
            next_cut, has_more = self._find_next_cut(cut_active)
            if hal_holding:
                # Currently paused by our HAL pre-pierce gate right before M3.
                if not self._was_holding:
                    self._was_holding = True
                    self._locked_cut_sec = self._estimate_cut_sec(next_cut)
                    w, ov = self.tracker.cooldown_sec(allowance_sec, self._locked_cut_sec, now_wall, now_mono)
                    self._locked_over_limit = ov
                    if ov:
                        self._log(
                            'Duty-cycle cooldown: next cut (~{}) exceeds {} allowance ({:.0f}A); '
                            'waiting for full recovery (~{})'.format(
                                format_mmss_floor(self._locked_cut_sec),
                                format_mmss_floor(allowance_sec),
                                amps,
                                format_mmss(w),
                            )
                        )
                    else:
                        self._log(
                            'Duty-cycle cooldown started ({:.0f}A {:.0f}% used, next cut ~{}, wait ~{})'.format(
                                amps, pct, format_mmss_floor(self._locked_cut_sec), format_mmss(w)
                            )
                        )

                next_cut_sec = self._locked_cut_sec if self._locked_cut_sec is not None else self._estimate_cut_sec(next_cut)
                wait_sec, over_limit = self.tracker.cooldown_sec(allowance_sec, next_cut_sec, now_wall, now_mono)

                if prog_paused:
                    # Operator manually pressed CYCLE PAUSE during cooldown: do NOT auto-resume.
                    should_hold = True
                elif wait_sec > 0.0:
                    should_hold = True
                else:
                    # Cooled enough and not manually paused -> auto-resume!
                    should_hold = False
                    self._was_holding = False
                    self._locked_cut_sec = None
                    self._locked_over_limit = False
                    self._log('Duty-cycle cooldown complete; resuming cut')
            else:
                # Not currently holding in HAL. Look ahead to the next cut.
                self._was_holding = False
                self._locked_cut_sec = None
                self._locked_over_limit = False
                if has_more:
                    next_cut_sec = self._estimate_cut_sec(next_cut)
                    wait_sec, over_limit = self.tracker.cooldown_sec(allowance_sec, next_cut_sec, now_wall, now_mono)
                    if over_limit and next_cut is not None:
                        cut_id = (self._file_key, next_cut['index'])
                        if self._warned_over_limit_for_cut != cut_id:
                            self._warned_over_limit_for_cut = cut_id
                            self._log(
                                'Duty-cycle warning: cut #{} (~{}) exceeds {:.0f}A allowance ({}); '
                                'will run after full recovery'.format(
                                    next_cut['index'] + 1,
                                    format_mmss_floor(next_cut_sec),
                                    amps,
                                    format_mmss_floor(allowance_sec),
                                )
                            )
                    if wait_sec > 0.0:
                        should_hold = True

        self.dutyHoldPin.set(bool(should_hold))

        # 6. Update compact phosphor-green statusbar readout
        duty_pct_rating = int(round(duty_frac * 100.0))
        used_str = format_mmss_floor(used_sec)
        allow_str = format_mmss_floor(allowance_sec)
        win_min = self.tracker.window_sec / 60.0

        if hal_holding:
            mode = 'cooldown'
            if prog_paused:
                text = 'DUTY COOLDOWN {} [PAUSED]  ({:.0f}A {}%)'.format(
                    format_mmss(wait_sec), amps, int(round(pct))
                )
            elif over_limit and next_cut_sec is not None:
                text = 'DUTY COOLDOWN {}  (cut ~{} > {} limit)'.format(
                    format_mmss(wait_sec), format_mmss_floor(next_cut_sec), allow_str
                )
            else:
                text = 'DUTY COOLDOWN {}  ({:.0f}A {}/{})'.format(
                    format_mmss(wait_sec), amps, used_str, allow_str
                )
        else:
            mode = 'warn' if (pct >= WARN_FRACTION * 100.0) else 'normal'
            text = 'DUTY {:.0f}A {:3d}%  {}/{}'.format(
                amps, int(round(pct)), used_str, allow_str
            )

        tip_lines = [
            '{} Duty Cycle ({:.1f}-min rolling window)'.format(CUTTER_NAME, win_min),
            'Selected: {:.0f} A -> {}% rated ({} allowance)'.format(amps, duty_pct_rating, allow_str),
            'Used: {} ({:.0f}%)  |  Remaining: {}'.format(
                used_str, pct, format_mmss_floor(max(0.0, allowance_sec - used_sec))
            ),
        ]
        if next_cut_sec is not None:
            tip_lines.append('Next cut est.: ~{}'.format(format_mmss_floor(next_cut_sec)))
        if hal_holding:
            tip_lines.append('Paused between cuts to cool. CYCLE STOP cancels; auto-resumes when ready.')
        elif not torch_enabled:
            tip_lines.append('TORCH ON ENABLE is OFF (dry run does not consume duty cycle).')

        self._apply_ui(mode, text, pct, '\n'.join(tip_lines))
