# job_estimate.py - ArcRunner job time estimate (QtPlasmaC 2.9.10)
#
# Shows a compact phosphor-green readout in the bottom status bar, next to the
# duty-cycle readout (duty_cycle.py) and the TIP readout (tip_change.py):
#
#     JOB 1:20/4:05  [progress bar]
#
#   - program loaded, not started:  JOB 0:00/<estimated total>, empty bar
#   - running or paused:           JOB <elapsed job time>/<estimated total>,
#                                  bar filled by progress through the program
#   - finished:                    JOB <actual time>/<actual time>, full bar,
#                                  until the feed or rapid override is changed;
#                                  then the estimate for running it again
#   - feed override not 100%:      " @150%" (amber) after the times, so it is
#                                  clear the estimate follows the feed slider
#   - no program / CLEAR:          JOB 0:00/0:00, empty bar (always visible)
#
# The estimate is built once per loaded file from LinuxCNC's G-code parser (the
# same approach as duty_cycle.parse_program_cuts). stat.file is the filtered
# program LinuxCNC actually runs (the /tmp/emcflt-* copy), so its line numbers
# match stat.motion_line. Each tick only walks the cached segment list.
#
# Estimated total = elapsed job time + estimated time remaining, so the total
# follows reality as the job runs (learned probing time, feed override,
# duty-cycle cooldowns, pauses).

import json
import math
import os
import shutil
import tempfile
import time

LEARNED_FILENAME = 'arcrunner_job_estimate.json'

# Fixed overheads (seconds)
ARC_ESTABLISH_SEC = 0.4        # torch on -> arc OK (only when TORCH ON ENABLE is on)
MIN_PROBE_DOWN_MM = 2.0        # never assume a zero-length probe
DEFAULT_THICKNESS_MM = 3.0     # used only if the material name has no thickness
LEARN_ALPHA = 0.35             # smoothing of the learned per-cut overhead factor
LEARN_MIN, LEARN_MAX = 0.25, 4.0

# plasmac state-out values (src/hal/components/plasmac.comp)
ST_IDLE = 0
ST_PROBE_HEIGHT = 1
ST_PROBE_UP = 3
ST_PIERCE_HEIGHT = 5
ST_CUT_MODE_01 = 11
ST_CUT_MODE_2 = 12
ST_PAUSE_AT_END = 13
ST_SAFE_HEIGHT = 14
ST_MAX_HEIGHT = 15
ST_END_CUT = 16
ST_END_JOB = 17


def format_ms(seconds):
    s = max(0, int(round(seconds)))
    if s >= 3600:
        return '{}:{:02d}:{:02d}'.format(s // 3600, (s % 3600) // 60, s % 60)
    return '{}:{:02d}'.format(s // 60, s % 60)


def trapezoid_sec(dist, vmax, accel):
    """Time for a point-to-point move of dist that starts and ends at rest."""
    dist = abs(dist)
    if dist <= 1e-9 or vmax <= 0:
        return 0.0
    if accel <= 0:
        return dist / vmax
    d_acc = vmax * vmax / accel          # distance to speed up and slow down
    if dist >= d_acc:
        return dist / vmax + vmax / accel
    return 2.0 * math.sqrt(dist / accel)


def material_thickness_mm(name):
    """Thickness from a material name such as '45A-STD | 1.5mm (16GA) Mild Steel'."""
    import re
    if not name:
        return None
    m = re.search(r'(\d+(?:\.\d+)?)\s*mm', str(name))
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    m = re.search(r'(\d+(?:\.\d+)?)\s*(?:"|in\b)', str(name))
    if m:
        try:
            return float(m.group(1)) * 25.4
        except ValueError:
            return None
    return None


def is_clear_program(path):
    if not path:
        return True
    base = os.path.basename(path).lower()
    if 'qtplasmac_program_clear' in base:
        return True
    try:
        if os.path.getsize(path) < 80:
            with open(path, 'r', errors='replace') as f:
                txt = f.read()
            body = [ln.strip().upper() for ln in txt.splitlines()
                    if ln.strip() and not ln.strip().startswith(';') and not ln.strip().startswith('(')]
            if all(b in ('M2', 'M02', 'M30') for b in body):
                return True
    except Exception:
        pass
    return False


def detect_lightburn(path, loaded_path=None):
    """LightBurn export, or the ArcRunner kerf filter output made from one."""
    for p in (path, loaded_path):
        if not p or not os.path.isfile(p):
            continue
        try:
            with open(p, 'r', errors='replace') as f:
                for _ in range(15):
                    ln = f.readline()
                    if not ln:
                        break
                    s = ln.strip().lstrip(';(').strip().lower()
                    if s.startswith('lightburn') or s.startswith('arcrunner kerf'):
                        return True
        except Exception:
            pass
    return False


def parse_program_timeline(path, ini_path, lightburn=False):
    """Interpret a program and return its motion timeline.

    Returns dict:
      'segments': list of dicts in execution order:
          kind 'rapid' | 'feed' | 'dwell'
          line, cut (index of the cut it belongs to or -1 when torch is off)
          xy_mm, z_mm, len3_mm
          feed_mm_min (feed moves; None = use material cut speed)
          explicit (True if the feed came from an explicit F in a non-LightBurn file)
      'cuts': list of dicts: index, start_line, end_line, first_seg, last_seg
      'last_line': last line number seen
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

    # Which source lines set an explicit F (modal), plus any temporary marking
    # material feed/delay from (o=0, ... fr=..., pd=...) or ;ArcRunner:phase=mark.
    explicit_lines = {}
    temp_mat_by_line = {}
    try:
        import re
        mode_explicit = False
        cur_temp_mat = None
        with open(path, 'r', errors='replace') as f:
            for i, ln in enumerate(f, 1):
                s = ln.strip()
                if s.lower().startswith('(o=0'):
                    m_fr = re.search(r'\bfr\s*=\s*([0-9]*\.?[0-9]+)', s, re.IGNORECASE)
                    m_pd = re.search(r'\bpd\s*=\s*([0-9]*\.?[0-9]+)', s, re.IGNORECASE)
                    cur_temp_mat = {
                        'feed_mm_min': float(m_fr.group(1)) if m_fr else None,
                        'pierce_delay': float(m_pd.group(1)) if m_pd else 0.0,
                    }
                elif s.lower().startswith(';arcrunner:phase=mark'):
                    m_sp = re.search(r'\bspeed\s*=\s*([0-9]*\.?[0-9]+)', s, re.IGNORECASE)
                    if m_sp:
                        cur_temp_mat = {
                            'feed_mm_min': float(m_sp.group(1)),
                            'pierce_delay': 0.0,
                        }
                code = re.sub(r'\([^)]*\)', '', ln)
                code = code.split(';')[0]
                up = code.upper().strip()
                if up.startswith('M190'):
                    m_p = re.search(r'P\s*(\d+)', up)
                    if m_p and int(m_p.group(1)) < 1000000:
                        cur_temp_mat = None
                elif re.match(r'^M0*65\b.*\bP0*2\b', up):
                    cur_temp_mat = None
                if cur_temp_mat is not None:
                    temp_mat_by_line[i] = cur_temp_mat
                if 'CUT-FEED-RATE' in up:
                    mode_explicit = False
                else:
                    m = re.search(r'F\s*([0-9]*\.?[0-9]+)', up)
                    if m:
                        mode_explicit = True
                explicit_lines[i] = mode_explicit and not lightburn
    except Exception:
        explicit_lines = {}
        temp_mat_by_line = {}

    class _NullProgress:
        def update(self, *a):
            pass

        def nextphase(self, *a):
            pass

    class _Canon(glcanon.GLCanon, interpret.StatMixin):
        def __init__(self, stat):
            glcanon.GLCanon.__init__(self, {}, 'xyz')
            interpret.StatMixin.__init__(self, stat, 0)
            self.progress = _NullProgress()
            self.segments = []
            self.cuts = []
            self._torch = False
            self._lineno = 0
            self._last_line = 0

        def _cut_index(self):
            return len(self.cuts) - 1 if (self._torch and self.cuts) else -1

        def next_line(self, state):
            glcanon.GLCanon.next_line(self, state)
            self._lineno = int(getattr(state, 'sequence_number', 0) or 0)
            self._last_line = max(self._last_line, self._lineno)
            torch_now = state.spindle in (3, 4)
            if torch_now and not self._torch:
                self.cuts.append({
                    'index': len(self.cuts),
                    'start_line': self._lineno,
                    'end_line': self._lineno,
                    'first_seg': len(self.segments),
                    'last_seg': len(self.segments) - 1,
                })
            elif not torch_now and self._torch and self.cuts:
                self.cuts[-1]['end_line'] = max(self.cuts[-1]['end_line'], self._lineno)
            self._torch = torch_now

        def _add_move(self, kind, start, end, feed_mm_min=None):
            dx = (end[0] - start[0]) * 25.4
            dy = (end[1] - start[1]) * 25.4
            dz = (end[2] - start[2]) * 25.4
            xy = math.hypot(dx, dy)
            l3 = math.sqrt(dx * dx + dy * dy + dz * dz)
            if l3 <= 1e-6:
                return
            ci = self._cut_index()
            seg = {
                'kind': kind,
                'line': self._lineno,
                'cut': ci,
                'xy_mm': xy,
                'z_mm': abs(dz),
                'len3_mm': l3,
                'feed_mm_min': feed_mm_min,
                'temp_feed_mm_min': (temp_mat_by_line.get(self._lineno) or {}).get('feed_mm_min'),
                'explicit': bool(explicit_lines.get(self._lineno, False)),
            }
            self.segments.append(seg)
            if ci >= 0:
                self.cuts[ci]['last_seg'] = len(self.segments) - 1
                self.cuts[ci]['end_line'] = max(self.cuts[ci]['end_line'], self._lineno)

        def straight_feed(self, *args):
            start = tuple(self.lo)
            glcanon.GLCanon.straight_feed(self, *args)
            # GLCanon feedrate is inches per second
            feed = float(self.feedrate) * 25.4 * 60.0
            self._add_move('feed', start, tuple(self.lo), feed)

        def arc_feed(self, *args):
            before = len(self.arcfeed)
            glcanon.GLCanon.arc_feed(self, *args)
            feed = float(self.feedrate) * 25.4 * 60.0
            for _ln, s, e, _f, _t in self.arcfeed[before:]:
                self._add_move('feed', tuple(s), tuple(e), feed)

        def straight_traverse(self, *args):
            start = tuple(self.lo)
            glcanon.GLCanon.straight_traverse(self, *args)
            self._add_move('rapid', start, tuple(self.lo))

        def dwell(self, seconds):
            self.segments.append({
                'kind': 'dwell', 'line': self._lineno, 'cut': self._cut_index(),
                'xy_mm': 0.0, 'z_mm': 0.0, 'len3_mm': 0.0,
                'feed_mm_min': None, 'explicit': False, 'dwell': max(0.0, float(seconds)),
            })

    tmpdir = tempfile.mkdtemp(prefix='arcrunner_job_')
    old_ini = os.environ.get('INI_FILE_NAME')
    try:
        # Named parameters such as #<_ini[axis_z]max_limit> need the INI file.
        if ini_path and os.path.isfile(ini_path):
            os.environ['INI_FILE_NAME'] = ini_path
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

        canon = _Canon(stat)
        canon.parameter_file = tmp_param
        unitcode = 'G%d' % (20 + (stat.linear_units == 1))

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
                parse_path = os.path.join(tmpdir, 'job_parse.ngc')
                with open(parse_path, 'w') as pf:
                    pf.writelines(out)
        except Exception:
            parse_path = path

        result, _seq = gcode.parse(parse_path, canon, unitcode, '')
        if result > gcode.MIN_ERROR:
            return None
        if canon._torch and canon.cuts:
            canon.cuts[-1]['end_line'] = max(canon.cuts[-1]['end_line'], canon._last_line)
        return {
            'segments': canon.segments,
            'cuts': canon.cuts,
            'last_line': canon._last_line,
        }
    except Exception:
        return None
    finally:
        if old_ini is None:
            os.environ.pop('INI_FILE_NAME', None)
        else:
            os.environ['INI_FILE_NAME'] = old_ini
        shutil.rmtree(tmpdir, ignore_errors=True)


class JobEstimateController:
    """QtPlasmaC screen integration for the ArcRunner job time estimate."""

    def __init__(self, handler, hal_mod, status_obj, linuxcnc_mod):
        self.h = handler
        self.hal = hal_mod
        self.status = status_obj
        self.linuxcnc = linuxcnc_mod

        self.cfg_dir = getattr(handler.PATHS, 'CONFIGPATH', '') or '.'
        self.ini_path = getattr(handler.PATHS, 'INI', None) or os.environ.get('INI_FILE_NAME')
        self.learned_path = os.path.join(self.cfg_dir, LEARNED_FILENAME)
        self._limits = self._read_limits()

        self._learned = self._load_learned()

        # Program cache
        self._file_key = None
        self._timeline = None
        self._lightburn = False
        self._loaded_path = ''

        # Job tracking
        self._job_seen = False        # a run happened since the program was loaded
        self._job_done = False
        self._last_state = ST_IDLE
        self._phase = None            # 'start' | 'end' | None
        self._phase_t0 = None
        self._phase_paused = False
        self._phase_cut = -1
        self._start_samples = []
        self._end_samples = []
        self._job_factor_start = None
        self._job_factor_end = None
        self._cuts_started = 0
        self._last_pierce = 0
        self._progress_floor = 0.0
        self._finished_elapsed = None
        self._finished_ovr = None     # (feed, rapid) override when the job ended
        self._finished_released = False

        # UI
        self._ui_ready = False
        self._container = None
        self._label = None
        self._bar = None
        self._bar_fill = None
        self._sep = None
        self._last_text = None
        self._last_ovr = None
        self._last_bar = -1
        self._visible = None

    # ------------------------------------------------------------ helpers
    def _pin(self, name, default=0.0):
        try:
            return self.hal.get_value(name)
        except Exception:
            return default

    def _read_limits(self):
        lim = {
            'xy_vel': 250.0, 'xy_acc': 2500.0,
            'z_vel': 60.0, 'z_acc': 600.0,
            'z_max': 100.0,
        }
        try:
            import linuxcnc
            ini = linuxcnc.ini(self.ini_path) if self.ini_path else None
            if ini:
                def f(sec, key, d):
                    try:
                        v = ini.find(sec, key)
                        return float(v) if v is not None else d
                    except Exception:
                        return d
                jv = [f('JOINT_{}'.format(i), 'MAX_VELOCITY', 250.0) for i in (0, 1)]
                ja = [f('JOINT_{}'.format(i), 'MAX_ACCELERATION', 2500.0) for i in (0, 1)]
                traj = f('TRAJ', 'MAX_LINEAR_VELOCITY', 350.0)
                lim['xy_vel'] = max(1.0, min(min(jv), traj))
                lim['xy_acc'] = max(1.0, min(ja))
                lim['z_vel'] = max(1.0, f('JOINT_3', 'MAX_VELOCITY', 60.0))
                lim['z_acc'] = max(1.0, f('JOINT_3', 'MAX_ACCELERATION', 600.0))
                lim['z_max'] = f('AXIS_Z', 'MAX_LIMIT', 100.0)
        except Exception:
            pass
        return lim

    def _load_learned(self):
        try:
            with open(self.learned_path, 'r') as f:
                d = json.load(f)
            out = {}
            for k in ('start_factor', 'end_factor'):
                v = float(d.get(k, 1.0))
                if LEARN_MIN <= v <= LEARN_MAX:
                    out[k] = v
            return out
        except Exception:
            return {}

    def _save_learned(self):
        try:
            d = dict(self._learned)
            d['version'] = 1
            d['saved_at'] = time.time()
            fd, tmp = tempfile.mkstemp(prefix='.jobest_', suffix='.tmp', dir=self.cfg_dir)
            with os.fdopen(fd, 'w') as f:
                json.dump(d, f)
            os.replace(tmp, self.learned_path)
        except Exception:
            pass

    def _material_name(self):
        try:
            return self.h.w.material_selector.currentText() if hasattr(self.h.w, 'material_selector') else ''
        except Exception:
            return ''

    def _params(self):
        st = self.status.stat
        try:
            inch_prog = (st.program_units == 1)
        except Exception:
            inch_prog = False
        p = {}
        try:
            feed = float(self.h.w.cut_feed_rate.value())
            if inch_prog:
                feed *= 25.4
        except Exception:
            feed = float(self._pin('plasmac.cut-feed-rate', 1000.0) or 1000.0)
        p['cut_feed'] = feed if feed > 1.0 else 1000.0
        try:
            p['feed_ovr'] = float(st.feedrate or 1.0)
        except Exception:
            p['feed_ovr'] = 1.0
        try:
            p['rapid_ovr'] = float(st.rapidrate or 1.0)
        except Exception:
            p['rapid_ovr'] = 1.0
        p['feed_ovr'] = min(2.0, max(0.05, p['feed_ovr']))
        p['rapid_ovr'] = min(1.0, max(0.05, p['rapid_ovr']))

        def pin(name, d):
            try:
                return float(self._pin(name, d))
            except Exception:
                return d
        p['pierce_delay'] = max(0.0, pin('plasmac.pierce-delay', 0.0))
        p['puddle_delay'] = max(0.0, pin('plasmac.puddle-jump-delay', 0.0))
        p['pause_end'] = max(0.0, pin('plasmac.pause-at-end', 0.0))
        p['pierce_h'] = max(0.0, pin('plasmac.pierce-height', 3.8))
        p['cut_h'] = max(0.0, pin('plasmac.cut-height', 1.5))
        p['puddle_h_pct'] = pin('plasmac.puddle-jump-height', 0.0)
        p['probe_start'] = max(0.0, pin('plasmac.probe-start-height', 25.0))
        p['probe_feed'] = max(1.0, pin('plasmac.probe-feed-rate', 300.0))
        p['setup_feed'] = max(1.0, pin('plasmac.setup-feed-rate', 2880.0))
        p['safe_h'] = max(0.0, pin('plasmac.safe-height', 25.0))
        p['float_travel'] = max(0.0, pin('plasmac.float-switch-travel', 1.5))
        pfs = pin('plasmac.probe-final-speed', 1.0)
        pfs = 10.0 if pfs > 10 else (1.0 if pfs < 1 else pfs)
        p['probe_up_speed'] = pfs          # mm/s
        p['torch_enabled'] = bool(self._pin('plasmac.torch-enable', False))
        th = material_thickness_mm(self._material_name())
        p['thickness'] = th if th is not None else DEFAULT_THICKNESS_MM
        return p

    # ------------------------------------------------------------ overhead model
    def _model_start_overhead(self, p, first):
        """Seconds from M3 until cutting starts (probe, pierce, Z setup moves)."""
        setup = p['setup_feed'] / 60.0
        probe = min(p['probe_feed'], p['setup_feed']) / 60.0
        top = max(0.0, self._limits['z_max'] - 5.0)
        if first:
            to_probe_start = max(0.0, top - p['probe_start'])
        else:
            # after a cut Z waits at safe height above the material
            to_probe_start = max(0.0, p['safe_h'] + p['thickness'] - p['probe_start'])
        down = max(MIN_PROBE_DOWN_MM, p['probe_start'] - p['thickness'] + p['float_travel'])
        slow_up = p['float_travel'] / p['probe_up_speed'] if p['probe_up_speed'] > 0 else 0.0
        t = to_probe_start / setup + down / probe + slow_up
        t += p['pierce_h'] / setup                       # PROBE_UP -> pierce height
        if p['torch_enabled']:
            t += ARC_ESTABLISH_SEC
        t += p['pierce_delay']
        if p['puddle_delay'] > 0 or (p['puddle_h_pct'] not in (0.0, 100.0)):
            pct = 100.0 if p['puddle_h_pct'] == 0.0 else p['puddle_h_pct']
            t += p['puddle_delay'] + abs(p['pierce_h'] * pct / 100.0 - p['pierce_h']) / setup
            t += abs(p['pierce_h'] * pct / 100.0 - p['cut_h']) / setup
        else:
            t += abs(p['pierce_h'] - p['cut_h']) / setup
        return t

    def _model_end_overhead(self, p, last):
        setup = p['setup_feed'] / 60.0
        t = p['pause_end']
        if last or p['safe_h'] == 0.0:
            t += max(0.0, self._limits['z_max'] - 5.0 - p['thickness'] - p['cut_h']) / setup
        else:
            t += max(0.0, p['safe_h'] - p['cut_h']) / setup
        return t

    def _factors(self):
        fs = self._job_factor_start
        if fs is None:
            fs = self._learned.get('start_factor', 1.0)
        fe = self._job_factor_end
        if fe is None:
            fe = self._learned.get('end_factor', 1.0)
        return fs, fe

    # ------------------------------------------------------------ program
    def _refresh_program(self):
        try:
            path = self.status.stat.file or ''
        except Exception:
            path = ''
        if is_clear_program(path):
            if self._file_key is not None or self._loaded_path:
                self._reset_job()
            self._file_key = None
            self._timeline = None
            self._loaded_path = ''
            return False
        try:
            mtime = os.path.getmtime(path)
            size = os.path.getsize(path)
        except Exception:
            mtime, size = 0, 0
        key = (path, mtime, size)
        if key != self._file_key:
            self._file_key = key
            self._loaded_path = path
            self._lightburn = detect_lightburn(path)
            self._timeline = parse_program_timeline(path, self.ini_path, self._lightburn)
            self._reset_job()
        return True

    def _reset_job(self):
        self._job_seen = False
        self._job_done = False
        self._phase = None
        self._phase_t0 = None
        self._start_samples = []
        self._end_samples = []
        self._job_factor_start = None
        self._job_factor_end = None
        self._progress_floor = 0.0
        self._finished_elapsed = None
        self._finished_ovr = None
        self._finished_released = False
        self._last_pierce = 0

    # ------------------------------------------------------------ timing
    def _seg_time(self, seg, p):
        if seg['kind'] == 'dwell':
            return seg.get('dwell', 0.0)
        if seg['kind'] == 'rapid':
            ovr = p['rapid_ovr']
            if seg['xy_mm'] > 1e-6:
                scale = seg['len3_mm'] / seg['xy_mm']
                v = self._limits['xy_vel'] * ovr
                a = self._limits['xy_acc']
                if seg['z_mm'] > 1e-6:
                    v = min(v, self._limits['z_vel'] * ovr * scale)
                    a = min(a, self._limits['z_acc'] * scale)
                return trapezoid_sec(seg['len3_mm'], v, a)
            return trapezoid_sec(seg['z_mm'], self._limits['z_vel'] * ovr, self._limits['z_acc'])
        # feed move
        if seg.get('temp_feed_mm_min') and seg['temp_feed_mm_min'] > 0:
            feed = float(seg['temp_feed_mm_min'])
        elif seg['cut'] >= 0 and not seg['explicit']:
            feed = p['cut_feed']
        elif seg['feed_mm_min'] and seg['feed_mm_min'] > 0:
            feed = seg['feed_mm_min']
        else:
            feed = p['cut_feed']
        feed *= p['feed_ovr']
        return seg['len3_mm'] / feed * 60.0 if feed > 0 else 0.0

    def _cut_motion_time(self, times, cut):
        a = cut['first_seg']
        b = cut['last_seg']
        if b < a:
            return 0.0
        return sum(times[a:b + 1])

    def _simulate_duty(self, cut_arc_secs, gaps, now_wall):
        """Expected cooldown seconds before each cut in cut_arc_secs.

        cut_arc_secs: arc-on estimate for each upcoming cut
        gaps: seconds between the end of arc of cut i-1 and the start of arc of cut i
        """
        duty = getattr(self.h, 'arcrunnerDuty', None)
        if duty is None or not cut_arc_secs:
            return 0.0
        try:
            import duty_cycle as dc
            amps = duty._read_amps()
            frac = dc.duty_for_amps(amps)
            tracker = duty.tracker
            allowance = tracker.window_sec * frac
            if allowance >= tracker.window_sec - 0.01:
                return 0.0
            sim = dc.RollingWindowTracker(window_sec=tracker.window_sec)
            sim.intervals = [list(iv) for iv in tracker._all_intervals(now_wall, time.monotonic())]
            t = now_wall
            total = 0.0
            for i, arc in enumerate(cut_arc_secs):
                t += gaps[i]
                sim.prune(t)
                wait, _over = sim.cooldown_sec(allowance, arc, t, t)
                if wait > 0:
                    total += wait
                    t += wait
                    sim.prune(t)
                if arc > 0:
                    sim.intervals.append([t, t + arc])
                t += arc
            return total
        except Exception:
            return 0.0

    # ------------------------------------------------------------ learning
    def _track_states(self, state, paused, running_or_paused, p):
        now = time.monotonic()
        prev = self._last_state
        if state != prev:
            # start overhead begins when probing / pierce setup begins
            if prev in (ST_IDLE,) and state in (ST_PROBE_HEIGHT, ST_PIERCE_HEIGHT) and running_or_paused:
                self._phase = 'start'
                self._phase_t0 = now
                self._phase_paused = False
            elif self._phase == 'start' and state in (ST_CUT_MODE_01, ST_CUT_MODE_2):
                if self._phase_t0 is not None and not self._phase_paused and not paused:
                    self._record_sample('start', now - self._phase_t0, p)
                self._phase = None
                self._phase_t0 = None
            elif prev in (ST_CUT_MODE_01, ST_CUT_MODE_2) and state in (
                    ST_PAUSE_AT_END, ST_SAFE_HEIGHT, ST_MAX_HEIGHT):
                self._phase = 'end'
                self._phase_t0 = now
                self._phase_paused = False
            elif self._phase == 'end' and state in (ST_IDLE, ST_END_JOB):
                if self._phase_t0 is not None and not self._phase_paused and not paused:
                    self._record_sample('end', now - self._phase_t0, p)
                self._phase = None
                self._phase_t0 = None
            elif state in (ST_IDLE,) and self._phase is not None:
                self._phase = None
                self._phase_t0 = None
            self._last_state = state
        if paused and self._phase is not None:
            self._phase_paused = True

    def _record_sample(self, which, dur, p):
        if dur <= 0.2 or dur > 120.0:
            return
        n = len(self._timeline['cuts']) if self._timeline else 0
        if which == 'start':
            done = len(self._start_samples)
            model = self._model_start_overhead(p, first=(done == 0 and self._cuts_started <= 1))
            self._start_samples.append(dur)
            if model > 0.1:
                f = min(LEARN_MAX, max(LEARN_MIN, dur / model))
                old = self._job_factor_start
                self._job_factor_start = f if old is None else (old * 0.5 + f * 0.5)
        else:
            done = len(self._end_samples)
            model = self._model_end_overhead(p, last=(n > 0 and done >= n - 1))
            self._end_samples.append(dur)
            if model > 0.1:
                f = min(LEARN_MAX, max(LEARN_MIN, dur / model))
                old = self._job_factor_end
                self._job_factor_end = f if old is None else (old * 0.5 + f * 0.5)

    def _persist_learning(self):
        changed = False
        for which, attr in (('start', '_job_factor_start'), ('end', '_job_factor_end')):
            f = getattr(self, attr)
            if f is None:
                continue
            key = which + '_factor'
            old = self._learned.get(key)
            new = f if old is None else old + LEARN_ALPHA * (f - old)
            self._learned[key] = min(LEARN_MAX, max(LEARN_MIN, new))
            changed = True
        if changed:
            self._save_learned()
        self._job_factor_start = None
        self._job_factor_end = None

    # ------------------------------------------------------------ progress
    def _remaining(self, p, running, paused, state, now_wall):
        tl = self._timeline
        segs = tl['segments']
        cuts = tl['cuts']
        times = [self._seg_time(s, p) for s in segs]
        total_motion = sum(times)
        n = len(cuts)
        fs, fe = self._factors()

        try:
            st = self.status.stat
            cur_line = int(st.motion_line or 0)
            if cur_line <= 0:
                cur_line = int(st.current_line or 0)
        except Exception:
            cur_line = 0

        if not running or cur_line <= 0:
            done_motion = 0.0
            cuts_done_start = 0
            cuts_done_end = 0
            cur_cut = -1
            in_cut_motion = False
        else:
            done_motion = sum(t for s, t in zip(segs, times) if s['line'] < cur_line)
            # cuts whose M3 line is before the current line have started probing
            started = [c for c in cuts if c['start_line'] <= cur_line]
            ended = [c for c in cuts if c['end_line'] < cur_line]
            cuts_done_start = len(started)
            cuts_done_end = len(ended)
            cur_cut = len(started) - 1 if started and len(ended) < len(started) else -1
            in_cut_motion = cur_cut >= 0 and cuts[cur_cut]['start_line'] < cur_line

        # overheads
        start_over = []
        end_over = []
        for i in range(n):
            start_over.append(self._model_start_overhead(p, first=(i == 0)) * fs)
            end_over.append(self._model_end_overhead(p, last=(i == n - 1)) * fe)

        rem_start = sum(start_over[cuts_done_start:])
        rem_end = sum(end_over[cuts_done_end:])

        # current phase partial credit
        phase_elapsed = 0.0
        if self._phase is not None and self._phase_t0 is not None:
            phase_elapsed = max(0.0, time.monotonic() - self._phase_t0)
        if running and cur_cut >= 0 and not in_cut_motion and cuts_done_start > cuts_done_end:
            # probing / piercing for cur_cut: that start overhead is still ahead
            rem_start += start_over[cur_cut]
            if self._phase == 'start':
                rem_start -= min(phase_elapsed, start_over[cur_cut])
        if running and cuts_done_end > 0 and self._phase == 'end':
            last_end = cuts_done_end - 1
            rem_end += max(0.0, end_over[last_end] - phase_elapsed)

        rem_motion = max(0.0, total_motion - done_motion)

        # duty-cycle cooldowns for upcoming cuts (torch enabled only)
        cooldown = 0.0
        if p['torch_enabled'] and n > 0:
            upcoming = []
            gaps = []
            prev_end_t = 0.0
            # time from now until the arc of the next upcoming cut
            first_upcoming = cuts_done_start
            if running and cur_cut >= 0 and in_cut_motion:
                first_upcoming = cur_cut + 1
            elif running and cur_cut >= 0:
                first_upcoming = cur_cut
            if first_upcoming < n:
                # gap before first upcoming arc
                gap = 0.0
                if running and cur_cut >= 0 and in_cut_motion:
                    c = cuts[cur_cut]
                    gap += sum(t for s, t in zip(segs[c['first_seg']:c['last_seg'] + 1],
                                                 times[c['first_seg']:c['last_seg'] + 1])
                               if s['line'] >= cur_line)
                    gap += end_over[cur_cut]
                elif running and cur_cut >= 0:
                    if self._phase == 'start':
                        gap += max(0.0, start_over[cur_cut] - phase_elapsed)
                    else:
                        gap += start_over[cur_cut]
                else:
                    # rapids before the next cut
                    nxt = cuts[first_upcoming]
                    gap += sum(t for s, t in zip(segs, times)
                               if s['line'] >= cur_line and s['line'] < nxt['start_line'] and s['cut'] < 0)
                    gap += start_over[first_upcoming]
                if running and cur_cut >= 0 and in_cut_motion:
                    nxt = cuts[first_upcoming] if first_upcoming < n else None
                    if nxt is not None:
                        gap += sum(t for s, t in zip(segs, times)
                                   if s['cut'] < 0 and cuts[cur_cut]['end_line'] <= s['line'] < nxt['start_line'])
                        gap += start_over[first_upcoming]
                for i in range(first_upcoming, n):
                    arc = self._cut_motion_time(times, cuts[i]) + p['pierce_delay'] + p['puddle_delay'] + 1.0
                    if i == first_upcoming:
                        gaps.append(gap)
                    else:
                        g = end_over[i - 1] + start_over[i]
                        g += sum(t for s, t in zip(segs, times)
                                 if s['cut'] < 0 and cuts[i - 1]['end_line'] <= s['line'] < cuts[i]['start_line'])
                        gaps.append(g)
                    upcoming.append(arc)
                cooldown = self._simulate_duty(upcoming, gaps, now_wall)
                if bool(self._pin('arcrunner.duty-holding.out', False)):
                    pass

        remaining = rem_motion + rem_start + rem_end + cooldown
        done_est = (done_motion + sum(start_over[:cuts_done_start]) + sum(end_over[:cuts_done_end]))
        total_est = total_motion + sum(start_over) + sum(end_over)
        progress = done_est / total_est if total_est > 0 else 0.0
        return remaining, progress, cooldown

    @staticmethod
    def _ovr_suffix(p):
        # ' @150%' when the feed override is not 100%, else ''
        pct = int(round(p['feed_ovr'] * 100.0))
        return '' if pct == 100 else ' @{}%'.format(pct)

    def _finished_display_released(self, p):
        # True once the feed/rapid override has been changed since the job ended.
        # The finished readout (actual/actual) is kept until then; after an
        # override change the operator is looking at what the next run will take,
        # so the idle estimate (which follows the override) is shown instead.
        if self._finished_released:
            return True
        cur = (p['feed_ovr'], p['rapid_ovr'])
        if self._finished_ovr is None:
            self._finished_ovr = cur
            return False
        if abs(cur[0] - self._finished_ovr[0]) > 1e-6 or abs(cur[1] - self._finished_ovr[1]) > 1e-6:
            self._finished_released = True
            return True
        return False

    # ------------------------------------------------------------ UI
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
            container.setObjectName('arcrunner_job_widget')
            lay = QHBoxLayout(container)
            lay.setContentsMargins(6, 0, 6, 0)
            lay.setSpacing(6)
            lbl = QLabel('JOB 0:00/0:00', container)
            lbl.setObjectName('arcrunner_job_label')
            lbl.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            lbl.setStyleSheet(
                'font-family: "IBM Plex Mono"; font-size: 9.5pt; font-weight: 500; '
                'color: #5cff8d; background: transparent; padding: 1px 2px;')
            lay.addWidget(lbl)
            # Amber " @150%" tag, shown only while the feed override is not 100%.
            ovr = QLabel('', container)
            ovr.setObjectName('arcrunner_job_ovr_label')
            ovr.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            ovr.setStyleSheet(
                'font-family: "IBM Plex Mono"; font-size: 9.5pt; font-weight: 500; '
                'color: #FFB000; background: transparent; padding: 1px 0px;')
            ovr.setVisible(False)
            lay.addWidget(ovr)
            bar = QFrame(container)
            bar.setObjectName('arcrunner_job_bar')
            bar.setFixedSize(64, 10)
            bar.setStyleSheet(
                'background-color: #0b140d; border: 1px solid #2ee06b; border-radius: 2px;')
            fill = QFrame(bar)
            fill.setObjectName('arcrunner_job_bar_fill')
            fill.setGeometry(1, 1, 0, 8)
            fill.setStyleSheet('background-color: #00ff66; border: none;')
            lay.addWidget(bar)
            sep = QFrame(sb)
            sep.setObjectName('arcrunner_job_sep')
            sep.setFrameShape(QFrame.VLine)
            sep.setFrameShadow(QFrame.Sunken)

            # Right after the TIP readout; else after the duty-cycle readout; else index 1.
            lay_sb = sb.layout()

            def after(obj_name):
                target = sb.findChild(QWidget, obj_name)
                if target is None:
                    return None
                for i in range(lay_sb.count()):
                    item = lay_sb.itemAt(i)
                    wdg = item.widget() if item is not None else None
                    if wdg is not None and (wdg is target or wdg.isAncestorOf(target)):
                        return i + 1
                return None

            idx = after('arcrunner_tip_wear_label')
            if idx is None:
                idx = after('arcrunner_duty_widget')
            if idx is None:
                idx = 1
            sb.insertPermanentWidget(idx, sep)
            sb.insertPermanentWidget(idx + 1, container)
            self._container = container
            self._label = lbl
            self._ovr_label = ovr
            self._bar = bar
            self._bar_fill = fill
            self._sep = sep
            self._ui_ready = True
            return True
        except Exception:
            return False

    def _show(self, visible, text=None, frac=0.0, tooltip='', ovr_text=''):
        if not self._ensure_ui():
            return
        if visible != self._visible:
            for w in (self._container, self._sep):
                w.setVisible(bool(visible))
            self._visible = visible
        if not visible:
            return
        if text != self._last_text:
            self._label.setText(text)
            self._last_text = text
        if self._ovr_label is not None and (ovr_text or '') != self._last_ovr:
            self._ovr_label.setText(ovr_text or '')
            self._ovr_label.setVisible(bool(ovr_text))
            self._last_ovr = ovr_text or ''
        val = max(0, min(1000, int(round(frac * 1000))))
        if val != self._last_bar:
            self._bar_fill.setGeometry(1, 1, int(round(62 * val / 1000.0)), 8)
            self._last_bar = val
        if self._container.toolTip() != tooltip:
            self._container.setToolTip(tooltip)

    # ------------------------------------------------------------ tick
    def tick(self):
        """Called about every 100 ms from user_periodic.py."""
        try:
            self.status.stat.poll()
        except Exception:
            pass
        if not self._refresh_program():
            # Always visible: no program, or the program was cleared.
            self._show(True, 'JOB 0:00/0:00', 0.0, 'Job time: no program loaded.', '')
            return
        if self._timeline is None:
            self._show(True, 'JOB --:--', 0.0, 'Job time estimate: this program could not be parsed.', '')
            return

        p = self._params()
        running = bool(self._pin('halui.program.is-running', False))
        paused = bool(self._pin('halui.program.is-paused', False))
        state = int(self._pin('plasmac.state-out', 0) or 0)
        now_wall = time.time()

        if running or paused:
            if not self._job_seen:
                self._job_seen = True
                self._job_done = False
                self._finished_ovr = None
                self._finished_released = False
                self._progress_floor = 0.0
                self._start_samples = []
                self._end_samples = []
                self._job_factor_start = None
                self._job_factor_end = None
            elif self._job_done:
                # running the same program again: leave the finished readout
                self._job_done = False
                self._finished_ovr = None
                self._finished_released = False
                self._progress_floor = 0.0
            self._track_states(state, paused, True, p)
        else:
            self._last_state = state
            if self._job_seen and not self._job_done:
                self._job_done = True
                self._phase = None
                try:
                    self._finished_elapsed = float(self._pin('plasmac.run-time', 0.0) or 0.0)
                except Exception:
                    self._finished_elapsed = None
                self._persist_learning()

        ncuts = len(self._timeline['cuts'])
        fs, fe = self._factors()
        learned_note = ''
        if self._start_samples:
            learned_note = ' Probe/pierce timing learned from {} cut(s) in this job.'.format(len(self._start_samples))
        elif 'start_factor' in self._learned:
            learned_note = ' Probe/pierce timing uses the value learned from earlier jobs.'

        if self._job_seen and (running or paused):
            elapsed = float(self._pin('plasmac.run-time', 0.0) or 0.0)
            remaining, progress, cooldown = self._remaining(p, True, paused, state, now_wall)
            progress = max(progress, self._progress_floor)
            self._progress_floor = progress
            total = elapsed + remaining
            text = 'JOB {}/{}'.format(format_ms(elapsed), format_ms(total))
            tip = self._tooltip(p, ncuts, cooldown, paused, learned_note)
            self._show(True, text, progress, tip, self._ovr_suffix(p))
        elif (self._job_done and self._finished_elapsed is not None
              and not self._finished_display_released(p)):
            e = self._finished_elapsed
            text = 'JOB {}/{}'.format(format_ms(e), format_ms(e))
            self._show(True, text, 1.0,
                       'Last job finished in {} (including pauses).\n'
                       'Change the feed override to see the estimate for the next run.'.format(format_ms(e)))
        else:
            remaining, _progress, cooldown = self._remaining(p, False, False, state, now_wall)
            text = 'JOB 0:00/{}'.format(format_ms(remaining))
            tip = self._tooltip(p, ncuts, cooldown, False, learned_note)
            if self._job_done and self._finished_elapsed is not None:
                tip = ('Estimate for running this program again.\n'
                       'Last job finished in {} (including pauses).\n'.format(
                           format_ms(self._finished_elapsed)) + tip)
            self._show(True, text, 0.0, tip, self._ovr_suffix(p))

    def _tooltip(self, p, ncuts, cooldown, paused, learned_note):
        lines = [
            'Job time: elapsed / estimated total.',
            'Estimate includes {} cut(s): cutting at the material cut speed'.format(ncuts)
            + (' (explicit F in non-LightBurn files)' if not self._lightburn else '')
            + ', feed override {:.0f}%,'.format(p['feed_ovr'] * 100.0),
            'rapids between cuts, and per cut: probing, pierce delay, puddle jump,',
            'pause at end and Z setup moves.',
        ]
        if p['torch_enabled']:
            lines.append('Expected duty-cycle cooldowns: ~{}.'.format(format_ms(cooldown)))
        else:
            lines.append('TORCH ON ENABLE is off (dry run): no duty-cycle cooldowns.')
        if paused:
            lines.append('Paused: elapsed time includes the pause.')
        if learned_note:
            lines.append(learned_note.strip())
        return '\n'.join(lines)
