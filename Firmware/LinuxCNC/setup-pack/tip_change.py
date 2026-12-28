# tip_change.py - ArcRunner consumable tracking, setup checks & life-reset prompts (QtPlasmaC 2.9.10)
#
# Responsibilities:
#
#   1. Installed consumable tracking (persisted in [ARCRUNNER_TIP] prefs):
#      Tracks which Hypertherm Powermax 45XP mechanized consumable set is
#      installed: Standard 45A (220941 / 220817), FineCut (220930 / 220955 or
#      220948), or Marking / Dimpling (420415 / 420542). Asked whenever the
#      tip is changed (CHANGE TIP or CYCLE START -> YES) or when unknown.
#
#   2. Job-start setup & mismatch check (CYCLE START button, Ctrl+R, external
#      HAL ext_run / ext_run_pause):
#      Inspects the loaded program (M3 $2 dimples, M3 $0 cuts, optional
#      ;ArcRunner:phase= markers for future marking layers) and the selected
#      material (45A-STD, 40A-FINECUT, 45A-FINECUT and CUT_AMPS). Shows the
#      required consumable set with part numbers, 45XP Mode (Cut or
#      Gouge / Marking), and Amperage, and warns (without hard-locking) if the
#      wrong tip is installed. Asks "Was the tip changed before this job?"
#      (YES resets totals & asks which set; NO keeps totals & starts; CANCEL
#      aborts). Skipped on dry runs (TORCH ON ENABLE off), run-from-line, and
#      CYCLE RESUME.
#
#   3. Dimpling spotting parameters (Hypertherm 45XP Air Dimpling chart):
#      Mild steel & stainless: 6.4 mm, 50 ms, 10 A.
#      Aluminum: 3.2 mm, 150 ms, 10 A.
#      Automatically sets plasmac spotting_time and pierce_height for the
#      spotting phase without altering materials_box, and restores the cutting
#      pierce_height before cutting or when the job ends/aborts.
#
#   4. Phase-transition pause (e.g. dimpling -> cutting, or future marking ->
#      cutting):
#      When the program pauses at M0 between phases, opens a modal dialog
#      showing the next phase's consumables (with part numbers), 45XP Mode,
#      and Amperage. Never moves the machine automatically. Includes a clearly
#      labelled CHANGE TIP button that moves the torch via QtPlasmaC's
#      change-consumables (X100 Y100 F3000), asks which set was installed when
#      the torch returns, and resumes only when the operator taps CONTINUE.
#
#   5. Consumable-life totals, mid-job baseline correction, and wear warning
#      (amber status-bar "TIP used/limit" readout + dialog warning).
#
# Loaded by qtplasmac_custom.py; user_periodic.py calls tick() about every 100 ms.
# No system .ui or handler file is modified.

import os
import re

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

# Prefs keys in [ARCRUNNER_TIP]
PREF_WEAR_TORCH_HOURS = 'Wear limit torch hours'
PREF_WEAR_PIERCE_LIMIT = 'Wear limit pierce count'
PREF_INSTALLED_SET = 'Installed consumable set'

# key -> (prefs name, HAL pin, statsSaved key, kind)
CONSUMABLE_STATS = (
    ('pierce', 'Pierce count', 'plasmac.pierce-count', 'pierce', 'int'),
    ('torch', 'Torch on time', 'plasmac.torch-time', 'torch', 'time'),
    ('cut', 'Cut time', 'plasmac.cut-time', 'cut', 'time'),
    ('length', 'Cut length', 'plasmac.cut-length', 'length', 'length'),
)

# ============================================================================
# HYPERTHERM POWERMAX 45XP MECHANIZED CONSUMABLE SETS (Manual 809240)
# ============================================================================
CONSUMABLE_SET_ORDER = ('std_45a', 'finecut', 'marking')

CONSUMABLE_SETS = {
    'std_45a': {
        'id': 'std_45a',
        'name': 'Standard 45A',
        'nozzle': '220941',
        'shield': '220817',
        'cap': '220854',
        'cap_ohmic': '220953',
        'electrode': '220842',
        'swirl': '220857',
        'parts_line1': 'Nozzle 220941  |  Shield 220817',
        'parts_line2': 'Cap 220854 (ohmic 220953)  |  Electrode 220842  |  Swirl 220857',
    },
    'finecut': {
        'id': 'finecut',
        'name': 'FineCut',
        'nozzle': '220930',
        'shield': '220955 / 220948',
        'cap': '220854',
        'cap_ohmic': '220953',
        'electrode': '220842',
        'swirl': '220947',
        'parts_line1': 'Nozzle 220930  |  Deflector 220955 or Shield 220948',
        'parts_line2': 'Cap 220854 (ohmic 220953)  |  Electrode 220842  |  Swirl 220947',
    },
    'marking': {
        'id': 'marking',
        'name': 'Marking / Dimpling',
        'nozzle': '420415',
        'shield': '420542',
        'cap': '220854',
        'cap_ohmic': '220953',
        'electrode': '220842',
        'swirl': '220857',
        'parts_line1': 'Nozzle 420415  |  Shield 420542',
        'parts_line2': 'Cap 220854 (ohmic 220953)  |  Electrode 220842  |  Swirl 220857',
    },
}

_RE_PARENS_COMMENT = re.compile(r'\([^)]*\)')
_RE_M3_SPOT = re.compile(r'(?<![A-Z0-9])M0*3\b[^;]*\$\s*2\b', re.IGNORECASE)
_RE_M3_CUT = re.compile(r'(?<![A-Z0-9])M0*3\b(?![^;]*\$\s*[12]\b)', re.IGNORECASE)
_RE_M5 = re.compile(r'(?<![A-Z0-9])M0*5\b', re.IGNORECASE)
_RE_M0 = re.compile(r'(?<![A-Z0-9])M0*0\b', re.IGNORECASE)
_RE_PHASE_MARKER = re.compile(r'^;\s*ArcRunner:phase=([a-z0-9_]+)(.*)$', re.IGNORECASE)
_RE_PAUSE_MARKER = re.compile(r'^;\s*ArcRunner:consumable-pause\b(.*)$', re.IGNORECASE)
_RE_KV = re.compile(r'([a-z_]+)=([^\s]+)', re.IGNORECASE)


def material_metal(material_name):
    """Classify selected material as 'aluminum', 'stainless', or 'mild_steel'."""
    u = (material_name or '').upper()
    if 'ALUMINUM' in u or 'ALUMINIUM' in u:
        return 'aluminum'
    if 'STAINLESS' in u:
        return 'stainless'
    return 'mild_steel'


def required_cutting_set(material_name):
    """Derive cutting consumable set ('finecut' or 'std_45a') from material name."""
    u = (material_name or '').upper()
    if 'FINECUT' in u or 'FINE CUT' in u:
        return 'finecut'
    return 'std_45a'


def dimple_settings_for_material(material_name):
    """Hypertherm 45XP Air Dimpling chart: (pierce_height_mm, spotting_time_ms, amps)."""
    if material_metal(material_name) == 'aluminum':
        return (3.2, 150.0, 10)
    # Mild steel and stainless steel: 6.4 mm (0.25 in), 50 ms (0.05 s), 10 A.
    return (6.4, 50.0, 10)


def parse_cut_amps(material_name='', widget_amps=None):
    """Return integer cutting amperage from CUT_AMPS widget or material name."""
    try:
        if widget_amps is not None:
            v = int(round(float(widget_amps)))
            if v > 0:
                return v
    except Exception:
        pass
    m = re.search(r'\b(\d+)\s*A\b', str(material_name or ''), re.IGNORECASE)
    if m:
        try:
            v = int(m.group(1))
            if v > 0:
                return v
        except Exception:
            pass
    return 45


def consumable_set_info(set_id):
    return CONSUMABLE_SETS.get(set_id)


def _strip_gcode_code(line):
    """Strip ';' and '(...)' comments and return uppercase G-code text."""
    s = line.split(';', 1)[0]
    s = _RE_PARENS_COMMENT.sub('', s)
    return s.strip().upper()


def _make_cut_phase(material_name='', cut_amps=None, count=0, first_line=0, last_line=0):
    return {
        'kind': 'cut',
        'label': 'Cutting',
        'set_id': required_cutting_set(material_name),
        'mode': 'Cut',
        'amps': parse_cut_amps(material_name, cut_amps),
        'material_name': material_name or '',
        'count': count,
        'first_line': first_line,
        'last_line': last_line,
    }


def _make_dimple_phase(material_name='', count=0, first_line=0, last_line=0):
    h_mm, t_ms, amps = dimple_settings_for_material(material_name)
    return {
        'kind': 'dimple',
        'label': 'Dimpling ({} spot{})'.format(count, '' if count == 1 else 's') if count else 'Dimpling',
        'set_id': 'marking',
        'mode': 'Gouge / Marking',
        'amps': amps,
        'spot_height_mm': h_mm,
        'spot_time_ms': t_ms,
        'material_name': material_name or '',
        'count': count,
        'first_line': first_line,
        'last_line': last_line,
    }


def _make_mark_phase(material_name='', amps=None, count=0, first_line=0, last_line=0):
    if amps is None:
        amps = 11 if material_metal(material_name) == 'aluminum' else 10
    return {
        'kind': 'mark',
        'label': 'Marking',
        'set_id': 'marking',
        'mode': 'Gouge / Marking',
        'amps': int(amps),
        'material_name': material_name or '',
        'count': count,
        'first_line': first_line,
        'last_line': last_line,
    }


def analyze_program_phases(gcode_path, material_name='', cut_amps=None):
    """Inspect a G-code file and return ordered phases and consumable-change pauses.

    Detects dimples from M3 $2 commands and cuts from M3 $0 (or bare M3).
    Also recognizes optional ';ArcRunner:phase=mark [amps=11]' and
    ';ArcRunner:consumable-pause' markers so future marking layers reuse the
    exact same job-start recommendations and transition pause dialog.
    """
    dimple_lines = []
    cut_lines = []
    mark_lines = []
    m5_lines = []
    pause_candidates = []  # (line_no, explicit_marker_bool, after_phase_kind)

    explicit_pause_next = False
    active_marker_kind = None
    active_marker_amps = None
    last_phase_kind = None
    last_torch_end_by_kind = {}

    if gcode_path and os.path.isfile(gcode_path):
        try:
            with open(gcode_path, 'r', encoding='utf-8', errors='replace') as fh:
                for lineno, raw in enumerate(fh, 1):
                    s = raw.strip()
                    if not s:
                        continue
                    if s.startswith(';'):
                        mp = _RE_PHASE_MARKER.match(s)
                        if mp:
                            active_marker_kind = mp.group(1).lower()
                            kvs = dict((k.lower(), v) for k, v in _RE_KV.findall(mp.group(2) or ''))
                            if 'amps' in kvs:
                                try:
                                    active_marker_amps = int(round(float(kvs['amps'])))
                                except Exception:
                                    active_marker_amps = None
                            else:
                                active_marker_amps = None
                            continue
                        if _RE_PAUSE_MARKER.match(s):
                            explicit_pause_next = True
                            continue
                        continue

                    code = _strip_gcode_code(s)
                    if not code:
                        continue

                    if _RE_M3_SPOT.search(code):
                        dimple_lines.append(lineno)
                        last_phase_kind = 'dimple'
                        last_torch_end_by_kind['dimple'] = lineno
                        explicit_pause_next = False
                    elif _RE_M3_CUT.search(code):
                        if active_marker_kind == 'mark':
                            mark_lines.append(lineno)
                            last_phase_kind = 'mark'
                            last_torch_end_by_kind['mark'] = lineno
                        else:
                            cut_lines.append(lineno)
                            last_phase_kind = 'cut'
                            last_torch_end_by_kind['cut'] = lineno
                        explicit_pause_next = False
                    elif _RE_M5.search(code):
                        m5_lines.append(lineno)
                        if last_phase_kind:
                            last_torch_end_by_kind[last_phase_kind] = lineno
                    elif _RE_M0.search(code):
                        pause_candidates.append((lineno, explicit_pause_next, last_phase_kind))
                        explicit_pause_next = False
                        # A pause ends any preceding ;ArcRunner:phase= section unless re-declared.
                        active_marker_kind = None
                        active_marker_amps = None
        except Exception:
            pass

    phases = []
    if dimple_lines:
        phases.append(_make_dimple_phase(
            material_name=material_name,
            count=len(dimple_lines),
            first_line=dimple_lines[0],
            last_line=last_torch_end_by_kind.get('dimple', dimple_lines[-1]),
        ))
    if mark_lines:
        phases.append(_make_mark_phase(
            material_name=material_name,
            amps=active_marker_amps,
            count=len(mark_lines),
            first_line=mark_lines[0],
            last_line=last_torch_end_by_kind.get('mark', mark_lines[-1]),
        ))
    if cut_lines:
        phases.append(_make_cut_phase(
            material_name=material_name,
            cut_amps=cut_amps,
            count=len(cut_lines),
            first_line=cut_lines[0],
            last_line=last_torch_end_by_kind.get('cut', cut_lines[-1]),
        ))

    # Order phases by where they first appear in the program.
    phases.sort(key=lambda p: p['first_line'])

    # Pair M0 pauses that sit between consecutive phases requiring different setups.
    transitions = []
    for idx in range(len(phases) - 1):
        p_from = phases[idx]
        p_to = phases[idx + 1]
        if (p_from['set_id'] == p_to['set_id']
                and p_from['mode'] == p_to['mode']
                and p_from['amps'] == p_to['amps']):
            continue
        chosen_pause = None
        for p_line, is_explicit, _after in pause_candidates:
            if p_from['last_line'] <= p_line <= p_to['first_line']:
                if is_explicit or chosen_pause is None:
                    chosen_pause = p_line
                    if is_explicit:
                        break
        if chosen_pause is not None:
            transitions.append({
                'pause_line': chosen_pause,
                'prev_last_line': p_from['last_line'],
                'next_first_line': p_to['first_line'],
                'from_phase': p_from,
                'to_phase': p_to,
            })

    initial_phase = phases[0] if phases else _make_cut_phase(material_name=material_name, cut_amps=cut_amps)
    spotting = None
    if dimple_lines:
        h_mm, t_ms, d_amps = dimple_settings_for_material(material_name)
        spotting = {'height_mm': h_mm, 'time_ms': t_ms, 'amps': d_amps}

    return {
        'path': gcode_path or '',
        'has_dimples': bool(dimple_lines),
        'has_marks': bool(mark_lines),
        'has_cuts': bool(cut_lines),
        'dimple_count': len(dimple_lines),
        'mark_count': len(mark_lines),
        'cut_count': len(cut_lines),
        'phases': phases,
        'transitions': transitions,
        'initial_phase': initial_phase,
        'spotting': spotting,
    }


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
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_section {
    color: #9effbc;
    font-family: "Oxanium";
    font-size: 12pt;
    font-weight: 600;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_setup {
    color: #d8ffe4;
    background-color: #0b140d;
    border: 1px solid #2ee06b;
    border-radius: 4px;
    font-family: "IBM Plex Mono";
    font-size: 12pt;
    padding: 10px 14px;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_match {
    color: #5cff8d;
    background-color: #081a0e;
    border: 1px solid #2ee06b;
    border-radius: 4px;
    font-family: "IBM Plex Mono";
    font-size: 12pt;
    font-weight: 600;
    padding: 8px 14px;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_stats {
    color: #5cff8d;
    background-color: #0b140d;
    border: 1px solid #2ee06b;
    border-radius: 4px;
    font-family: "IBM Plex Mono";
    font-size: 12pt;
    padding: 8px 14px;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_wear {
    color: #ffb020;
    background-color: #1a1206;
    border: 2px solid #ffb020;
    border-radius: 4px;
    font-family: "IBM Plex Mono";
    font-size: 12pt;
    font-weight: 600;
    padding: 8px 14px;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_note {
    color: #a8e8bc;
    font-family: "IBM Plex Sans";
    font-size: 11pt;
}
QDialog#arcrunner_tip_dialog QPushButton {
    color: #5cff8d;
    background-color: #0b140d;
    border: 2px solid #5cff8d;
    border-radius: 6px;
    font-family: "IBM Plex Sans";
    font-size: 13pt;
    font-weight: 600;
    min-width: 170px;
    min-height: 54px;
    padding: 6px 14px;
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
QDialog#arcrunner_tip_dialog QPushButton:disabled {
    color: #3d634a;
    background-color: #080f0a;
    border: 2px solid #264230;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_choice {
    text-align: left;
    font-family: "IBM Plex Mono";
    font-size: 11.5pt;
    min-width: 740px;
    min-height: 76px;
    padding: 10px 18px;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_choice:checked {
    color: #050906;
    background-color: #5cff8d;
    border: 2px solid #b9ffd6;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion {
    color: #ffd070;
    background-color: #1f1606;
    border: 2px solid #ffb020;
    min-height: 60px;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:disabled {
    color: #6b5426;
    background-color: #0d0a04;
    border: 2px solid #4a3815;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:hover {
    color: #ffe3a3;
    background-color: #2e2009;
    border: 2px solid #ffc95c;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:focus,
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:pressed {
    color: #050906;
    background-color: #ffb020;
    border: 2px solid #ffe3a3;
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


def _format_phase_setup_text(phase, next_phase=None):
    """Build monospace setup block text for a phase (consumables, mode, amps)."""
    cs = consumable_set_info(phase['set_id']) or CONSUMABLE_SETS['std_45a']
    lines = [
        'Phase:        {}'.format(phase['label']),
        'Consumables:  {}'.format(cs['name']),
        '              {}'.format(cs['parts_line1']),
        '              {}'.format(cs['parts_line2']),
        '45XP Mode:    {}'.format(phase['mode']),
        '45XP Amps:    {} A'.format(phase['amps']),
    ]
    if phase.get('kind') == 'dimple' and phase.get('spot_height_mm') is not None:
        lines.append('Spotting:     {:.1f} mm height, {:.0f} ms burst (auto-set)'.format(
            phase['spot_height_mm'], phase['spot_time_ms']))
    elif phase.get('material_name'):
        lines.append('Material:     {}'.format(phase['material_name']))
    if next_phase is not None:
        ncs = consumable_set_info(next_phase['set_id']) or CONSUMABLE_SETS['std_45a']
        lines.append('After this:   Program pauses to switch to {} ({}, {} A)'.format(
            ncs['name'], next_phase['mode'], next_phase['amps']))
    return '\n'.join(lines)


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

        # Spotting pierce-height save/restore state
        self._saved_pierce_height = None
        self._saved_material_index = None

        # Active multi-phase program & transition pause tracking
        self._active_program_info = None
        self._handled_transitions = set()
        self._transition_return_pending = None
        self._current_transition = None
        self._job_seen_running = False
        self._job_start_wait = 0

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

    def _selected_material_name(self):
        try:
            txt = str(self.h.w.materials_box.currentText() or '').strip()
            if ': ' in txt:
                return txt.split(': ', 1)[1].strip()
            if txt:
                return txt
        except Exception:
            pass
        return str(getattr(self.h, 'materialName', '') or '').strip()

    def _selected_cut_amps(self):
        try:
            return self.h.w.cut_amps.value()
        except Exception:
            return None

    def _loaded_program_path(self):
        try:
            st = self.status.stat
            st.poll()
            if st.file:
                return str(st.file)
        except Exception:
            pass
        return str(getattr(self.h, 'lastLoadedProgram', '') or '')

    def _current_program_info(self):
        return analyze_program_phases(
            self._loaded_program_path(),
            material_name=self._selected_material_name(),
            cut_amps=self._selected_cut_amps(),
        )

    def _cc_location_text(self):
        """Readable tip-change coordinates from ccParm (e.g. 'X100 Y100')."""
        parm = str(getattr(self.h, 'ccParm', '') or '').lower()
        parts = []
        for axis in ('x', 'y'):
            m = re.search(axis + r'([-+]?\d+(?:\.\d+)?)', parm)
            if m:
                parts.append('{}{}'.format(axis.upper(), m.group(1)))
        return ' '.join(parts) if parts else 'tip-change position'

    def _can_change_consumables(self):
        try:
            if not getattr(self.h, 'ccButton', None):
                return False
            return bool(self._paused() and self._pin('plasmac.stop-type-out', 0))
        except Exception:
            return False

    # ------------------------------------------------- installed consumable set
    def installed_set(self):
        """Return installed consumable set id ('std_45a'|'finecut'|'marking') or ''."""
        try:
            p = self._prefs()
            if p is not None and self._pref_has(p, PREF_INSTALLED_SET):
                val = str(p.getpref(PREF_INSTALLED_SET, '', str, PREFS_SECTION) or '').strip()
                if val in CONSUMABLE_SETS:
                    return val
        except Exception:
            pass
        return ''

    def set_installed_set(self, set_id, reason=''):
        if set_id not in CONSUMABLE_SETS:
            return
        try:
            p = self._prefs()
            if p is not None:
                p.putpref(PREF_INSTALLED_SET, set_id, str, PREFS_SECTION)
        except Exception:
            pass
        cs = CONSUMABLE_SETS[set_id]
        suffix = ' ({})'.format(reason) if reason else ''
        self._log('Installed consumables set to {} (nozzle {}){}'.format(
            cs['name'], cs['nozzle'], suffix))

    # --------------------------------------------- spotting height & time setup
    def _units_per_mm(self):
        try:
            if str(getattr(self.h, 'units', 'mm')).lower() in ('in', 'inch'):
                return 1.0 / 25.4
            u = float(getattr(self.h, 'unitsPerMm', 1.0) or 1.0)
            if u > 0:
                return u
        except Exception:
            pass
        return 1.0

    def _apply_spotting_settings(self, spotting):
        """Apply Hypertherm air-dimpling height & spotting time without altering materials_box."""
        if not spotting:
            return
        h = self.h
        try:
            ph_widget = h.w.pierce_height
            st_widget = h.w.spotting_time
        except Exception:
            return

        try:
            cur_ph = float(ph_widget.value())
        except Exception:
            cur_ph = None
        if self._saved_pierce_height is None and cur_ph is not None:
            self._saved_pierce_height = cur_ph
            try:
                self._saved_material_index = int(h.w.materials_box.currentIndex())
            except Exception:
                self._saved_material_index = None

        upm = self._units_per_mm()
        target_ph = float(spotting['height_mm']) * upm
        target_ms = float(spotting['time_ms'])

        try:
            max_ph = float(ph_widget.maximum())
            if max_ph > 0 and target_ph > max_ph:
                target_ph = max_ph
        except Exception:
            pass

        try:
            st_widget.setValue(target_ms)
        except Exception:
            pass
        try:
            ph_widget.setValue(target_ph)
        except Exception:
            pass

        unit_lbl = 'in' if upm < 0.5 else 'mm'
        prev_str = '{:.2f} {}'.format(self._saved_pierce_height, unit_lbl) if self._saved_pierce_height is not None else '?'
        self._log('Dimpling settings applied: pierce height {:.2f} {} (was {}), spotting time {:.0f} ms'.format(
            target_ph, unit_lbl, prev_str, target_ms))

    def _restore_pierce_height(self, reason=''):
        """Restore saved cutting pierce height if the operator did not switch materials."""
        if self._saved_pierce_height is None:
            return
        saved = self._saved_pierce_height
        saved_idx = self._saved_material_index
        self._saved_pierce_height = None
        self._saved_material_index = None

        try:
            cur_idx = int(self.h.w.materials_box.currentIndex())
            if saved_idx is not None and cur_idx != saved_idx:
                self._log('Skipped pierce-height restore (material selection changed)')
                return
        except Exception:
            pass

        try:
            self.h.w.pierce_height.setValue(saved)
            unit_lbl = 'in' if self._units_per_mm() < 0.5 else 'mm'
            suffix = ' ({})'.format(reason) if reason else ''
            self._log('Restored cutting pierce height to {:.2f} {}{}'.format(saved, unit_lbl, suffix))
        except Exception:
            pass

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
        if hours != hours or hours < 0:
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
            sep.setStyleSheet('QFrame#arcrunner_tip_wear_sep { color: #2a4a33; }')

            # Place right after duty-cycle widget if present, else permanent.
            dc = sb.findChild(QLabel, 'arcrunner_duty_label')
            if dc is not None:
                sb.addPermanentWidget(sep)
                sb.addPermanentWidget(lbl)
            else:
                sb.addPermanentWidget(sep)
                sb.addPermanentWidget(lbl)
            self._wear_label = lbl
            self._wear_ui_ready = True
            return True
        except Exception:
            return False

    def _update_wear(self):
        st = self.wear_status()
        text = self._wear_indicator_text(st)
        if not self._ensure_wear_ui():
            return
        lbl = self._wear_label
        if not text:
            lbl.hide()
            return
        lbl.show()
        if text != self._wear_last_text:
            lbl.setText(text)
            self._wear_last_text = text
        mode = 'warn' if st['over'] else 'ok'
        if mode != self._wear_last_mode:
            if mode == 'warn':
                lbl.setStyleSheet(
                    'QLabel#arcrunner_tip_wear_label { color: #ffb020; '
                    'font-family: "IBM Plex Mono"; font-weight: 600; padding: 0 6px; }')
            else:
                lbl.setStyleSheet(
                    'QLabel#arcrunner_tip_wear_label { color: #5cff8d; '
                    'font-family: "IBM Plex Mono"; padding: 0 6px; }')
            self._wear_last_mode = mode
        if st['over'] and not self._wear_tripped:
            self._wear_tripped = True
            self._log('Consumable wear limit reached ({})'.format(text))
        elif not st['over']:
            self._wear_tripped = False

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
                continue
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
    def _new_dialog(self, title):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QDialog, QLabel, QVBoxLayout

        parent = getattr(self.h, 'w', None)
        dlg = QDialog(parent)
        dlg.setObjectName('arcrunner_tip_dialog')
        dlg.setWindowTitle(title)
        dlg.setModal(True)
        dlg.setStyleSheet(DIALOG_QSS)
        dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(10)

        t = QLabel(title, dlg)
        t.setObjectName('arcrunner_tip_title')
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        return dlg, lay

    def _add_mismatch_or_match_banner(self, lay, dlg, required_set_id, installed_id):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel

        req = consumable_set_info(required_set_id) or CONSUMABLE_SETS['std_45a']
        inst = consumable_set_info(installed_id)
        if inst is None:
            w = QLabel(
                'WARNING: Installed consumable set is unknown.\n'
                'Required: {} (Nozzle {})'.format(req['name'], req['nozzle']),
                dlg)
            w.setObjectName('arcrunner_tip_wear')
            w.setAlignment(Qt.AlignCenter)
            w.setWordWrap(True)
            lay.addWidget(w)
            return False
        if installed_id != required_set_id:
            w = QLabel(
                'WARNING: WRONG TIP INSTALLED!\n'
                'Installed: {} (Nozzle {})\n'
                'Required:  {} (Nozzle {})'.format(
                    inst['name'], inst['nozzle'], req['name'], req['nozzle']),
                dlg)
            w.setObjectName('arcrunner_tip_wear')
            w.setAlignment(Qt.AlignCenter)
            w.setWordWrap(True)
            lay.addWidget(w)
            return False
        ok = QLabel(
            'Installed: {} (Nozzle {}) — matches job'.format(inst['name'], inst['nozzle']),
            dlg)
        ok.setObjectName('arcrunner_tip_match')
        ok.setAlignment(Qt.AlignCenter)
        lay.addWidget(ok)
        return True

    def _add_wear_and_stats(self, lay, dlg):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel

        try:
            wear_lines = self.wear_warning_lines()
        except Exception:
            wear_lines = []
        if wear_lines:
            wl = QLabel('\n'.join(wear_lines), dlg)
            wl.setObjectName('arcrunner_tip_wear')
            wl.setAlignment(Qt.AlignCenter)
            wl.setWordWrap(True)
            lay.addWidget(wl)

        head = QLabel('Current consumable totals', dlg)
        head.setAlignment(Qt.AlignCenter)
        lines = self.totals_lines()
        stats = QLabel('\n'.join('{:<15}{:>12}'.format(n, v) for n, v in lines), dlg)
        stats.setObjectName('arcrunner_tip_stats')
        lay.addWidget(head)
        lay.addWidget(stats)

    def _ask_consumable_set(self, title, prompt, recommended_id=None, current_id=None, allow_cancel=True):
        """Modal touch picker for the 3 Hypertherm 45XP mechanized consumable sets."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel, QPushButton, QHBoxLayout

        dlg, lay = self._new_dialog(title)

        q = QLabel(prompt, dlg)
        q.setAlignment(Qt.AlignCenter)
        q.setWordWrap(True)
        lay.addWidget(q)

        result = {'value': None}
        focus_btn = None
        for sid in CONSUMABLE_SET_ORDER:
            cs = CONSUMABLE_SETS[sid]
            tags = []
            if sid == recommended_id:
                tags.append('RECOMMENDED')
            if sid == current_id:
                tags.append('CURRENT')
            tag_str = '   [{}]'.format(' / '.join(tags)) if tags else ''
            text = '{}{}\n{}\n{}'.format(
                cs['name'], tag_str, cs['parts_line1'], cs['parts_line2'])
            b = QPushButton(text, dlg)
            b.setObjectName('arcrunner_tip_choice')
            b.setAutoDefault(False)
            b.setDefault(False)
            def _pick(_checked=False, v=sid):
                result['value'] = v
                dlg.accept()
            b.clicked.connect(_pick)
            lay.addWidget(b)
            if sid == recommended_id or (focus_btn is None and sid == current_id):
                focus_btn = b

        if allow_cancel:
            row = QHBoxLayout()
            row.addStretch(1)
            cbtn = QPushButton('CANCEL', dlg)
            cbtn.setAutoDefault(False)
            cbtn.setDefault(False)
            def _cancel(_checked=False):
                result['value'] = None
                dlg.reject()
            cbtn.clicked.connect(_cancel)
            row.addWidget(cbtn)
            row.addStretch(1)
            lay.addLayout(row)

        if focus_btn is not None:
            focus_btn.setFocus(Qt.OtherFocusReason)

        self._dialog_open = True
        try:
            dlg.exec_()
        finally:
            self._dialog_open = False
        return result['value']

    def _ask_cycle_start(self, prog_info):
        """Show CYCLE START dialog with job setup, mismatch warning, wear warning, and tip-changed prompt."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel, QPushButton, QHBoxLayout

        phase = prog_info['initial_phase']
        next_phase = prog_info['phases'][1] if len(prog_info['phases']) > 1 else None
        installed = self.installed_set()

        dlg, lay = self._new_dialog('CYCLE START')

        sec = QLabel('JOB SETUP (POWERMAX 45XP)', dlg)
        sec.setObjectName('arcrunner_tip_section')
        sec.setAlignment(Qt.AlignCenter)
        lay.addWidget(sec)

        setup_lbl = QLabel(_format_phase_setup_text(phase, next_phase=next_phase), dlg)
        setup_lbl.setObjectName('arcrunner_tip_setup')
        lay.addWidget(setup_lbl)

        self._add_mismatch_or_match_banner(lay, dlg, phase['set_id'], installed)
        self._add_wear_and_stats(lay, dlg)

        q = QLabel('Was the tip changed before this job?', dlg)
        q.setAlignment(Qt.AlignCenter)
        q.setWordWrap(True)
        lay.addWidget(q)

        buttons = (('YES (CHANGED)', 'yes'), ('NO (KEEP TOTALS)', 'no'), ('CANCEL', 'cancel'))
        row = QHBoxLayout()
        row.addStretch(1)
        result = {'value': None}
        btns = []
        for label, value in buttons:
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

        # Default focus on NO (safe, keeps totals); Escape / close = CANCEL.
        btns[1].setDefault(True)
        btns[1].setFocus(Qt.OtherFocusReason)
        self._dialog_open = True
        try:
            dlg.exec_()
        finally:
            self._dialog_open = False
        return result['value'] if result['value'] is not None else 'cancel'

    def _ask_mismatch_confirm(self, required_set_id, installed_id):
        """Brief confirmation if operator picked a tip that still mismatches the job."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel, QPushButton, QHBoxLayout

        dlg, lay = self._new_dialog('WRONG TIP WARNING')
        self._add_mismatch_or_match_banner(lay, dlg, required_set_id, installed_id)

        q = QLabel('The installed consumable set does not match this job.\nStart anyway?', dlg)
        q.setAlignment(Qt.AlignCenter)
        q.setWordWrap(True)
        lay.addWidget(q)

        row = QHBoxLayout()
        row.addStretch(1)
        result = {'value': 'cancel'}
        b_go = QPushButton('START ANYWAY', dlg)
        b_cancel = QPushButton('CANCEL', dlg)
        b_go.setAutoDefault(False)
        b_cancel.setAutoDefault(False)
        def _go(_checked=False):
            result['value'] = 'start'
            dlg.accept()
        def _cancel(_checked=False):
            result['value'] = 'cancel'
            dlg.reject()
        b_go.clicked.connect(_go)
        b_cancel.clicked.connect(_cancel)
        row.addWidget(b_go)
        row.addWidget(b_cancel)
        row.addStretch(1)
        lay.addLayout(row)

        b_cancel.setDefault(True)
        b_cancel.setFocus(Qt.OtherFocusReason)
        self._dialog_open = True
        try:
            dlg.exec_()
        finally:
            self._dialog_open = False
        return result['value']

    def _ask_after_tip_change(self, recommended_id=None):
        """Single touch dialog after CHANGE TIP: select installed set + reset/keep totals."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QButtonGroup, QLabel, QPushButton, QHBoxLayout

        dlg, lay = self._new_dialog('TIP CHANGE')

        q = QLabel('The torch is back from the tip change.\nSelect the installed consumable set and choose whether to reset totals:', dlg)
        q.setAlignment(Qt.AlignCenter)
        q.setWordWrap(True)
        lay.addWidget(q)

        current_id = self.installed_set()
        # Nothing is preselected, so the operator has to say which set went in.
        selected = {'set_id': None}
        group = QButtonGroup(dlg)
        group.setExclusive(True)

        for sid in CONSUMABLE_SET_ORDER:
            cs = CONSUMABLE_SETS[sid]
            tags = []
            if sid == recommended_id:
                tags.append('RECOMMENDED')
            if sid == current_id:
                tags.append('PREVIOUS')
            tag_str = '   [{}]'.format(' / '.join(tags)) if tags else ''
            text = '{}{}\n{}\n{}'.format(
                cs['name'], tag_str, cs['parts_line1'], cs['parts_line2'])
            b = QPushButton(text, dlg)
            b.setObjectName('arcrunner_tip_choice')
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.NoFocus)
            b.setDefault(False)
            if sid == selected['set_id']:
                b.setChecked(True)
            group.addButton(b)
            def _toggled(checked, v=sid):
                if checked:
                    selected['set_id'] = v
                    _sync_action_buttons()
            b.toggled.connect(_toggled)
            lay.addWidget(b)

        self._add_wear_and_stats(lay, dlg)

        hint = QLabel('Tap the installed consumable set above to continue.', dlg)
        hint.setObjectName('arcrunner_tip_note')
        hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(hint)

        row = QHBoxLayout()
        row.addStretch(1)
        result = {'action': 'keep'}
        b_reset = QPushButton('RESET TOTALS', dlg)
        b_keep = QPushButton('KEEP TOTALS', dlg)
        b_reset.setAutoDefault(False)
        b_keep.setAutoDefault(False)
        def _reset(_checked=False):
            result['action'] = 'reset'
            dlg.accept()
        def _keep(_checked=False):
            result['action'] = 'keep'
            dlg.accept()
        b_reset.clicked.connect(_reset)
        b_keep.clicked.connect(_keep)
        row.addWidget(b_reset)
        row.addWidget(b_keep)
        row.addStretch(1)
        lay.addLayout(row)

        def _sync_action_buttons():
            has_set = selected['set_id'] in CONSUMABLE_SETS
            b_reset.setEnabled(has_set)
            b_keep.setEnabled(has_set)
            hint.setVisible(not has_set)

        _sync_action_buttons()
        b_keep.setDefault(True)
        if selected['set_id'] in CONSUMABLE_SETS:
            b_keep.setFocus(Qt.OtherFocusReason)

        self._dialog_open = True
        try:
            dlg.exec_()
        finally:
            self._dialog_open = False
        return selected['set_id'], result['action']

    def _ask_transition_dialog(self, tr):
        """Pause dialog between phases (e.g. dimpling -> cutting). Zero automatic motion."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel, QPushButton, QHBoxLayout

        from_phase = tr['from_phase']
        to_phase = tr['to_phase']
        to_title = 'SWITCH TO {} CONSUMABLES'.format(to_phase['label'].upper())
        dlg, lay = self._new_dialog(to_title)

        intro = QLabel(
            '{} complete. Machine is paused — no automatic motion.\n'
            'Before {}, set up the Powermax 45XP:'.format(
                from_phase['label'].split(' (', 1)[0],
                to_phase['label'].lower()),
            dlg)
        intro.setAlignment(Qt.AlignCenter)
        intro.setWordWrap(True)
        lay.addWidget(intro)

        setup_lbl = QLabel(_format_phase_setup_text(to_phase), dlg)
        setup_lbl.setObjectName('arcrunner_tip_setup')
        lay.addWidget(setup_lbl)

        installed = self.installed_set()
        self._add_mismatch_or_match_banner(lay, dlg, to_phase['set_id'], installed)

        loc = self._cc_location_text()
        note = QLabel(
            'Amber buttons move the machine. CHANGE TIP moves the torch to {}.\n'
            'CONTINUE resumes the program.'.format(loc),
            dlg)
        note.setObjectName('arcrunner_tip_note')
        note.setAlignment(Qt.AlignCenter)
        note.setWordWrap(True)
        lay.addWidget(note)

        result = {'value': 'stay_paused'}

        # Row 1: Tip-change actions
        row1 = QHBoxLayout()
        row1.addStretch(1)
        b_cc = QPushButton('CHANGE TIP\n(MOVES TORCH TO {})'.format(loc), dlg)
        b_cc.setObjectName('arcrunner_tip_motion')
        b_cc.setAutoDefault(False)
        b_cc.setDefault(False)
        b_cc.setEnabled(self._can_change_consumables())
        def _cc(_checked=False):
            result['value'] = 'change_tip'
            dlg.accept()
        b_cc.clicked.connect(_cc)
        row1.addWidget(b_cc)

        b_rec = QPushButton('TIP ALREADY\nCHANGED', dlg)
        b_rec.setMinimumHeight(60)
        b_rec.setAutoDefault(False)
        b_rec.setDefault(False)
        def _rec(_checked=False):
            result['value'] = 'already_changed'
            dlg.accept()
        b_rec.clicked.connect(_rec)
        row1.addWidget(b_rec)
        row1.addStretch(1)
        lay.addLayout(row1)

        # Row 2: Continue / Stay Paused
        row2 = QHBoxLayout()
        row2.addStretch(1)
        b_cont = QPushButton('CONTINUE TO {}\n(RESUMES PROGRAM)'.format(to_phase['label'].upper()), dlg)
        b_cont.setObjectName('arcrunner_tip_motion')
        b_cont.setAutoDefault(False)
        b_cont.setDefault(False)
        def _cont(_checked=False):
            result['value'] = 'continue'
            dlg.accept()
        b_cont.clicked.connect(_cont)
        row2.addWidget(b_cont)

        b_stay = QPushButton('STAY PAUSED', dlg)
        b_stay.setAutoDefault(False)
        b_stay.setDefault(False)
        def _stay(_checked=False):
            result['value'] = 'stay_paused'
            dlg.reject()
        b_stay.clicked.connect(_stay)
        row2.addWidget(b_stay)
        row2.addStretch(1)
        lay.addLayout(row2)

        # Default focus is always STAY PAUSED, which never moves the machine.
        b_stay.setDefault(True)
        b_stay.setFocus(Qt.OtherFocusReason)

        # plasmac may report its paused state a moment after the M0 pause.
        from PyQt5.QtCore import QTimer
        timer = QTimer(dlg)
        timer.timeout.connect(lambda: b_cc.setEnabled(self._can_change_consumables()))
        timer.start(200)

        self._dialog_open = True
        try:
            dlg.exec_()
        finally:
            timer.stop()
            self._dialog_open = False
        return result['value']

    def _show_transition_dialog(self, tr):
        """Drive the phase-transition pause loop until operator moves torch, resumes, or stays paused."""
        to_phase = tr['to_phase']
        self._current_transition = tr
        if to_phase.get('kind') != 'dimple':
            # Restore now so any later resume cuts at the material's pierce height.
            self._restore_pierce_height('dimpling finished')
        while True:
            choice = self._ask_transition_dialog(tr)
            if choice == 'change_tip':
                if self._can_change_consumables():
                    self._transition_return_pending = tr
                    self._log('Operator requested CHANGE TIP from phase-transition pause')
                    try:
                        self.h.change_consumables(1)
                    except Exception as e:
                        self._transition_return_pending = None
                        self._log('CHANGE TIP error: {}'.format(e))
                    return
                # Could not start consumable change; keep dialog open.
                continue
            if choice == 'already_changed':
                picked = self._ask_consumable_set(
                    'INSTALLED CONSUMABLES',
                    'Which consumable set is now installed in the torch?',
                    recommended_id=to_phase['set_id'],
                    current_id=self.installed_set(),
                    allow_cancel=True)
                if picked in CONSUMABLE_SETS:
                    self.set_installed_set(picked, 'phase transition')
                continue
            if choice == 'continue':
                if tr['from_phase'].get('kind') == 'dimple':
                    self._restore_pierce_height('dimpling -> cutting')
                self._log('Continuing program to {}'.format(to_phase['label']))
                if self._paused():
                    try:
                        self.action.PAUSE()
                    except Exception:
                        pass
                return
            # stay_paused
            self._log('Program left paused at phase transition ({} -> {})'.format(
                tr['from_phase']['kind'], to_phase['kind']))
            return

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

        prog_info = self._current_program_info() if idle else None

        if idle and not rfl_load and not rfl_restart and not dry:
            initial = prog_info['initial_phase']
            # If installed consumable set is unknown, ask before showing CYCLE START.
            if not self.installed_set():
                picked = self._ask_consumable_set(
                    'INSTALLED CONSUMABLES',
                    'Which consumable set is currently installed in the torch?',
                    recommended_id=initial['set_id'],
                    allow_cancel=True)
                if picked not in CONSUMABLE_SETS:
                    self._log('Cycle start cancelled (installed consumable set not selected)')
                    return None
                self.set_installed_set(picked, 'CYCLE START')

            while True:
                choice = self._ask_cycle_start(prog_info)
                if choice == 'cancel':
                    self._log('Cycle start cancelled at the tip-change prompt')
                    return None
                if choice == 'yes':
                    picked = self._ask_consumable_set(
                        'WHICH TIP WAS INSTALLED?',
                        'Select the consumable set you installed:',
                        recommended_id=initial['set_id'],
                        current_id=self.installed_set(),
                        allow_cancel=True)
                    if picked not in CONSUMABLE_SETS:
                        # Cancelled the picker -> return to CYCLE START dialog.
                        continue
                    self.set_installed_set(picked, 'CYCLE START')
                    self.reset_consumables('CYCLE START')
                    if picked != initial['set_id']:
                        if self._ask_mismatch_confirm(initial['set_id'], picked) != 'start':
                            self._log('Cycle start cancelled at wrong-tip warning')
                            return None
                    break
                # choice == 'no': warning (if any) was already shown and acknowledged.
                break

        # Prepare spotting settings & phase-transition tracking for this job run.
        if idle and prog_info is not None:
            self._active_program_info = prog_info
            self._handled_transitions = set()
            self._transition_return_pending = None
            self._current_transition = None
            self._job_seen_running = False
            self._job_start_wait = 0
            if prog_info.get('has_dimples') and prog_info.get('spotting'):
                self._apply_spotting_settings(prog_info['spotting'])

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
        try:
            self.hal.set_p('plasmac.consumable-change', '0')
        except Exception:
            pass
        self._resume_held = True
        self._log('Cycle resume held until the tip-change prompt is answered')

    def _ext_resume_check(self):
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

    def _check_transition_pause(self):
        """Detect when the program pauses at an M0 consumable-change transition."""
        info = self._active_program_info
        if not info or not info.get('transitions'):
            return
        if not self._paused() or self._dialog_open or self._changing() or self._cc_active or self._cc_prompt_pending:
            return
        try:
            st = self.status.stat
            st.poll()
            cur = int(getattr(st, 'current_line', 0) or 0)
            mot = int(getattr(st, 'motion_line', 0) or 0)
        except Exception:
            return
        for tr in info['transitions']:
            p_line = tr['pause_line']
            if p_line in self._handled_transitions:
                continue
            in_window = (
                (cur > 0 and tr['prev_last_line'] <= cur <= tr['next_first_line'])
                or (cur == p_line)
                or (mot > 0 and tr['prev_last_line'] - 6 <= mot < tr['next_first_line'] and cur >= p_line - 1)
            )
            if in_window:
                self._handled_transitions.add(p_line)
                self._show_transition_dialog(tr)
                return

    # ------------------------------------------------------------- periodic
    def tick(self):
        if not self._hooks_done:
            try:
                self._install_hooks()
            except Exception:
                return

        changing = self._changing()
        if changing and not self._cc_active:
            self._cc_active = True
            self._cc_prompt_pending = False
        elif not changing and self._cc_active:
            self._cc_active = False
            self._cc_prompt_pending = True

        self._ext_resume_check()

        if self._cc_prompt_pending and not self._dialog_open:
            if self._changing():
                return
            if not (self._paused() or self._idle()):
                try:
                    self.action.PAUSE()
                    self._resume_held = True
                except Exception:
                    pass
                return
            self._cc_prompt_pending = False
            self._after_tip_change()

        if self._active_program_info is not None and not self._idle():
            self._job_seen_running = True
        if self._current_transition is not None and not self._paused() and not self._changing():
            self._current_transition = None

        # Check for phase-transition M0 pause (e.g. dimpling -> cutting).
        self._check_transition_pause()

        # When back to idle, restore any dimple-overridden pierce height & clear job state.
        # Allow a short grace period while a just-started program is still starting.
        starting = False
        if self._active_program_info is not None and not self._job_seen_running and self._idle():
            self._job_start_wait += 1
            starting = self._job_start_wait <= 20
        if self._idle() and not self._dialog_open and not starting:
            self._current_transition = None
            if self._saved_pierce_height is not None:
                self._restore_pierce_height('job idle')
            if self._active_program_info is not None:
                self._active_program_info = None
                self._handled_transitions = set()
                self._transition_return_pending = None

        # Baseline left over after a job that did not save statistics (dry run).
        if self._baseline and self._idle() and not getattr(self.h, 'jobRunning', False):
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
        pending_tr = self._transition_return_pending or self._current_transition
        self._transition_return_pending = None

        rec_id = pending_tr['to_phase']['set_id'] if pending_tr else None
        picked_set, choice = self._ask_after_tip_change(recommended_id=rec_id)
        if picked_set in CONSUMABLE_SETS:
            self.set_installed_set(picked_set, 'CHANGE TIP')
        if choice == 'reset':
            self.reset_consumables('CHANGE TIP')
        else:
            self._log('Consumable life totals kept after tip change')

        # If this tip change was launched from a phase-transition pause, return to
        # the transition dialog instead of auto-resuming so the operator verifies
        # 45XP mode/amperage and explicitly chooses CONTINUE.
        if pending_tr is not None and self._paused():
            self._show_transition_dialog(pending_tr)
            return

        if resume_after and self._paused():
            try:
                self.action.PAUSE()
                self._log('Cycle resumed after the tip-change prompt')
            except Exception:
                pass
