# tip_change.py - ArcRunner consumable tracking, setup checks & life-reset prompts (QtPlasmaC 2.9.10)
#
# Responsibilities:
#
#   1. Installed consumable tracking & per-set wear totals (persisted in
#      [ARCRUNNER_TIP] prefs, keyed by machine profile and consumable set):
#      Tracks which mechanized consumable set is installed (from the active
#      plasma_machine.py profile, default Powermax 45XP: Standard 45A, FineCut,
#      Marking / Dimpling) and keeps separate wear totals (pierce count, torch
#      on time, cut time, cut length) for the current tip of each set so
#      operators can swap back and forth until a tip wears out. Totals for a
#      set reset ONLY when the operator chooses NEW TIP (RESET TOTALS).
#
#   2. Job-start setup & mismatch check (CYCLE START button, Ctrl+R, external
#      HAL ext_run / ext_run_pause):
#      Inspects the loaded program (M3 $2 dimples, ;ArcRunner:phase=mark
#      sections with gas/amps, and M3 $0 cuts) and the selected cutting
#      material. Shows required consumable set with part numbers, mode, gas,
#      amperage, and optional air-pressure reminder. Warns if wrong tip is
#      installed. Skipped on dry runs, run-from-line, and CYCLE RESUME.
#
#   3. Dimpling spotting parameters & original material recovery:
#      Applies profile dimpling height & spotting time without altering
#      materials_box, restores cutting pierce height before marking/cutting or
#      when idle/aborted, and restores the original cutting material if a job
#      stops or aborts while a temporary marking material (>= 1000000) is active.
#
#   4. Phase-transition pause (dimpling -> marking, MARKAIR -> MARKARGON,
#      marking -> cutting, dimpling -> cutting):
#      When the program pauses at M0 between phases that differ in consumable
#      set, mode, gas, or amperage, opens a modal dialog with zero automatic
#      motion. Omits CHANGE TIP when only gas or amperage changes. Every button
#      that moves the machine is amber and explicitly says so.
#
#   5. Per-set wear warning (status-bar "TIP used/limit" readout + dialog warning).
#
# Loaded by qtplasmac_custom.py; user_periodic.py calls tick() about every 100 ms.
# No system .ui or handler file is modified.

import os
import re
import time

try:
    import plasma_machine as _pm
except Exception:
    _pm = None

PREFS_SECTION = 'ARCRUNNER_TIP'

# Prefs keys in [ARCRUNNER_TIP]
PREF_WEAR_TORCH_HOURS = 'Wear limit torch hours'
PREF_WEAR_PIERCE_LIMIT = 'Wear limit pierce count'
PREF_INSTALLED_SET = 'Installed consumable set'
PREF_PER_SET_MIGRATED = 'Per-set migrated'

# key -> (prefs name, HAL pin, statsSaved key, kind)
CONSUMABLE_STATS = (
    ('pierce', 'Pierce count', 'plasmac.pierce-count', 'pierce', 'int'),
    ('torch', 'Torch on time', 'plasmac.torch-time', 'torch', 'time'),
    ('cut', 'Cut time', 'plasmac.cut-time', 'cut', 'time'),
    ('length', 'Cut length', 'plasmac.cut-length', 'length', 'length'),
)

# Load defaults from active plasma machine profile (Powermax 45XP by default).
if _pm is not None:
    _DEFAULT_PROFILE = _pm.load_machine_profile()
    WEAR_TORCH_HOURS, WEAR_PIERCE_LIMIT = _pm.wear_limits(_DEFAULT_PROFILE)
    CONSUMABLE_SET_ORDER = _pm.consumable_set_order(_DEFAULT_PROFILE)
    CONSUMABLE_SETS = _pm.consumable_sets(_DEFAULT_PROFILE)
else:
    _DEFAULT_PROFILE = None
    WEAR_TORCH_HOURS = 3.0
    WEAR_PIERCE_LIMIT = 0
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
_RE_M65_P2 = re.compile(r'(?<![A-Z0-9])M0*65\b[^;]*\bP0*2\b', re.IGNORECASE)
_RE_PHASE_MARKER = re.compile(r'^;\s*ArcRunner:phase=([a-z0-9_]+)(.*)$', re.IGNORECASE)
_RE_PAUSE_MARKER = re.compile(r'^;\s*ArcRunner:consumable-pause\b(.*)$', re.IGNORECASE)
_RE_ORIG_MAT = re.compile(r'^;\s*ArcRunner:orig-material=(\d+)(?:\s+(.*))?$', re.IGNORECASE)
_RE_MAT_HEADER = re.compile(r'^;\s*Material:\s*(.+)$', re.IGNORECASE)
_RE_KV = re.compile(r'([a-z_]+)=([^\s]+)', re.IGNORECASE)


def reload_profile(profile=None):
    """Refresh module consumable/wear globals from the active machine profile."""
    global _DEFAULT_PROFILE, WEAR_TORCH_HOURS, WEAR_PIERCE_LIMIT
    global CONSUMABLE_SET_ORDER, CONSUMABLE_SETS
    if _pm is None:
        return
    try:
        p = profile if profile is not None else _pm.load_machine_profile()
        _DEFAULT_PROFILE = p
        WEAR_TORCH_HOURS, WEAR_PIERCE_LIMIT = _pm.wear_limits(p)
        CONSUMABLE_SET_ORDER = _pm.consumable_set_order(p)
        CONSUMABLE_SETS = _pm.consumable_sets(p)
    except Exception:
        pass


def _fallback_consumable_set():
    sets = _pm.consumable_sets(_active_profile()) if _pm is not None else CONSUMABLE_SETS
    if sets:
        order = _pm.consumable_set_order(_active_profile()) if _pm is not None else CONSUMABLE_SET_ORDER
        for sid in order:
            if sid in sets:
                return sets[sid]
        return next(iter(sets.values()))
    return {
        'id': 'default',
        'name': 'Default Tip',
        'nozzle': 'unknown',
        'parts_line1': 'See machine manual',
        'parts_line2': '',
    }


def _active_profile():
    if _pm is not None:
        try:
            return _pm.load_machine_profile()
        except Exception:
            pass
    return _DEFAULT_PROFILE


def _machine_id():
    p = _active_profile()
    if isinstance(p, dict) and p.get('id'):
        return str(p['id'])
    return 'powermax45xp'


def _machine_short_name():
    if _pm is not None:
        try:
            return _pm.machine_short_name(_active_profile())
        except Exception:
            pass
    return '45XP'


def _machine_name():
    p = _active_profile()
    if isinstance(p, dict) and p.get('name'):
        return str(p['name'])
    return 'Hypertherm Powermax 45XP'


def _gas_label(gas):
    if _pm is not None:
        try:
            return _pm.gas_display_name(gas, _active_profile())
        except Exception:
            pass
    g = (gas or 'air').strip().lower()
    return g.capitalize() if g else 'Air'


def _air_pressure_text(amps):
    if _pm is not None:
        try:
            return _pm.air_pressure_reminder(amps, _active_profile())
        except Exception:
            pass
    return None


def material_metal(material_name):
    """Classify selected material as 'aluminum', 'stainless', or 'mild_steel'."""
    if _pm is not None:
        return _pm.material_metal(material_name)
    u = (material_name or '').upper()
    if 'ALUMINUM' in u or 'ALUMINIUM' in u:
        return 'aluminum'
    if 'STAINLESS' in u:
        return 'stainless'
    return 'mild_steel'


def required_cutting_set(material_name, cut_amps=None):
    """Derive cutting consumable set from material name and/or cut amps."""
    if _pm is not None:
        return _pm.required_cutting_set(material_name, _active_profile(), cut_amps=cut_amps)
    u = (material_name or '').upper()
    if 'FINECUT' in u or 'FINE CUT' in u:
        return 'finecut'
    return 'std_45a'


def dimple_settings_for_material(material_name):
    """Profile Air Dimpling chart: (pierce_height_mm, spotting_time_ms, amps)."""
    if _pm is not None:
        ds = _pm.dimple_settings(material_name, profile=_active_profile())
        if ds:
            return (ds['pierce_height_mm'], ds['spotting_time_ms'], ds['amps'])
    if material_metal(material_name) == 'aluminum':
        return (3.2, 150.0, 10)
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
    p = _active_profile()
    if isinstance(p, dict):
        try:
            return int((p.get('amperage') or {}).get('default_cut', 45))
        except Exception:
            pass
    return 45



_RE_M190 = re.compile(r'(?<![A-Z0-9])M0*190\b[^\n]*?\bP\s*(-?\d+)', re.IGNORECASE)


def _positive_amps(value):
    """Integer amps if value is a number > 0, else None (unknown / 0)."""
    try:
        if value is None:
            return None
        v = float(value)
    except Exception:
        return None
    if v != v or v <= 0:  # NaN or zero/negative
        return None
    return int(round(v))


def first_cut_material_number(gcode_path):
    """Material number in effect at the program's first real cut, or None.

    Walks the file tracking M190 Pn material changes. Temporary marking
    materials (>= 1000000) are ignored, and M190 P-1 means material 0.
    Stops at the first cutting M3 $0 / M3 outside a marking section, so if the
    job switches materials later in the program, the FIRST cut material wins.
    Returns None when no M190 changed the material before the first cut (the
    operator's selected material is then in effect) or the file is unreadable.
    """
    if not gcode_path or not os.path.isfile(gcode_path):
        return None
    current = None
    in_mark = False
    try:
        with open(gcode_path, 'r', encoding='utf-8', errors='replace') as fh:
            for raw in fh:
                s = raw.strip()
                if not s:
                    continue
                if s.startswith(';'):
                    mp = _RE_PHASE_MARKER.match(s)
                    if mp:
                        in_mark = mp.group(1).lower() == 'mark'
                    continue
                code = _strip_gcode_code(s)
                if not code:
                    continue
                m = _RE_M190.search(code)
                if m:
                    try:
                        n = int(m.group(1))
                    except Exception:
                        continue
                    if n == -1:
                        n = 0
                    if 0 <= n < 1000000:
                        current = n
                    continue
                if _RE_M3_SPOT.search(code):
                    in_mark = False
                elif _RE_M3_CUT.search(code):
                    if not in_mark:
                        return current
                elif _RE_M65_P2.search(code) or _RE_M0.search(code):
                    in_mark = False
    except Exception:
        return None
    return current


def material_file_cut_amps(material_path, mat_num):
    """CUT_AMPS of MATERIAL_NUMBER_<mat_num> in a QtPlasmaC material file, or None."""
    if mat_num is None or not material_path or not os.path.isfile(material_path):
        return None
    want = '[MATERIAL_NUMBER_{}]'.format(int(mat_num))
    inside = False
    try:
        with open(material_path, 'r', encoding='utf-8', errors='replace') as fh:
            for raw in fh:
                s = raw.strip()
                if s.startswith('['):
                    if inside:
                        break
                    inside = s.upper() == want
                    continue
                if inside and '=' in s:
                    k, v = s.split('=', 1)
                    if k.strip().upper() == 'CUT_AMPS':
                        return _positive_amps(v.strip())
    except Exception:
        return None
    return None


def plasma_amps_reminder_text(amps, machine_name=''):
    """Prominent CYCLE START reminder line for the plasma cutter amperage."""
    a = _positive_amps(amps)
    if a is None:
        return 'CHECK AMPERAGE FOR THIS MATERIAL'
    name = (machine_name or '').strip()
    if name.upper().startswith('HYPERTHERM '):
        name = name[len('HYPERTHERM '):].strip()
    if name:
        return 'SET {} TO {} A'.format(name.upper(), a)
    return 'SET PLASMA TO {} A'.format(a)


def consumable_set_info(set_id):
    sets = _pm.consumable_sets(_active_profile()) if _pm is not None else CONSUMABLE_SETS
    return sets.get(set_id) or CONSUMABLE_SETS.get(set_id)


def _strip_gcode_code(line):
    """Strip ';' and '(...)' comments and return uppercase G-code text."""
    s = line.split(';', 1)[0]
    s = _RE_PARENS_COMMENT.sub('', s)
    return s.strip().upper()


def _make_cut_phase(material_name='', cut_amps=None, count=0, first_line=0, last_line=0):
    p = _active_profile()
    mode = 'Cut'
    gas = 'air'
    if isinstance(p, dict):
        mode = str((p.get('modes') or {}).get('cut') or 'Cut')
        gas = str(p.get('default_cut_gas') or 'air').lower()
    amps_val = parse_cut_amps(material_name, cut_amps)
    return {
        'kind': 'cut',
        'label': 'Cutting',
        'set_id': required_cutting_set(material_name, cut_amps=amps_val),
        'mode': mode,
        'gas': gas,
        'amps': parse_cut_amps(material_name, cut_amps),
        'material_name': material_name or '',
        'count': count,
        'first_line': first_line,
        'last_line': last_line,
    }


def _make_dimple_phase(material_name='', count=0, first_line=0, last_line=0):
    h_mm, t_ms, amps = dimple_settings_for_material(material_name)
    p = _active_profile()
    mode = 'Gouge / Marking'
    set_id = 'marking'
    gas = 'air'
    if _pm is not None:
        ds = _pm.dimple_settings(material_name, profile=p)
        if ds:
            mode = ds['mode']
            set_id = ds['set_id']
            gas = ds['gas']
    return {
        'kind': 'dimple',
        'label': 'Dimpling ({} spot{})'.format(count, '' if count == 1 else 's') if count else 'Dimpling',
        'set_id': set_id,
        'mode': mode,
        'gas': gas,
        'amps': amps,
        'spot_height_mm': h_mm,
        'spot_time_ms': t_ms,
        'material_name': material_name or '',
        'count': count,
        'first_line': first_line,
        'last_line': last_line,
    }


def _make_mark_phase(
    material_name='',
    gas='air',
    style='light',
    amps=None,
    speed_mm_min=None,
    cut_height_mm=None,
    pierce_height_mm=None,
    arc_voltage=None,
    count=0,
    first_line=0,
    last_line=0,
):
    g = (gas or 'air').strip().lower()
    st = (style or 'light').strip().lower()
    cfg = None
    if _pm is not None:
        cfg = _pm.marking_settings(material_name, gas=g, style=st, profile=_active_profile())
    if amps is None:
        if cfg:
            amps = cfg['amps']
        else:
            amps = 11 if (g == 'air' and material_metal(material_name) == 'aluminum') else 10
    if speed_mm_min is None and cfg:
        speed_mm_min = cfg['speed_mm_min']
    if cut_height_mm is None and cfg:
        cut_height_mm = cfg['cut_height_mm']
    if pierce_height_mm is None and cfg:
        pierce_height_mm = cfg['pierce_height_mm']
    if arc_voltage is None and cfg:
        arc_voltage = cfg['arc_voltage']

    gas_name = _gas_label(g)
    stroke_txt = ' ({} stroke{})'.format(count, '' if count == 1 else 's') if count else ''
    return {
        'kind': 'mark',
        'label': 'Marking — {}{}'.format(gas_name, stroke_txt),
        'short_label': 'Marking ({})'.format(gas_name),
        'set_id': (cfg['set_id'] if cfg else 'marking'),
        'mode': (cfg['mode'] if cfg else 'Gouge / Marking'),
        'gas': g,
        'style': st,
        'amps': int(round(float(amps))),
        'speed_mm_min': float(speed_mm_min) if speed_mm_min is not None else None,
        'cut_height_mm': float(cut_height_mm) if cut_height_mm is not None else None,
        'pierce_height_mm': float(pierce_height_mm) if pierce_height_mm is not None else None,
        'arc_voltage': float(arc_voltage) if arc_voltage is not None else None,
        'material_name': material_name or '',
        'count': count,
        'first_line': first_line,
        'last_line': last_line,
    }


def analyze_program_phases(gcode_path, material_name='', cut_amps=None):
    """Inspect a G-code file and return ordered phases and setup-change pauses.

    Detects:
      - dimples from M3 $2 commands
      - each marking section separately from ';ArcRunner:phase=mark gas=... amps=...'
      - cuts from M3 $0 (or bare M3) outside a marking section
      - ';ArcRunner:orig-material=<num> <name>' / ';Material: <name>' header
    """
    sections = []          # list of dicts: {kind, gas, style, amps, speed, ch, ph, volts, lines, last_line}
    cur_section = None
    pending_mark_meta = None
    pause_candidates = []  # (line_no, explicit_marker_bool)
    explicit_pause_next = False
    header_mat_num = None
    header_mat_name = ''

    def _start_section(kind, lineno, meta=None):
        nonlocal cur_section
        sec = {
            'kind': kind,
            'lines': [lineno],
            'first_line': lineno,
            'last_line': lineno,
            'meta': dict(meta or {}),
        }
        sections.append(sec)
        cur_section = sec

    if gcode_path and os.path.isfile(gcode_path):
        try:
            with open(gcode_path, 'r', encoding='utf-8', errors='replace') as fh:
                for lineno, raw in enumerate(fh, 1):
                    s = raw.strip()
                    if not s:
                        continue
                    if s.startswith(';'):
                        mo = _RE_ORIG_MAT.match(s)
                        if mo:
                            try:
                                header_mat_num = int(mo.group(1))
                            except Exception:
                                pass
                            if mo.group(2):
                                header_mat_name = mo.group(2).strip()
                            continue
                        if not header_mat_name:
                            mh = _RE_MAT_HEADER.match(s)
                            if mh:
                                header_mat_name = mh.group(1).strip()
                                continue
                        mp = _RE_PHASE_MARKER.match(s)
                        if mp:
                            kind = mp.group(1).lower()
                            kvs = dict((k.lower(), v) for k, v in _RE_KV.findall(mp.group(2) or ''))
                            if kind == 'mark':
                                meta = {
                                    'gas': kvs.get('gas', 'air').lower(),
                                    'style': kvs.get('style', 'light').lower(),
                                }
                                for fld, key in (
                                    ('amps', 'amps'),
                                    ('speed', 'speed_mm_min'),
                                    ('ch', 'cut_height_mm'),
                                    ('ph', 'pierce_height_mm'),
                                    ('volts', 'arc_voltage'),
                                ):
                                    if fld in kvs:
                                        try:
                                            meta[key] = float(kvs[fld])
                                        except Exception:
                                            pass
                                pending_mark_meta = meta
                                # Force a new section when the next M3 $0 arrives.
                                cur_section = None
                            else:
                                pending_mark_meta = None
                                cur_section = None
                            continue
                        if _RE_PAUSE_MARKER.match(s):
                            explicit_pause_next = True
                            continue
                        continue

                    code = _strip_gcode_code(s)
                    if not code:
                        continue

                    if _RE_M3_SPOT.search(code):
                        pending_mark_meta = None
                        if cur_section is not None and cur_section['kind'] == 'dimple':
                            cur_section['lines'].append(lineno)
                            cur_section['last_line'] = lineno
                        else:
                            _start_section('dimple', lineno)
                        explicit_pause_next = False
                    elif _RE_M3_CUT.search(code):
                        if pending_mark_meta is not None:
                            if cur_section is not None and cur_section['kind'] == 'mark':
                                cur_section['lines'].append(lineno)
                                cur_section['last_line'] = lineno
                            else:
                                _start_section('mark', lineno, pending_mark_meta)
                        else:
                            if cur_section is not None and cur_section['kind'] == 'cut':
                                cur_section['lines'].append(lineno)
                                cur_section['last_line'] = lineno
                            else:
                                _start_section('cut', lineno)
                        explicit_pause_next = False
                    elif _RE_M5.search(code):
                        if cur_section is not None:
                            cur_section['last_line'] = lineno
                    elif _RE_M65_P2.search(code):
                        # End of marking section (THC re-enabled before restoring cut material).
                        pending_mark_meta = None
                        cur_section = None
                    elif _RE_M0.search(code):
                        pause_candidates.append((lineno, explicit_pause_next))
                        explicit_pause_next = False
                        pending_mark_meta = None
                        cur_section = None
        except Exception:
            pass

    # Prefer the passed cutting material name, falling back to file header if empty
    # or if a temporary marking material name was passed accidentally.
    eff_mat_name = material_name or header_mat_name
    if eff_mat_name.lower().startswith('mark ') or eff_mat_name.lower().startswith('temporary '):
        if header_mat_name:
            eff_mat_name = header_mat_name

    phases = []
    dimple_count = 0
    mark_count = 0
    cut_count = 0
    for sec in sections:
        cnt = len(sec['lines'])
        if sec['kind'] == 'dimple':
            dimple_count += cnt
            phases.append(_make_dimple_phase(
                material_name=eff_mat_name,
                count=cnt,
                first_line=sec['first_line'],
                last_line=sec['last_line'],
            ))
        elif sec['kind'] == 'mark':
            mark_count += cnt
            m = sec['meta']
            phases.append(_make_mark_phase(
                material_name=eff_mat_name,
                gas=m.get('gas', 'air'),
                style=m.get('style', 'light'),
                amps=m.get('amps'),
                speed_mm_min=m.get('speed_mm_min'),
                cut_height_mm=m.get('cut_height_mm'),
                pierce_height_mm=m.get('pierce_height_mm'),
                arc_voltage=m.get('arc_voltage'),
                count=cnt,
                first_line=sec['first_line'],
                last_line=sec['last_line'],
            ))
        elif sec['kind'] == 'cut':
            cut_count += cnt
            phases.append(_make_cut_phase(
                material_name=eff_mat_name,
                cut_amps=cut_amps,
                count=cnt,
                first_line=sec['first_line'],
                last_line=sec['last_line'],
            ))

    phases.sort(key=lambda p: p['first_line'])

    # Pair M0 pauses between consecutive phases that differ in set, mode, gas, or amps.
    transitions = []
    for idx in range(len(phases) - 1):
        p_from = phases[idx]
        p_to = phases[idx + 1]
        needs_tip = p_from['set_id'] != p_to['set_id']
        needs_mode = p_from['mode'] != p_to['mode']
        needs_gas = p_from.get('gas', 'air') != p_to.get('gas', 'air')
        needs_amps = int(p_from['amps']) != int(p_to['amps'])
        if not (needs_tip or needs_mode or needs_gas or needs_amps):
            continue
        chosen_pause = None
        for p_line, is_explicit in pause_candidates:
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
                'needs_tip_change': needs_tip,
                'needs_mode_change': needs_mode,
                'needs_gas_change': needs_gas,
                'needs_amps_change': needs_amps,
            })

    initial_phase = phases[0] if phases else _make_cut_phase(material_name=eff_mat_name, cut_amps=cut_amps)
    spotting = None
    if dimple_count > 0:
        h_mm, t_ms, d_amps = dimple_settings_for_material(eff_mat_name)
        spotting = {'height_mm': h_mm, 'time_ms': t_ms, 'amps': d_amps}

    return {
        'path': gcode_path or '',
        'orig_material_num': header_mat_num,
        'orig_material_name': eff_mat_name,
        'has_dimples': dimple_count > 0,
        'has_marks': mark_count > 0,
        'has_cuts': cut_count > 0,
        'dimple_count': dimple_count,
        'mark_count': mark_count,
        'cut_count': cut_count,
        'phases': phases,
        'transitions': transitions,
        'initial_phase': initial_phase,
        'spotting': spotting,
    }


DIALOG_QSS = '''
QDialog#arcrunner_tip_dialog {
    background-color: #0A0F0D;
    border: 2px solid #00FF66;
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
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_amps {
    color: #00FF66;
    background-color: #0A0F0D;
    border: 2px solid #00FF66;
    border-radius: 6px;
    font-family: "Oxanium";
    font-size: 26pt;
    font-weight: 700;
    padding: 8px 18px;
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
    font-size: 12.5pt;
    font-weight: 600;
    min-width: 160px;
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
    font-size: 11pt;
    min-width: 760px;
    min-height: 78px;
    padding: 10px 18px;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_choice:checked {
    color: #050906;
    background-color: #5cff8d;
    border: 2px solid #b9ffd6;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion {
    color: #0A0F0D;
    background-color: #FFB000;
    border: 2px solid #FFB000;
    min-height: 60px;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:disabled {
    color: #6b5426;
    background-color: #3a2c0c;
    border: 2px solid #4a3815;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:hover {
    color: #0A0F0D;
    background-color: #FFC233;
    border: 2px solid #FFC233;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:focus {
    color: #0A0F0D;
    background-color: #FFB000;
    border: 3px solid #FFF1CC;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_next {
    color: #00FF66;
    background-color: #0b140d;
    border: 2px solid #00FF66;
    border-radius: 6px;
    font-family: "IBM Plex Sans";
    font-size: 18pt;
    font-weight: 700;
    padding: 8px 16px;
}
QDialog#arcrunner_tip_dialog QLabel#arcrunner_tip_park_status {
    color: #0A0F0D;
    background-color: #FFB000;
    border: 2px solid #FFB000;
    border-radius: 6px;
    font-family: "IBM Plex Sans";
    font-size: 16pt;
    font-weight: 700;
    padding: 8px 14px;
}
QDialog#arcrunner_tip_dialog QWidget#arcrunner_tip_record {
    background: transparent;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_choice[recommended="true"] {
    border: 4px solid #00FF66;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_choice[recommended="true"]:checked {
    color: #050906;
    background-color: #5cff8d;
    border: 4px solid #00FF66;
}
QDialog#arcrunner_tip_dialog QPushButton#arcrunner_tip_motion:pressed {
    color: #0A0F0D;
    background-color: #CC8D00;
    border: 2px solid #FFE3A3;
}
'''


_CC_BUTTON_AMBER_QSS = (
    'QPushButton { color: #0A0F0D; background-color: #FFB000; border: 1px solid #FFB000; font-weight: 700; } '
    'QPushButton:hover { color: #0A0F0D; background-color: #FFC233; border: 1px solid #FFC233; } '
    'QPushButton:pressed { color: #0A0F0D; background-color: #CC8D00; border: 1px solid #CC8D00; } '
    'QPushButton:disabled { color: #6B5426; background-color: #1A1408; border: 1px solid #4A3815; }'
)


def parse_cc_params(cc_parm):
    """Parse QtPlasmaC change-consumables parameter string (e.g. 'x100y100f3000').

    Returns (x_pos, y_pos, feed) where each entry is float or None.
    """
    s = str(cc_parm or '').strip().lower()
    if not s:
        return None, None, None
    out = {'x': None, 'y': None, 'f': None}
    for key in ('x', 'y', 'f'):
        m = re.search(key + r'\s*([-+]?\d+(?:\.\d+)?)', s)
        if m:
            try:
                out[key] = float(m.group(1))
            except Exception:
                out[key] = None
    return out['x'], out['y'], out['f']


def compute_idle_cc_move(
    cc_parm,
    cur_pos_xy,
    limits_xyz,
    units='mm',
    program_units=2,
    units_per_mm=1.0,
    max_offset=0.0,
    feed=None,
):
    """Compute safe-Z lift + XY MDI commands for idle CHANGE TIP.

    feed: XY feed in machine units per minute (the current jog speed). When
    given and > 0 the XY move is G1 at that feed; otherwise it is G0.

    Parameters
    ----------
    cc_parm : str
        QtPlasmaC ccParm string (e.g. 'x100y100f3000'), in machine units.
    cur_pos_xy : tuple[float, float]
        Current machine (X, Y) position in machine units (fallback if X or Y omitted).
    limits_xyz : tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
        Machine soft limits ((x_min, x_max), (y_min, y_max), (z_min, z_max)) in machine units.
    units : str
        Machine native units ('mm' or 'in').
    program_units : int
        Active interpreter units (1 = G20 inch, 2 = G21 mm).
    units_per_mm : float
        Machine units per mm (1.0 for mm machines, 1/25.4 for inch machines).
    max_offset : float
        HAL plasmac.max-offset value (in mm, matching QtPlasmaC frame_job).
    """
    (x_min, x_max), (y_min, y_max), (z_min, z_max) = limits_xyz
    x_pos, y_pos, _feed = parse_cc_params(cc_parm)
    target_x = float(cur_pos_xy[0]) if x_pos is None else float(x_pos)
    target_y = float(cur_pos_xy[1]) if y_pos is None else float(y_pos)

    eps = 1e-4
    if target_x < float(x_min) - eps or target_x > float(x_max) + eps:
        return {
            'ok': False,
            'error': 'CHANGE TIP X{:.2f} exceeds machine soft limits [{:.2f}, {:.2f}]'.format(
                target_x, float(x_min), float(x_max)),
        }
    if target_y < float(y_min) - eps or target_y > float(y_max) + eps:
        return {
            'ok': False,
            'error': 'CHANGE TIP Y{:.2f} exceeds machine soft limits [{:.2f}, {:.2f}]'.format(
                target_y, float(y_min), float(y_max)),
        }

    upm = float(units_per_mm or 1.0)
    mo = max(0.0, float(max_offset or 0.0))
    safe_z = float(z_max) - (mo * upm)
    safe_z = max(float(z_min), min(float(z_max), safe_z))

    mach_is_inch = str(units or 'mm').strip().lower().startswith('in')
    prog_is_inch = (int(program_units or 2) == 1)
    if not mach_is_inch and prog_is_inch:
        scale = 1.0 / 25.4
    elif mach_is_inch and not prog_is_inch:
        scale = 25.4
    else:
        scale = 1.0

    unit_code = 'G20' if prog_is_inch else 'G21'
    disp_unit = 'in' if prog_is_inch else 'mm'
    prec = 4 if prog_is_inch else 3

    disp_z = safe_z * scale
    disp_x = target_x * scale
    disp_y = target_y * scale

    z_cmd = '{} G90 G53 G0 Z{:.{p}f}'.format(unit_code, disp_z, p=prec)
    try:
        feed_m = float(feed) if feed is not None else 0.0
    except Exception:
        feed_m = 0.0
    if feed_m > 0:
        feed_prog = feed_m * scale
        xy_cmd = '{} G90 G53 G1 X{:.{p}f} Y{:.{p}f} F{:.1f}'.format(
            unit_code, disp_x, disp_y, feed_prog, p=prec)
    else:
        xy_cmd = '{} G90 G53 G0 X{:.{p}f} Y{:.{p}f}'.format(unit_code, disp_x, disp_y, p=prec)

    return {
        'ok': True,
        'z_cmd': z_cmd,
        'xy_cmd': xy_cmd,
        'target_x': target_x,
        'target_y': target_y,
        'safe_z': safe_z,
        'disp_x': disp_x,
        'disp_y': disp_y,
        'disp_z': disp_z,
        'disp_unit': disp_unit,
    }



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


def _format_phase_setup_text(phase, next_phase=None, show_gas=False):
    """Build monospace setup block text for a phase (consumables, mode, gas, amps)."""
    cs = consumable_set_info(phase['set_id']) or _fallback_consumable_set()
    short_m = _machine_short_name()
    gas_str = _gas_label(phase.get('gas', 'air'))
    lines = [
        'Phase:        {}'.format(phase['label']),
        'Consumables:  {}'.format(cs['name']),
        '              {}'.format(cs['parts_line1']),
        '              {}'.format(cs['parts_line2']),
        '{:<14}{}'.format(short_m + ' Mode:', phase['mode']),
        '{:<14}{} A'.format(short_m + ' Amps:', phase['amps']),
    ]
    if show_gas or phase.get('kind') in ('mark', 'dimple') or phase.get('gas', 'air') != 'air':
        lines.append('Gas:          {}'.format(gas_str))
    ap_note = _air_pressure_text(phase.get('amps'))
    if ap_note:
        lines.append('Air Pressure: {}'.format(ap_note))
    if phase.get('kind') == 'dimple' and phase.get('spot_height_mm') is not None:
        lines.append('Spotting:     {:.1f} mm height, {:.0f} ms burst (auto-set)'.format(
            phase['spot_height_mm'], phase['spot_time_ms']))
    elif phase.get('kind') == 'mark':
        spd = phase.get('speed_mm_min')
        ch = phase.get('cut_height_mm')
        if spd is not None and ch is not None:
            lines.append('Marking:      {:.0f} mm/min, {:.1f} mm height (auto-set)'.format(spd, ch))
    elif phase.get('material_name'):
        lines.append('Material:     {}'.format(phase['material_name']))
    if next_phase is not None:
        ncs = consumable_set_info(next_phase['set_id']) or _fallback_consumable_set()
        ngas = _gas_label(next_phase.get('gas', 'air'))
        same_setup = (
            phase['set_id'] == next_phase['set_id']
            and phase['mode'] == next_phase['mode']
            and phase.get('gas', 'air') == next_phase.get('gas', 'air')
            and int(phase['amps']) == int(next_phase['amps'])
        )
        if same_setup:
            lines.append('After this:   Continues directly to {}'.format(
                next_phase.get('short_label') or next_phase['label']))
        elif phase['set_id'] == next_phase['set_id']:
            lines.append('After this:   Program pauses for {} ({}, {} A)'.format(
                next_phase.get('short_label') or next_phase['label'], ngas, next_phase['amps']))
        else:
            lines.append('After this:   Program pauses to switch to {} ({}, {}, {} A)'.format(
                ncs['name'], next_phase['mode'], ngas, next_phase['amps']))
    return '\n'.join(lines)


def _transition_title(tr):
    to_phase = tr['to_phase']
    short_m = _machine_short_name().upper()
    if tr.get('needs_tip_change'):
        lbl = to_phase.get('short_label') or to_phase['label']
        return 'SWITCH TO {} CONSUMABLES'.format(lbl.upper())
    needs_gas = tr.get('needs_gas_change')
    needs_amps = tr.get('needs_amps_change')
    gas_name = _gas_label(to_phase.get('gas', 'air')).upper()
    if needs_gas and needs_amps:
        return 'SWITCH GAS TO {} & ADJUST AMPS'.format(gas_name)
    if needs_gas:
        return 'SWITCH GAS TO {}'.format(gas_name)
    if needs_amps:
        return 'ADJUST {} AMPERAGE'.format(short_m)
    return 'ADJUST {} SETTINGS'.format(short_m)


# ------------------------------------------------ dialog button sizing / painting
# QtPlasmaC's application stylesheet (qtplasmac.qss) has
#     QDialog QPushButton { font: 11pt; height: 30px; width: 80px; margin: 4 }
# In Qt style sheets "width"/"height" set the minimum size, and the application
# sheet is merged with the dialog sheet per property, so that width:80px replaces
# the text-based width of every dialog button. Only the dialog's own min-width
# (160px content + padding/border/margin = 200px) survives, so every tip dialog
# button was exactly 200px wide and long labels such as
# "CONTINUE TO MARKING (ARGON)" were clipped on both sides.
# Fix: give each button a minimum size computed from its own label, after the
# style has polished it, and put that size back whenever Qt re-polishes a button
# (same approach as kerf_review._ButtonSizeFilter / shop_calc._SizeKeeper).

def _tip_button_needed_size(btn):
    """(width, height) in px that shows the button's full label, including padding."""
    from PyQt5.QtCore import QSize
    fm = btn.fontMetrics()
    lines = str(btn.text() or '').split('\n')
    text_w = max([fm.horizontalAdvance(ln) for ln in lines] or [0])
    text_h = fm.lineSpacing() * max(1, len(lines))
    choice = btn.objectName() == 'arcrunner_tip_choice'
    # padding 14 (18 for choice) each side + 2px border each side + 4px margin each
    # side, plus slack for bold rendering differences.
    pad_w = (18 * 2 if choice else 14 * 2) + 4 + 8 + 16
    pad_h = (10 * 2 if choice else 6 * 2) + 4 + 8 + 8
    w = text_w + pad_w
    h = text_h + pad_h
    if choice:
        w = max(w, 760)
        h = max(h, 96)
    else:
        w = max(w, 180)
        h = max(h, 64 if len(lines) < 2 else 76)
    hint = btn.sizeHint()
    # sizeHint is reliable when the app sheet is absent; never go below it unless
    # the app sheet has squashed it.
    if hint.width() > w and hint.width() < w + 80:
        w = hint.width()
    return QSize(int(w), int(h))


def _fit_tip_dialog_buttons(dlg):
    """Make every push button in a tip dialog wide/tall enough for its label."""
    from PyQt5.QtWidgets import QPushButton
    changed = False
    for b in dlg.findChildren(QPushButton):
        try:
            need = _tip_button_needed_size(b)
            if b.minimumWidth() < need.width() or b.minimumHeight() < need.height():
                b.setMinimumSize(max(b.minimumWidth(), need.width()),
                                 max(b.minimumHeight(), need.height()))
                changed = True
        except RuntimeError:
            continue
    if changed:
        try:
            lay = dlg.layout()
            if lay is not None:
                lay.invalidate()
                lay.activate()
            dlg.adjustSize()
        except RuntimeError:
            pass
    return changed


def _tip_size_filter_class():
    from PyQt5.QtCore import QObject, QEvent, QTimer

    class _TipButtonSizeFilter(QObject):
        """Restores label-sized minimums after Qt re-applies the app stylesheet."""
        _WATCH = frozenset((
            QEvent.StyleChange, QEvent.Polish, QEvent.PolishRequest,
            QEvent.Show, QEvent.FontChange, QEvent.EnabledChange,
            QEvent.LayoutRequest,
        ))

        def __init__(self, dlg):
            super().__init__(dlg)
            self._dlg = dlg
            self._pending = False

        def eventFilter(self, obj, event):
            if event.type() in self._WATCH and not self._pending:
                self._pending = True
                try:
                    QTimer.singleShot(0, self._restore)
                except RuntimeError:
                    self._pending = False
            return False

        def _restore(self):
            self._pending = False
            try:
                _fit_tip_dialog_buttons(self._dlg)
            except RuntimeError:
                pass

    return _TipButtonSizeFilter


def _prepare_tip_dialog(dlg):
    """Install the size keeper and make sure the dialog paints a solid background."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QColor, QPalette
    from PyQt5.QtWidgets import QPushButton
    try:
        # Solid, opaque background even if the style sheet background is not drawn.
        dlg.setAttribute(Qt.WA_TranslucentBackground, False)
        dlg.setAttribute(Qt.WA_StyledBackground, True)
        pal = dlg.palette()
        pal.setColor(QPalette.Window, QColor('#0A0F0D'))
        dlg.setPalette(pal)
        dlg.setWindowOpacity(1.0)
    except Exception:
        pass
    try:
        flt = _tip_size_filter_class()(dlg)
        dlg._ar_size_filter = flt  # keep a reference
        dlg.installEventFilter(flt)
        for b in dlg.findChildren(QPushButton):
            b.installEventFilter(flt)
    except Exception:
        pass


def _finish_tip_dialog(dlg):
    """Run right before a tip dialog is shown: size buttons, keep within 1920x1080."""
    try:
        dlg.ensurePolished()
        from PyQt5.QtWidgets import QPushButton
        flt = getattr(dlg, '_ar_size_filter', None)
        if flt is not None:
            for b in dlg.findChildren(QPushButton):
                b.installEventFilter(flt)
        _fit_tip_dialog_buttons(dlg)
        dlg.adjustSize()
        if dlg.width() > 1900 or dlg.height() > 1040:
            dlg.resize(min(dlg.width(), 1900), min(dlg.height(), 1040))
    except Exception:
        pass


# ------------------------------------------------ CP-63 parked tip-change info
def _phase_short_name(phase):
    if not phase:
        return ''
    return str(phase.get('short_label') or phase.get('label') or '').split(' (', 1)[0] \
        if not phase.get('short_label') else str(phase.get('short_label'))


def _install_info_lines(phase_name, set_id, amps_text=''):
    """Lines describing the consumable set to install for the upcoming phase."""
    cs = consumable_set_info(set_id) if set_id else None
    if not cs:
        return []
    head = 'INSTALL: {}'.format(cs.get('name', set_id))
    if phase_name:
        head = 'NEXT: {}.  {}'.format(str(phase_name).upper(), head)
    lines = [head]
    for key in ('parts_line1', 'parts_line2'):
        txt = str(cs.get(key) or '').strip()
        if txt:
            lines.append(txt)
    if amps_text:
        lines.append(str(amps_text))
    return lines


def _read_ini_max_velocity_per_min(ini_path):
    """[TRAJ] MAX_LINEAR_VELOCITY (units/s) * 60 from an INI file, following #INCLUDE."""
    try:
        if not ini_path or not os.path.isfile(ini_path):
            return None
        files = [ini_path]
        base = os.path.dirname(ini_path)
        with open(ini_path, 'r', errors='replace') as fh:
            for ln in fh:
                s = ln.strip()
                if s.upper().startswith('#INCLUDE') or s.upper().startswith('INCLUDE'):
                    inc = s.split(None, 1)[1].strip() if len(s.split(None, 1)) > 1 else ''
                    if inc:
                        files.append(inc if os.path.isabs(inc) else os.path.join(base, inc))
        traj_val = None
        axis_val = None
        for path in files:
            if not os.path.isfile(path):
                continue
            section = ''
            with open(path, 'r', errors='replace') as fh:
                for ln in fh:
                    s = ln.split('#', 1)[0].strip() if not ln.strip().upper().startswith('#INCLUDE') else ''
                    if s.startswith('['):
                        section = s.strip('[]').strip().upper()
                        continue
                    if '=' not in s:
                        continue
                    k, v = [p.strip() for p in s.split('=', 1)]
                    try:
                        if section == 'TRAJ' and k.upper() == 'MAX_LINEAR_VELOCITY':
                            traj_val = float(v)
                        elif section == 'AXIS_X' and k.upper() == 'MAX_VELOCITY' and axis_val is None:
                            axis_val = float(v)
                    except ValueError:
                        pass
        val = traj_val if traj_val is not None else axis_val
        if val and val > 0:
            return val * 60.0
    except Exception:
        pass
    return None


def _replace_cc_feed(cc_parm, feed):
    """Return ccParm with its f value replaced (or appended) by feed."""
    s = str(cc_parm or '').strip()
    f_txt = 'f{:.3f}'.format(float(feed)).rstrip('0').rstrip('.')
    if re.search(r'f\s*[-+]?[0-9.]+', s, re.IGNORECASE):
        return re.sub(r'f\s*[-+]?[0-9.]+', f_txt, s, count=1, flags=re.IGNORECASE)
    return (s + f_txt) if s else f_txt

PARK_PANEL_QSS = '''
QFrame#arcrunner_park_panel {
    background-color: #0A0F0D;
    border: 3px solid #00FF66;
    border-radius: 8px;
}
QFrame#arcrunner_park_panel QLabel {
    color: #5cff8d;
    background: transparent;
    font-family: "IBM Plex Sans";
    font-size: 16pt;
}
QFrame#arcrunner_park_panel QLabel#arcrunner_park_title {
    color: #00ff66;
    font-family: "Oxanium";
    font-size: 22pt;
    font-weight: 700;
}
QFrame#arcrunner_park_panel QLabel#arcrunner_park_install {
    color: #00FF66;
    background-color: #0b140d;
    border: 2px solid #00FF66;
    border-radius: 6px;
    font-family: "IBM Plex Sans";
    font-size: 17pt;
    font-weight: 700;
    padding: 8px 16px;
}
QFrame#arcrunner_park_panel QLabel#arcrunner_park_steps {
    color: #d8ffe4;
    font-family: "IBM Plex Sans";
    font-size: 17pt;
    font-weight: 600;
    padding: 4px 6px;
}
/* CP-67: idle tip picker (no button here moves the machine, so none is amber). */
QFrame#arcrunner_park_panel QLabel#arcrunner_park_prompt {
    color: #d8ffe4;
    font-family: "IBM Plex Sans";
    font-size: 16pt;
    font-weight: 600;
    padding: 2px 4px;
}
QFrame#arcrunner_park_panel QPushButton {
    color: #5cff8d;
    background-color: #0b140d;
    border: 2px solid #5cff8d;
    border-radius: 6px;
    font-family: "IBM Plex Sans";
    font-size: 12.5pt;
    font-weight: 600;
    min-width: 160px;
    min-height: 54px;
    padding: 6px 14px;
    margin: 4px;
}
QFrame#arcrunner_park_panel QPushButton:hover {
    color: #66ffa6;
    border: 2px solid #66ffa6;
    background-color: #0f2a1a;
}
QFrame#arcrunner_park_panel QPushButton:pressed {
    color: #050906;
    background-color: #00ff66;
    border: 2px solid #b9ffd6;
}
QFrame#arcrunner_park_panel QPushButton:disabled {
    color: #3d634a;
    background-color: #080f0a;
    border: 2px solid #264230;
}
QFrame#arcrunner_park_panel QPushButton#arcrunner_tip_choice {
    text-align: left;
    font-family: "IBM Plex Mono";
    font-size: 11pt;
    min-width: 760px;
    min-height: 70px;
    padding: 6px 18px;
}
QFrame#arcrunner_park_panel QPushButton#arcrunner_tip_choice:checked {
    color: #050906;
    background-color: #5cff8d;
    border: 2px solid #b9ffd6;
}
QFrame#arcrunner_park_panel QPushButton#arcrunner_tip_choice[recommended="true"] {
    border: 4px solid #00FF66;
}
QFrame#arcrunner_park_panel QPushButton#arcrunner_tip_choice[recommended="true"]:checked {
    color: #050906;
    background-color: #5cff8d;
    border: 4px solid #b9ffd6;
}
QFrame#arcrunner_park_panel QPushButton#arcrunner_park_close {
    color: #5cff8d;
    background-color: #0b140d;
    border: 2px solid #5cff8d;
    border-radius: 6px;
    font-family: "IBM Plex Sans";
    font-size: 13pt;
    font-weight: 600;
    min-width: 160px;
    min-height: 48px;
    padding: 4px 14px;
}
'''


class TipChangeController:
    def __init__(self, handler, hal_mod, status_obj, linuxcnc_mod, action_obj):
        self.h = handler
        self.hal = hal_mod
        self.status = status_obj
        self.linuxcnc = linuxcnc_mod
        self.action = action_obj
        self._hooks_done = False
        self._cc_active = False
        self._cc_prompt_pending = False
        self._dialog_open = False
        self._resume_held = False
        self._wear_ui_ready = False
        self._wear_label = None
        self._wear_last_text = None
        self._wear_last_mode = None
        self._wear_tripped = False
        self._saved_pierce_height = None
        self._saved_material_index = None
        self._saved_material_num = None
        self._last_real_material_num = None
        self._last_real_material_name = ''
        self._last_real_cut_amps = None
        self._active_program_info = None
        self._handled_transitions = set()
        self._transition_return_pending = None
        self._current_transition = None
        self._job_seen_running = False
        self._job_start_wait = 0
        self._orig_change_consumables = None
        self._idle_cc_moving = False
        self._idle_cc_target_text = ''
        self._park_panel = None
        self._transition_dialog_open = False
        self._paused_panel_shown = False
        self._idle_cc_arrived = False
        self._idle_panel_active = False
        self._idle_panel_dismissed = False
        self._idle_tip_recorded = False
        self._baseline = self._load_baseline()

        # Per-set consumable wear tracking
        self._set_totals = {}
        self._pin_checkpoint = {}
        self._totals_dirty = False
        self._last_persist_mono = time.monotonic()
        self._init_per_set_totals()

        try:
            self._install_hooks()
        except Exception as e:
            self._log('init hook error: {}'.format(e))

    def _log(self, msg):
        try:
            self.status.emit('update-machine-log', 'ArcRunner Tip: {}'.format(msg), 'TIME')
        except Exception:
            pass

    def _status_msg(self, msg, timeout_ms=6000):
        try:
            sb = getattr(self.h.w, 'statusbar', None)
            if sb is not None and hasattr(sb, 'showMessage'):
                sb.showMessage(str(msg), int(timeout_ms))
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
        if getattr(self.h, 'jobRunning', False):
            return True
        try:
            return not self.status.is_interp_idle()
        except Exception:
            return False

    def _paused(self):
        try:
            if self.status.is_interp_paused():
                return True
        except Exception:
            pass
        try:
            st = self.status.stat
            st.poll()
            idle_val = getattr(self.linuxcnc, 'INTERP_IDLE', 1)
            if getattr(st, 'interp_state', None) == idle_val:
                return False
            if bool(getattr(st, 'paused', False)) or bool(getattr(st, 'task_paused', False)):
                return True
        except Exception:
            pass
        return False

    def _idle(self):
        try:
            return bool(self.status.is_interp_idle())
        except Exception:
            return True

    def _current_material_num(self):
        try:
            txt = str(self.h.w.materials_box.currentText() or '').strip()
            if ': ' in txt:
                return int(txt.split(': ', 1)[0])
        except Exception:
            pass
        return 0

    def _select_material_num(self, mat_num):
        if mat_num is None:
            return False
        try:
            prefix = '{:05d}: '.format(int(mat_num))
            for i in range(self.h.w.materials_box.count()):
                if str(self.h.w.materials_box.itemText(i)).startswith(prefix):
                    self.h.w.materials_box.setCurrentIndex(i)
                    return True
        except Exception:
            pass
        return False

    def _selected_material_name(self):
        cur_num = self._current_material_num()
        if cur_num >= 1000000 and self._last_real_material_name:
            return self._last_real_material_name
        try:
            txt = str(self.h.w.materials_box.currentText() or '').strip()
            if ': ' in txt:
                name = txt.split(': ', 1)[1].strip()
                if cur_num < 1000000 and name:
                    self._last_real_material_num = cur_num
                    self._last_real_material_name = name
                return name
            if txt:
                return txt
        except Exception:
            pass
        return str(getattr(self.h, 'materialName', '') or '').strip()

    def _selected_cut_amps(self):
        cur_num = self._current_material_num()
        if cur_num >= 1000000 and self._last_real_cut_amps is not None:
            return self._last_real_cut_amps
        try:
            val = self.h.w.cut_amps.value()
            if cur_num < 1000000 and val is not None and float(val) > 0:
                self._last_real_cut_amps = val
            return val
        except Exception:
            return self._last_real_cut_amps

    def _material_file_path(self):
        """QtPlasmaC material file (handler.materialFile), with config-dir fallbacks."""
        cands = []
        mf = getattr(self.h, 'materialFile', None)
        if mf:
            cands.append(str(mf))
        try:
            cdir = str(self.h.PATHS.CONFIGPATH)
        except Exception:
            cdir = os.path.dirname(os.path.abspath(__file__))
        try:
            mn = str(getattr(self.h, 'machineName', '') or '')
        except Exception:
            mn = ''
        if mn:
            cands.append(os.path.join(cdir, mn + '_material.cfg'))
        cands.append(os.path.join(cdir, 'qtplasmac_material.cfg'))
        for c in cands:
            if c and os.path.isfile(c):
                return c
        return None

    def _reminder_cut_amps(self):
        """Cut Amps to remind the operator about at CYCLE START, or None if unknown.

        Uses the Cut Amps of the material the job's first cut will use:
          - if the program selects a different cutting material with M190
            before its first cut, that material's CUT_AMPS from the material
            file (if a later M190 switches materials mid-program, the first
            cut material's amps are shown);
          - otherwise the Cut Amps of the loaded/active material (the CUT_AMPS
            widget; the last real cutting material if a temporary marking
            material >= 1000000 is active).
        Never falls back to a guessed default amperage.
        """
        selected_num = self._current_material_num()
        if selected_num >= 1000000 and self._last_real_material_num is not None:
            selected_num = self._last_real_material_num
        try:
            prog_num = first_cut_material_number(self._loaded_program_path())
        except Exception:
            prog_num = None
        if prog_num is not None and prog_num != selected_num:
            amps = material_file_cut_amps(self._material_file_path(), prog_num)
            if amps is not None:
                return amps
            # Program material differs but its Cut Amps can't be read: don't
            # show the selected material's (possibly wrong) amperage.
            return None
        try:
            if self._current_material_num() >= 1000000:
                return _positive_amps(self._last_real_cut_amps)
            return _positive_amps(self.h.w.cut_amps.value())
        except Exception:
            return _positive_amps(self._last_real_cut_amps)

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

    def _is_machine_on(self):
        try:
            if hasattr(self.status, 'machine_is_on'):
                return bool(self.status.machine_is_on())
        except Exception:
            pass
        try:
            st = self.status.stat
            st.poll()
            state_on = getattr(self.linuxcnc, 'STATE_ON', 4)
            return getattr(st, 'task_state', None) == state_on
        except Exception:
            return False

    def _is_all_homed(self):
        try:
            if hasattr(self.status, 'is_all_homed'):
                return bool(self.status.is_all_homed())
        except Exception:
            pass
        try:
            st = self.status.stat
            st.poll()
            joints = int(getattr(st, 'joints', 0) or 0)
            homed = getattr(st, 'homed', None)
            if joints > 0 and homed is not None:
                return all(bool(homed[i]) for i in range(joints))
        except Exception:
            pass
        return False

    def _is_in_motion(self):
        if bool(getattr(self.h, 'framing', False)) or bool(getattr(self.h, 'probeTest', False)):
            return True
        try:
            st = self.status.stat
            st.poll()
            if hasattr(st, 'inpos') and not bool(st.inpos):
                return True
            if abs(float(getattr(st, 'current_vel', 0.0) or 0.0)) > 1e-3:
                return True
            if int(getattr(st, 'motion_type', 0) or 0) != 0:
                return True
        except Exception:
            pass
        return False

    def _can_idle_change_tip(self):
        if not self._idle() or self._dialog_open or self._changing():
            return False
        return self._is_machine_on() and self._is_all_homed() and not self._is_in_motion()

    def _machine_limits_xyz(self):
        h = self.h
        try:
            if all(hasattr(h, a) for a in ('xMin', 'xMax', 'yMin', 'yMax', 'zMin', 'zMax')):
                return (
                    (float(h.xMin), float(h.xMax)),
                    (float(h.yMin), float(h.yMax)),
                    (float(h.zMin), float(h.zMax)),
                )
        except Exception:
            pass
        try:
            st = self.status.stat
            st.poll()
            ax = getattr(st, 'axis', None)
            if ax and len(ax) >= 3:
                return (
                    (float(ax[0]['min_position_limit']), float(ax[0]['max_position_limit'])),
                    (float(ax[1]['min_position_limit']), float(ax[1]['max_position_limit'])),
                    (float(ax[2]['min_position_limit']), float(ax[2]['max_position_limit'])),
                )
        except Exception:
            pass
        return ((0.0, 1220.0), (0.0, 1220.0), (0.0, 100.0))

    def _current_machine_xy(self):
        try:
            if hasattr(self.status, 'get_position'):
                pos = self.status.get_position()[0]
                return (float(pos[0]), float(pos[1]))
        except Exception:
            pass
        try:
            st = self.status.stat
            st.poll()
            p = getattr(st, 'actual_position', None) or getattr(st, 'position', None)
            if p and len(p) >= 2:
                return (float(p[0]), float(p[1]))
        except Exception:
            pass
        return (0.0, 0.0)

    def _get_cc_button(self):
        cc_name = getattr(self.h, 'ccButton', '')
        if not cc_name or not isinstance(cc_name, str):
            return None
        w = getattr(self.h, 'w', None)
        if w is None:
            return None
        try:
            return w[cc_name]
        except Exception:
            return getattr(w, cc_name, None)

    def _idle_change_tip(self):
        if not self._can_idle_change_tip():
            msg = 'CHANGE TIP requires machine ON, homed, and stationary'
            self._status_msg(msg)
            self._log(msg)
            return False

        try:
            st = self.status.stat
            st.poll()
            prog_units = int(getattr(st, 'program_units', 2) or 2)
        except Exception:
            prog_units = 2

        move = compute_idle_cc_move(
            cc_parm=getattr(self.h, 'ccParm', ''),
            cur_pos_xy=self._current_machine_xy(),
            limits_xyz=self._machine_limits_xyz(),
            units=str(getattr(self.h, 'units', 'mm') or 'mm'),
            program_units=prog_units,
            units_per_mm=float(getattr(self.h, 'unitsPerMm', 1.0) or 1.0),
            max_offset=float(self._pin('plasmac.max-offset', 0.0) or 0.0),
            feed=self._idle_cc_feed(),
        )
        if not move.get('ok'):
            err = move.get('error', 'CHANGE TIP target out of soft limits')
            self._status_msg(err, 8000)
            self._log(err)
            return False

        du = move['disp_unit']
        fmt = '{:.3f}' if du == 'in' else '{:.1f}'
        target_txt = 'X{} Y{} {} (safe Z {} {})'.format(
            fmt.format(move['disp_x']),
            fmt.format(move['disp_y']),
            du,
            fmt.format(move['disp_z']),
            du,
        )
        self._idle_cc_moving = True
        self._idle_cc_target_text = target_txt
        self._idle_tip_recorded = False
        self._idle_panel_dismissed = False
        self._idle_cc_arrived = False
        btn = self._get_cc_button()
        if btn is not None:
            try:
                btn.setEnabled(False)
            except Exception:
                pass

        msg = 'CHANGE TIP: moving to {} — no automatic return'.format(target_txt)
        self._status_msg(msg, 8000)
        self._log(msg)
        try:
            self.action.CALL_MDI(move['z_cmd'])
            self.action.CALL_MDI(move['xy_cmd'])
        except Exception as e:
            self._idle_cc_moving = False
            err = 'CHANGE TIP move error: {}'.format(e)
            self._status_msg(err, 8000)
            self._log(err)
            return False
        return True

    # ------------------------------------------------------ CP-63 jog-speed feed
    def _current_jog_speed(self):
        """Current jog speed in machine units per minute, or None if unreadable."""
        val = None
        try:
            if hasattr(self.status, 'get_jograte'):
                val = float(self.status.get_jograte())
        except Exception:
            val = None
        if val is None or val <= 0:
            try:
                sl = getattr(self.h.w, 'jog_slider', None)
                if sl is not None:
                    val = float(sl.value())
            except Exception:
                val = None
        if val is None or val <= 0:
            return None
        mx = _read_ini_max_velocity_per_min(os.environ.get('INI_FILE_NAME', ''))
        if mx and val > mx:
            val = mx
        return val

    def _apply_jog_feed_to_cc_parm(self):
        """Put the current jog speed into h.ccParm (F value) before a stock consumable change.

        Returns the previous ccParm so it can be restored, or None if nothing changed.
        """
        feed = self._current_jog_speed()
        if feed is None:
            return None
        try:
            old = getattr(self.h, 'ccParm', None)
            self.h.ccParm = _replace_cc_feed(old or '', feed)
            self._log('CHANGE TIP feed {:.0f} (current jog speed)'.format(feed))
            return old if old is not None else ''
        except Exception as e:
            self._log('CHANGE TIP jog-speed feed error: {}'.format(e))
            return None

    def _restore_cc_parm(self, old):
        if old is None:
            return
        try:
            self.h.ccParm = old
        except Exception:
            pass

    def _idle_cc_feed(self):
        """Idle CHANGE TIP XY feed (machine units/min): jog speed, else the ccParm F value."""
        feed = self._current_jog_speed()
        if feed is not None:
            return feed
        try:
            _x, _y, f = parse_cc_params(getattr(self.h, 'ccParm', ''))
            return f if f and f > 0 else None
        except Exception:
            return None

    def _stock_change_consumables(self, state):
        """Call stock change_consumables; outbound moves use the current jog speed."""
        if self._orig_change_consumables is None:
            return None
        if self._changing():
            # Return move: stock plasmac keeps the speed latched when the change
            # started, so nothing to change here.
            return self._orig_change_consumables(state)
        old = self._apply_jog_feed_to_cc_parm()
        try:
            return self._orig_change_consumables(state)
        finally:
            self._restore_cc_parm(old)

    def _change_consumables_wrapper(self, state):
        if not state:
            return None
        if self._paused() or self._changing():
            return self._stock_change_consumables(state)
        if self._idle():
            return self._idle_change_tip()
        msg = 'CHANGE TIP unavailable while running — pause or wait for idle'
        self._status_msg(msg, 5000)
        return None

    def _update_cc_button(self):
        btn = self._get_cc_button()
        if btn is None:
            return
        if self._idle_cc_moving and self._idle() and not self._is_in_motion():
            self._idle_cc_moving = False
            self._idle_cc_arrived = True
            if self._idle_cc_target_text:
                self._status_msg('At CHANGE TIP position {} — swap tip when ready'.format(
                    self._idle_cc_target_text), 6000)
                self._idle_cc_target_text = ''
        try:
            if btn.styleSheet() != _CC_BUTTON_AMBER_QSS:
                btn.setStyleSheet(_CC_BUTTON_AMBER_QSS)
        except Exception:
            pass
        if self._changing():
            # Keep stock paused consumable-change enable/disable state while parked/returning.
            return
        try:
            if self._paused():
                want_enabled = self._can_change_consumables() and not self._is_in_motion()
            elif self._idle():
                want_enabled = self._can_idle_change_tip() and not self._idle_cc_moving
            else:
                want_enabled = False
            if btn.isEnabled() != want_enabled:
                btn.setEnabled(want_enabled)
        except Exception:
            pass

    # ------------------------------------------------- installed consumable set
    def _installed_set_pref_key(self):
        return '{} {}'.format(PREF_INSTALLED_SET, _machine_id())

    def installed_set(self):
        """Return installed consumable set id for the active machine, or ''."""
        try:
            p = self._prefs()
            if p is not None:
                pk = self._installed_set_pref_key()
                if self._pref_has(p, pk):
                    val = str(p.getpref(pk, '', str, PREFS_SECTION) or '').strip()
                    if val in CONSUMABLE_SETS:
                        return val
                # Backward compatibility for existing Powermax 45XP installs
                if _machine_id() == 'powermax45xp' and self._pref_has(p, PREF_INSTALLED_SET):
                    val = str(p.getpref(PREF_INSTALLED_SET, '', str, PREFS_SECTION) or '').strip()
                    if val in CONSUMABLE_SETS:
                        return val
        except Exception:
            pass
        return ''

    def _effective_tracking_set(self):
        sid = self.installed_set()
        if sid in CONSUMABLE_SETS:
            return sid
        return CONSUMABLE_SET_ORDER[0] if CONSUMABLE_SET_ORDER else 'std_45a'

    def set_installed_set(self, set_id, reason=''):
        if set_id not in CONSUMABLE_SETS:
            return
        # Flush any live HAL usage to the previously active set BEFORE switching!
        self._absorb_pin_deltas()
        prev_id = self.installed_set()
        try:
            p = self._prefs()
            if p is not None:
                p.putpref(self._installed_set_pref_key(), set_id, str, PREFS_SECTION)
                if _machine_id() == 'powermax45xp':
                    p.putpref(PREF_INSTALLED_SET, set_id, str, PREFS_SECTION)
        except Exception:
            pass
        if prev_id != set_id:
            self._persist_set_totals()
            self._wear_last_text = None
            self._wear_last_mode = None
            self._wear_tripped = False
        cs = CONSUMABLE_SETS[set_id]
        suffix = ' ({})'.format(reason) if reason else ''
        self._log('Installed consumables set to {} (nozzle {}){}'.format(
            cs['name'], cs['nozzle'], suffix))
        try:
            self._update_wear()
        except Exception:
            pass

    # --------------------------------------------- per-set wear totals storage
    def _set_pref_key(self, set_id, stat_name):
        return 'Set {} {} {}'.format(_machine_id(), set_id, stat_name)

    def flush_before_switch(self):
        """Flush live HAL counters to the outgoing machine's active set before switching."""
        try:
            self._absorb_pin_deltas()
            self._persist_set_totals()
        except Exception:
            pass

    def reload_profile(self, profile=None):
        """Reload consumable sets, wear limits, and per-set totals for a new machine profile."""
        reload_profile(profile)
        self._init_per_set_totals()
        self._wear_last_text = None
        self._wear_last_mode = None
        self._wear_tripped = False
        try:
            self._update_wear()
        except Exception:
            pass

    def _empty_totals(self):
        return {key: (0 if kind == 'int' else 0.0) for key, _n, _pin, _sk, kind in CONSUMABLE_STATS}

    def _init_per_set_totals(self):
        """Load per-set totals from PREFS, migrating legacy single totals once."""
        p = None
        try:
            p = self._prefs()
        except Exception:
            p = None

        self._set_totals = {}
        for sid in CONSUMABLE_SET_ORDER:
            self._set_totals[sid] = self._empty_totals()

        migrated = False
        if p is not None:
            try:
                migrated = bool(int(p.getpref(PREF_PER_SET_MIGRATED, 0, int, PREFS_SECTION)))
            except Exception:
                migrated = False

            for sid in CONSUMABLE_SET_ORDER:
                for key, name, _pin, _sk, kind in CONSUMABLE_STATS:
                    pk = self._set_pref_key(sid, name)
                    if self._pref_has(p, pk):
                        try:
                            val = float(p.getpref(pk, 0.0, float, PREFS_SECTION))
                            self._set_totals[sid][key] = max(0, int(round(val))) if kind == 'int' else max(0.0, val)
                        except Exception:
                            pass

            if not migrated and _machine_id() == 'powermax45xp':
                target_sid = self._effective_tracking_set()
                has_any_per_set = any(
                    self._set_totals[sid][k] > 0
                    for sid in CONSUMABLE_SET_ORDER
                    for k in self._set_totals[sid]
                )
                if not has_any_per_set:
                    for key, name, _pin, sk, kind in CONSUMABLE_STATS:
                        val = 0.0
                        try:
                            if getattr(self.h, 'statsSaved', None) and sk in self.h.statsSaved:
                                val = float(self.h.statsSaved.get(sk, 0) or 0)
                            elif p.has_option('STATISTICS', name):
                                val = float(p.getpref(name, 0.0, float, 'STATISTICS') or 0)
                        except Exception:
                            val = 0.0
                        if val > 0:
                            self._set_totals[target_sid][key] = int(round(val)) if kind == 'int' else float(val)
                try:
                    p.putpref(PREF_PER_SET_MIGRATED, 1, int, PREFS_SECTION)
                except Exception:
                    pass
                self._persist_set_totals()

        # Initialize HAL pin checkpoint from current live pins so pre-existing
        # job counters aren't double-counted on startup.
        for key, _name, pin, _sk, _kind in CONSUMABLE_STATS:
            try:
                self._pin_checkpoint[key] = max(0.0, float(self._pin(pin, 0) or 0))
            except Exception:
                self._pin_checkpoint[key] = 0.0

    def _persist_set_totals(self, set_id=None):
        p = None
        try:
            p = self._prefs()
        except Exception:
            p = None
        if p is None:
            return
        targets = [set_id] if (set_id and set_id in self._set_totals) else list(self._set_totals.keys())
        for sid in targets:
            totals = self._set_totals.get(sid) or {}
            for key, name, _pin, _sk, kind in CONSUMABLE_STATS:
                pk = self._set_pref_key(sid, name)
                val = totals.get(key, 0)
                try:
                    if kind == 'int':
                        p.putpref(pk, int(round(val)), int, PREFS_SECTION)
                    else:
                        p.putpref(pk, '{:.3f}'.format(float(val)), float, PREFS_SECTION)
                except Exception:
                    pass
        self._totals_dirty = False
        self._last_persist_mono = time.monotonic()

    def _absorb_pin_deltas(self):
        """Attribute any newly accumulated HAL pin usage to the currently installed set."""
        active_sid = self._effective_tracking_set()
        if active_sid not in self._set_totals:
            self._set_totals[active_sid] = self._empty_totals()
        totals = self._set_totals[active_sid]
        changed = False
        for key, _name, pin, _sk, kind in CONSUMABLE_STATS:
            live = max(0.0, float(self._pin(pin, 0) or 0))
            prev = float(self._pin_checkpoint.get(key, 0.0))
            if live + 1e-6 < prev:
                # HAL job pin reset for a new job.
                delta = live
            else:
                delta = max(0.0, live - prev)
            self._pin_checkpoint[key] = live
            if delta > 1e-6:
                if kind == 'int':
                    totals[key] = int(round(totals[key] + delta))
                else:
                    totals[key] = float(totals[key]) + delta
                changed = True
        if changed:
            self._totals_dirty = True
        return changed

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
        """Apply profile air-dimpling height & spotting time without altering materials_box."""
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
        """Restore saved cutting pierce height if still on the original material."""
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

    def _restore_original_material(self, reason=''):
        """Restore original cutting material if a temporary marking material (>= 1000000) is active."""
        cur_num = self._current_material_num()
        if cur_num < 1000000:
            return False
        target = self._saved_material_num
        if target is None or target >= 1000000:
            target = self._last_real_material_num
        if target is None or target >= 1000000:
            if self._active_program_info and self._active_program_info.get('orig_material_num') is not None:
                target = self._active_program_info['orig_material_num']
        if target is None or target >= 1000000:
            return False
        ok = self._select_material_num(target)
        if ok:
            suffix = ' ({})'.format(reason) if reason else ''
            self._log('Restored cutting material #{:05d}{}'.format(int(target), suffix))
        return ok

    # --------------------------------------------------------------- baseline (legacy compat)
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

    def current_totals(self, set_id=None):
        """Consumable totals for set_id (or currently installed set), including live job usage."""
        self._absorb_pin_deltas()
        sid = set_id if (set_id in CONSUMABLE_SETS) else self._effective_tracking_set()
        raw = self._set_totals.get(sid) or self._empty_totals()
        out = {}
        for key, _name, _pin, _sk, kind in CONSUMABLE_STATS:
            val = raw.get(key, 0)
            out[key] = max(0, int(round(val))) if kind == 'int' else max(0.0, float(val))
        return out

    def _length_text(self, value):
        div = float(getattr(self.h, 'statsDivisor', 1) or 1)
        unit = 'm' if div == 1000 else 'in'
        return '{:.2f} {}'.format(value / div, unit)

    def totals_lines(self, set_id=None):
        t = self.current_totals(set_id=set_id)
        return [
            ('Pierce count', '{:d}'.format(int(t['pierce']))),
            ('Torch on time', _hms(t['torch'])),
            ('Cut time', _hms(t['cut'])),
            ('Cut length', self._length_text(t['length'])),
        ]

    def _set_usage_summary(self, set_id):
        t = self.current_totals(set_id=set_id)
        return '{} | {} pierces'.format(_hms(t['torch']), int(t['pierce']))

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

    def wear_status(self, set_id=None):
        """Consumable usage against wear limits for set_id (or installed set)."""
        t = self.current_totals(set_id=set_id)
        torch_limit, pierce_limit = self._wear_limits()
        torch_over = torch_limit > 0 and t['torch'] >= torch_limit - 1e-6
        pierce_over = pierce_limit > 0 and int(t['pierce']) >= pierce_limit
        return {
            'set_id': set_id if (set_id in CONSUMABLE_SETS) else self._effective_tracking_set(),
            'torch': float(t['torch']), 'torch_limit': torch_limit, 'torch_over': torch_over,
            'pierce': int(t['pierce']), 'pierce_limit': pierce_limit, 'pierce_over': pierce_over,
            'over': bool(torch_over or pierce_over),
        }

    def wear_warning_lines(self, st=None, set_id=None):
        st = st or self.wear_status(set_id=set_id)
        if not st['over']:
            return []
        cs = consumable_set_info(st.get('set_id'))
        who = cs['name'] if cs else 'Consumables'
        lines = ['WARNING: {} passed the wear limit.'.format(who)]
        if st['torch_limit'] > 0:
            lines.append('Torch on time  {} / {}{}'.format(
                _hms(st['torch']), _hms(st['torch_limit']), '  (over)' if st['torch_over'] else ''))
        if st['pierce_limit'] > 0:
            lines.append('Pierce count   {} / {}{}'.format(
                st['pierce'], st['pierce_limit'], '  (over)' if st['pierce_over'] else ''))
        lines.append('Install a new tip and choose NEW TIP (RESET TOTALS) when ready.')
        return lines

    def _wear_usage_text(self, st):
        """'used/limit' part of the status-bar TIP readout ('' if no limits)."""
        if st['torch_limit'] > 0:
            text = '{}/{}'.format(_hm(st['torch']), _hm(st['torch_limit']))
            if st['pierce_limit'] > 0 and st['pierce_over'] and not st['torch_over']:
                text += ' P{}/{}'.format(st['pierce'], st['pierce_limit'])
            return text
        if st['pierce_limit'] > 0:
            return 'P{}/{}'.format(st['pierce'], st['pierce_limit'])
        return ''

    def _wear_indicator_text(self, st):
        usage = self._wear_usage_text(st)
        return 'TIP ' + usage if usage else ''

    # CP-68: the status-bar readout also names the installed consumable set.
    _TIP_LABEL_MAX_PX = 380

    @staticmethod
    def _short_set_name(name):
        """Short form of a consumable set name for the status bar."""
        import re
        s = str(name or '')
        s = re.sub(r'\s*\([^)]*\)', '', s)          # '1.0 mm Tip (45-50 A)' -> '1.0 mm Tip'
        s = s.replace(' / Dimpling', '')             # 'Marking / Dimpling' -> 'Marking'
        s = re.sub(r'\bStandard\b', 'Std', s)        # 'Standard 45A' -> 'Std 45A'
        return s.strip() or str(name or '')

    def _tip_label_text(self, st, lbl=None):
        """Status-bar text, e.g. 'TIP: Marking / Dimpling 0:12/3:00' or 'TIP: not set'."""
        usage = self._wear_usage_text(st)
        sid = self.installed_set()
        cs = consumable_set_info(sid) if sid else None
        if not cs:
            return 'TIP: not set' + (' ' + usage if usage else '')
        name = str(cs.get('name') or sid)
        text = 'TIP: {}{}'.format(name, ' ' + usage if usage else '')
        try:
            if lbl is not None:
                fm = lbl.fontMetrics()
                if fm.horizontalAdvance(text) + 14 > self._TIP_LABEL_MAX_PX:
                    short = self._short_set_name(name)
                    text = 'TIP: {}{}'.format(short, ' ' + usage if usage else '')
        except Exception:
            pass
        return text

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

            sb.addPermanentWidget(sep)
            sb.addPermanentWidget(lbl)
            self._wear_label = lbl
            self._wear_ui_ready = True
            return True
        except Exception:
            return False

    def _update_wear(self):
        st = self.wear_status()
        if not self._ensure_wear_ui():
            return
        lbl = self._wear_label
        text = self._tip_label_text(st, lbl)
        if not text:
            lbl.hide()
            return
        lbl.show()
        if text != self._wear_last_text:
            lbl.setText(text)
            self._wear_last_text = text
        sid_now = self.installed_set()
        cs = consumable_set_info(sid_now) if sid_now else None
        if cs:
            lbl.setToolTip('Installed tip: {} — Torch: {} / {} | Pierces: {}'.format(
                cs['name'], _hms(st['torch']), _hms(st['torch_limit']), st['pierce']))
        else:
            lbl.setToolTip('No installed tip is recorded yet. It is recorded at CHANGE TIP or CYCLE START.')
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
    def reset_consumables(self, reason, set_id=None):
        """Reset wear totals for ONLY the given (or currently installed) consumable set."""
        self._absorb_pin_deltas()
        sid = set_id if (set_id in CONSUMABLE_SETS) else self._effective_tracking_set()
        before = self.totals_lines(set_id=sid)
        self._set_totals[sid] = self._empty_totals()
        self._persist_set_totals(set_id=sid)
        self._wear_last_text = None
        self._wear_last_mode = None
        self._wear_tripped = False
        cs = consumable_set_info(sid)
        who = cs['name'] if cs else sid
        self._log('Consumable life reset for {} ({}) - was: {}'.format(
            who, reason, ', '.join('{} {}'.format(n, v) for n, v in before)))
        try:
            self._update_wear()
        except Exception:
            pass

    def _correct_saved_totals(self):
        """Flush live HAL pin deltas to per-set totals when QtPlasmaC saves statistics."""
        self._absorb_pin_deltas()
        self._persist_set_totals()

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
        _prepare_tip_dialog(dlg)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(10)

        t = QLabel(title, dlg)
        t.setObjectName('arcrunner_tip_title')
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        return dlg, lay

    def _center_and_raise(self, dlg):
        from PyQt5.QtWidgets import QApplication
        try:
            dlg.adjustSize()
        except Exception:
            pass
        geo = None
        parent = getattr(self.h, 'w', None)
        if parent is not None and hasattr(parent, 'geometry'):
            try:
                pg = parent.geometry()
                if pg.width() >= 320 and pg.height() >= 240:
                    geo = pg
            except Exception:
                geo = None
        if geo is None:
            try:
                app = QApplication.instance()
                scr = app.primaryScreen() if app is not None else None
                if scr is not None:
                    geo = scr.availableGeometry()
            except Exception:
                geo = None
        if geo is not None:
            try:
                x = geo.x() + max(0, (geo.width() - dlg.width()) // 2)
                y = geo.y() + max(0, (geo.height() - dlg.height()) // 2)
                dlg.move(x, y)
            except Exception:
                pass
        try:
            dlg.raise_()
            dlg.activateWindow()
        except Exception:
            pass

    def _exec_dialog(self, dlg):
        from PyQt5.QtCore import QTimer
        _finish_tip_dialog(dlg)
        self._center_and_raise(dlg)
        try:
            QTimer.singleShot(0, lambda: self._center_and_raise(dlg))
            # Make sure the dialog is painted solid once it is on screen.
            QTimer.singleShot(0, lambda: self._force_repaint(dlg))
            QTimer.singleShot(120, lambda: self._force_repaint(dlg))
        except Exception:
            pass
        return dlg.exec_()

    def _force_repaint(self, dlg):
        try:
            if not dlg.isVisible():
                return
            _fit_tip_dialog_buttons(dlg)
            dlg.update()
            dlg.repaint()
            for ch in dlg.children():
                try:
                    if hasattr(ch, 'isWidgetType') and ch.isWidgetType() and ch.isVisible():
                        ch.update()
                except RuntimeError:
                    pass
        except RuntimeError:
            pass
        except Exception:
            pass

    def _add_mismatch_or_match_banner(self, lay, dlg, required_set_id, installed_id):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel

        req = consumable_set_info(required_set_id) or _fallback_consumable_set()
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

    def _add_wear_and_stats(self, lay, dlg, set_id=None):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel

        sid = set_id if (set_id in CONSUMABLE_SETS) else self._effective_tracking_set()
        cs = consumable_set_info(sid)
        who = cs['name'] if cs else 'Current'

        try:
            wear_lines = self.wear_warning_lines(set_id=sid)
        except Exception:
            wear_lines = []
        wl = None
        if wear_lines:
            wl = QLabel('\n'.join(wear_lines), dlg)
            wl.setObjectName('arcrunner_tip_wear')
            wl.setAlignment(Qt.AlignCenter)
            wl.setWordWrap(True)
            lay.addWidget(wl)

        head = QLabel('{} — saved tip totals'.format(who), dlg)
        head.setAlignment(Qt.AlignCenter)
        lines = self.totals_lines(set_id=sid)
        stats = QLabel('\n'.join('{:<15}{:>12}'.format(n, v) for n, v in lines), dlg)
        stats.setObjectName('arcrunner_tip_stats')
        lay.addWidget(head)
        lay.addWidget(stats)
        return head, stats

    def _ask_consumable_set(self, title, prompt, recommended_id=None, current_id=None, allow_cancel=True):
        """Modal touch picker showing each consumable set's part numbers and saved usage."""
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
            usage = self._set_usage_summary(sid)
            text = '{}{}   ({})\n{}\n{}'.format(
                cs['name'], tag_str, usage, cs['parts_line1'], cs['parts_line2'])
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
            self._exec_dialog(dlg)
        finally:
            self._dialog_open = False
        return result['value']

    def _ask_cycle_start(self, prog_info):
        """Show CYCLE START dialog with job setup, mismatch warning, per-set stats, and tip choice."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel, QPushButton, QHBoxLayout

        phase = prog_info['initial_phase']
        next_phase = prog_info['phases'][1] if len(prog_info['phases']) > 1 else None
        installed = self.installed_set()

        dlg, lay = self._new_dialog('CYCLE START')

        # Prominent plasma amperage reminder (Cut Amps of the first cut material).
        try:
            amps_text = plasma_amps_reminder_text(self._reminder_cut_amps(), _machine_name())
        except Exception:
            amps_text = plasma_amps_reminder_text(None)
        amps_lbl = QLabel(amps_text, dlg)
        amps_lbl.setObjectName('arcrunner_tip_amps')
        amps_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(amps_lbl)

        sec = QLabel('JOB SETUP ({})'.format(_machine_name().upper()), dlg)
        sec.setObjectName('arcrunner_tip_section')
        sec.setAlignment(Qt.AlignCenter)
        lay.addWidget(sec)

        setup_lbl = QLabel(_format_phase_setup_text(phase, next_phase=next_phase), dlg)
        setup_lbl.setObjectName('arcrunner_tip_setup')
        lay.addWidget(setup_lbl)

        self._add_mismatch_or_match_banner(lay, dlg, phase['set_id'], installed)
        self._add_wear_and_stats(lay, dlg, set_id=installed or None)

        q = QLabel('Was the tip changed or swapped before this job?', dlg)
        q.setAlignment(Qt.AlignCenter)
        q.setWordWrap(True)
        lay.addWidget(q)

        buttons = (
            ('NEW TIP\n(RESET TOTALS)', 'new_tip'),
            ('SWAPPED TIP\n(KEEP TOTALS)', 'swap_tip'),
            ('SAME TIP\n(KEEP TOTALS)', 'no'),
            ('CANCEL', 'cancel'),
        )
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

        # Default focus on SAME TIP (safe, keeps totals); Escape / close = CANCEL.
        btns[2].setDefault(True)
        btns[2].setFocus(Qt.OtherFocusReason)
        self._dialog_open = True
        try:
            self._exec_dialog(dlg)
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
        b_go.setObjectName('arcrunner_tip_motion')  # CP-69: starts the job, so amber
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
        row.addWidget(b_cancel)
        row.addWidget(b_go)
        row.addStretch(1)
        lay.addLayout(row)

        b_cancel.setDefault(True)
        b_cancel.setFocus(Qt.OtherFocusReason)
        self._dialog_open = True
        try:
            self._exec_dialog(dlg)
        finally:
            self._dialog_open = False
        return result['value']

    def _ask_after_tip_change(self, recommended_id=None, title='TIP CHANGE', prompt=None):
        """Single touch dialog: select installed set (showing saved usage) + SAME TIP vs NEW TIP."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QButtonGroup, QLabel, QPushButton, QHBoxLayout

        dlg, lay = self._new_dialog(title)

        q_txt = prompt or (
            'The torch is back from the tip change.\n'
            'Check the tip in the torch. If a recommended set is shown, it is already selected.\n'
            'If you fitted a brand-new tip, press NEW TIP (RESET TOTALS).\n'
            'If you refitted the same tip, press SAME TIP (KEEP TOTALS).'
        )
        q = QLabel(q_txt, dlg)
        q.setAlignment(Qt.AlignCenter)
        q.setWordWrap(True)
        lay.addWidget(q)

        # CP-63: prominent reminder of which tip the next step needs.
        if recommended_id in CONSUMABLE_SETS:
            ph_name, info_sid, amps_txt = self._next_tip_info()
            if info_sid != recommended_id:
                ph_name, amps_txt = '', ''
            lines = _install_info_lines(ph_name, recommended_id, amps_txt)
            if lines:
                nxt = QLabel('\n'.join(lines), dlg)
                nxt.setObjectName('arcrunner_tip_next')
                nxt.setAlignment(Qt.AlignCenter)
                lay.insertWidget(1, nxt)

        current_id = self.installed_set()
        selected = {'set_id': None}
        choice_buttons = {}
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
            usage = self._set_usage_summary(sid)
            text = '{}{}   ({})\n{}\n{}'.format(
                cs['name'], tag_str, usage, cs['parts_line1'], cs['parts_line2'])
            b = QPushButton(text, dlg)
            b.setObjectName('arcrunner_tip_choice')
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.NoFocus)
            b.setDefault(False)
            group.addButton(b)
            def _toggled(checked, v=sid):
                if checked:
                    selected['set_id'] = v
                    _sync_action_buttons()
            b.toggled.connect(_toggled)
            lay.addWidget(b)
            choice_buttons[sid] = b
            if sid == recommended_id:
                b.setProperty('recommended', True)

        head_lbl, stats_lbl = self._add_wear_and_stats(lay, dlg, set_id=current_id or None)

        hint = QLabel('Tap the installed consumable set above to continue.', dlg)
        hint.setObjectName('arcrunner_tip_note')
        hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(hint)

        row = QHBoxLayout()
        row.addStretch(1)
        result = {'action': 'cancel'}
        b_keep = QPushButton('SAME TIP\n(KEEP TOTALS)', dlg)
        b_reset = QPushButton('NEW TIP\n(RESET TOTALS)', dlg)
        b_cancel = QPushButton('CANCEL', dlg)
        for btn in (b_keep, b_reset, b_cancel):
            btn.setAutoDefault(False)
            btn.setDefault(False)
        def _keep(_checked=False):
            result['action'] = 'keep'
            dlg.accept()
        def _reset(_checked=False):
            result['action'] = 'reset'
            dlg.accept()
        def _cancel(_checked=False):
            result['action'] = 'cancel'
            dlg.reject()
        b_keep.clicked.connect(_keep)
        b_reset.clicked.connect(_reset)
        b_cancel.clicked.connect(_cancel)
        row.addWidget(b_cancel)
        row.addWidget(b_reset)
        row.addWidget(b_keep)
        row.addStretch(1)
        lay.addLayout(row)

        def _sync_action_buttons():
            sid = selected['set_id']
            has_set = sid in CONSUMABLE_SETS
            b_reset.setEnabled(has_set)
            b_keep.setEnabled(has_set)
            hint.setVisible(not has_set)
            if has_set:
                cs = CONSUMABLE_SETS[sid]
                head_lbl.setText('{} — saved tip totals'.format(cs['name']))
                lines = self.totals_lines(set_id=sid)
                stats_lbl.setText('\n'.join('{:<15}{:>12}'.format(n, v) for n, v in lines))

        # CP-63: preselect the recommended set so only NEW TIP / SAME TIP is needed.
        if recommended_id in choice_buttons:
            choice_buttons[recommended_id].setChecked(True)
        _sync_action_buttons()
        b_keep.setDefault(True)

        self._dialog_open = True
        try:
            self._exec_dialog(dlg)
        finally:
            self._dialog_open = False
        if result['action'] == 'cancel':
            return None, 'cancel'
        return selected['set_id'], result['action']

    def _ask_transition_dialog(self, tr):
        """Pause dialog between phases (consumables, gas, and/or amps). Zero automatic motion."""
        from PyQt5.QtCore import Qt, QTimer
        from PyQt5.QtWidgets import QLabel, QPushButton, QHBoxLayout

        from_phase = tr['from_phase']
        to_phase = tr['to_phase']
        needs_tip = bool(tr.get('needs_tip_change', True))
        needs_gas = bool(tr.get('needs_gas_change', False))
        to_title = _transition_title(tr)
        dlg, lay = self._new_dialog(to_title)

        # Prominent plasma amperage reminder for the upcoming phase.
        try:
            amps_val = to_phase.get('amps')
            if to_phase.get('kind') == 'cut' and not _positive_amps(amps_val):
                amps_val = self._reminder_cut_amps()
            amps_text = plasma_amps_reminder_text(amps_val, _machine_name())
        except Exception:
            amps_text = plasma_amps_reminder_text(None, '')
        amps_lbl = QLabel(amps_text, dlg)
        amps_lbl.setObjectName('arcrunner_tip_amps')
        amps_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(amps_lbl)

        from_short = from_phase.get('short_label') or from_phase['label'].split(' (', 1)[0]
        to_short = to_phase.get('short_label') or to_phase['label']
        intro = QLabel(
            '{} complete. Machine is paused — no automatic motion.\n'
            'Before {}, set up the {}:'.format(
                from_short, to_short.lower(), _machine_name()),
            dlg)
        intro.setAlignment(Qt.AlignCenter)
        intro.setWordWrap(True)
        lay.addWidget(intro)

        setup_lbl = QLabel(_format_phase_setup_text(to_phase, show_gas=needs_gas or to_phase.get('kind') == 'mark'), dlg)
        setup_lbl.setObjectName('arcrunner_tip_setup')
        lay.addWidget(setup_lbl)

        installed = self.installed_set()
        self._add_mismatch_or_match_banner(lay, dlg, to_phase['set_id'], installed)
        banner = lay.itemAt(lay.count() - 1).widget()

        loc = self._cc_location_text()
        if needs_tip:
            note_txt = (
                'Amber buttons move the machine. CHANGE TIP moves the torch to {}.\n'
                'CONTINUE resumes the program.'.format(loc)
            )
        else:
            note_txt = (
                'No consumable swap needed for this step.\n'
                'Amber button moves the machine: CONTINUE resumes the program.'
            )
        note = QLabel(note_txt, dlg)
        note.setObjectName('arcrunner_tip_note')
        note.setAlignment(Qt.AlignCenter)
        note.setWordWrap(True)
        lay.addWidget(note)

        result = {'value': 'stay_paused'}
        b_cc = None

        # Row 1: Tip-change actions (ONLY when consumable set changes)
        if needs_tip:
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
            b_cc._ar_connected = True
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
        b_cont = QPushButton('CONTINUE TO {}\n(MOVES MACHINE / RESUMES)'.format(to_short.upper()), dlg)
        b_cont.setObjectName('arcrunner_tip_motion')
        b_cont.setAutoDefault(False)
        b_cont.setDefault(False)
        def _cont(_checked=False):
            result['value'] = 'continue'
            dlg.accept()
        b_cont.clicked.connect(_cont)
        b_stay = QPushButton('STAY PAUSED', dlg)
        b_stay.setAutoDefault(False)
        b_stay.setDefault(False)
        def _stay(_checked=False):
            result['value'] = 'stay_paused'
            dlg.reject()
        b_stay.clicked.connect(_stay)
        # STAY PAUSED (no motion) on the left, CONTINUE (primary) on the right.
        row2.addWidget(b_stay)
        row2.addWidget(b_cont)
        row2.addStretch(1)
        lay.addLayout(row2)

        # Default focus is always STAY PAUSED, which never moves the machine.
        b_stay.setDefault(True)
        b_stay.setFocus(Qt.OtherFocusReason)

        timer = None
        if b_cc is not None:
            timer = QTimer(dlg)
            timer.timeout.connect(lambda: b_cc.setEnabled(self._can_change_consumables()))
            timer.start(200)

        park_timer = None
        if b_cc is not None:
            bh = {'w': banner}
            hide_list = [intro, setup_lbl, banner, note]
            def _refresh_banner():
                old_b = bh['w']
                idx = lay.indexOf(old_b)
                lay.removeWidget(old_b)
                old_b.hide()
                old_b.setParent(None)
                old_b.deleteLater()
                self._add_mismatch_or_match_banner(lay, dlg, to_phase['set_id'], self.installed_set())
                nb = lay.itemAt(lay.count() - 1).widget()
                lay.removeWidget(nb)
                lay.insertWidget(idx, nb)
                bh['w'] = nb
                if old_b in hide_list:
                    hide_list[hide_list.index(old_b)] = nb
            park_timer = self._setup_transition_park(dlg, lay, tr, {
                'b_cc': b_cc, 'b_rec': b_rec, 'b_cont': b_cont,
                'hide_in_record': hide_list,
                'refresh_banner': _refresh_banner,
            })
            if timer is not None:
                timer.stop()

        self._dialog_open = True
        try:
            self._exec_dialog(dlg)
        finally:
            if timer is not None:
                timer.stop()
            if park_timer is not None:
                park_timer.stop()
            self._dialog_open = False
            self._transition_dialog_open = False
            st = getattr(dlg, '_ar_park_state', None)
            if st is not None and st.get('recorded'):
                # The installed tip was already recorded inside this window.
                self._cc_prompt_pending = False
            if st is not None and self._changing() and not self._park_panel_visible():
                # Window closed while the torch is still parked: keep instructions up.
                self._paused_panel_shown = True
                self._show_park_panel('paused')
        return result['value']

    def _show_transition_dialog(self, tr):
        """Drive the phase-transition pause loop until operator moves torch, resumes, or stays paused."""
        to_phase = tr['to_phase']
        self._current_transition = tr
        # Flush usage from the completed phase to its consumable set right away.
        self._absorb_pin_deltas()
        self._persist_set_totals()
        if to_phase.get('kind') != 'dimple':
            # Restore dimple pierce height before marking or cutting begins.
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
                continue
            if choice == 'already_changed':
                picked, action = self._ask_after_tip_change(
                    recommended_id=to_phase['set_id'],
                    title='INSTALLED CONSUMABLES',
                    prompt=('Check the tip in the torch. The recommended set is already selected.\n'
                            'If you fitted a brand-new tip, press NEW TIP (RESET TOTALS).\n'
                            'If you refitted the same tip, press SAME TIP (KEEP TOTALS).'),
                )
                if picked in CONSUMABLE_SETS:
                    self.set_installed_set(picked, 'phase transition')
                    if action == 'reset':
                        self.reset_consumables('phase transition', set_id=picked)
                continue
            if choice == 'continue':
                if tr['from_phase'].get('kind') == 'dimple':
                    self._restore_pierce_height('dimpling -> ' + to_phase.get('kind', 'next'))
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
        a = ()
        k = {}
        h = self.h
        try:
            idle = self._idle()
        except Exception:
            idle = False
        try:
            torch_on = bool(h.w.torch_enable.isChecked())
        except Exception:
            torch_on = True
        rfl = bool(getattr(h, 'rflActive', False))

        # Ensure we are on a real cutting material before starting a job.
        if idle and self._current_material_num() >= 1000000:
            self._restore_original_material('pre-cycle-start')

        prog_info = None
        if idle and torch_on and not rfl and not self._dialog_open:
            prog_info = self._current_program_info()
            initial = prog_info['initial_phase']

            if not self.installed_set():
                picked = self._ask_consumable_set(
                    'WHICH TIP IS INSTALLED?',
                    'No consumable set is recorded yet.\nSelect the set currently installed in the torch:',
                    recommended_id=initial['set_id'],
                    current_id='',
                    allow_cancel=True)
                if picked not in CONSUMABLE_SETS:
                    self._log('Cycle start cancelled before selecting installed consumables')
                    return None
                self.set_installed_set(picked, 'initial selection')

            recorded_idle = bool(getattr(self, '_idle_tip_recorded', False))
            self._idle_tip_recorded = False
            skip_tip_question = False
            if recorded_idle and self.installed_set():
                if self.installed_set() == initial['set_id']:
                    skip_tip_question = True
                    nm = CONSUMABLE_SETS[self.installed_set()]['name']
                    self._log('Cycle start: tip already recorded at idle CHANGE TIP ({}); tip question skipped'.format(nm))
                    self._status_msg('Tip already recorded at CHANGE TIP: {}. Starting job.'.format(nm), 6000)
                else:
                    self._log('Cycle start: tip recorded at idle CHANGE TIP ({}) differs from the job set ({}); asking'.format(
                        self.installed_set(), initial['set_id']))

            while not skip_tip_question:
                choice = self._ask_cycle_start(prog_info)
                if choice == 'cancel':
                    self._log('Cycle start cancelled at the tip-change prompt')
                    return None
                if choice in ('new_tip', 'yes'):
                    picked = self._ask_consumable_set(
                        'WHICH NEW TIP WAS INSTALLED?',
                        'Select the consumable set you replaced with a NEW tip (resets ONLY that set):',
                        recommended_id=initial['set_id'],
                        current_id=self.installed_set(),
                        allow_cancel=True)
                    if picked not in CONSUMABLE_SETS:
                        continue
                    self.set_installed_set(picked, 'CYCLE START new tip')
                    self.reset_consumables('CYCLE START new tip', set_id=picked)
                    if picked != initial['set_id']:
                        if self._ask_mismatch_confirm(initial['set_id'], picked) != 'start':
                            self._log('Cycle start cancelled at wrong-tip warning')
                            return None
                    break
                if choice == 'swap_tip':
                    picked = self._ask_consumable_set(
                        'WHICH TIP WAS SWAPPED IN?',
                        'Select the existing consumable set now installed (keeps that set\'s saved totals):',
                        recommended_id=initial['set_id'],
                        current_id=self.installed_set(),
                        allow_cancel=True)
                    if picked not in CONSUMABLE_SETS:
                        continue
                    self.set_installed_set(picked, 'CYCLE START swap tip')
                    if picked != initial['set_id']:
                        if self._ask_mismatch_confirm(initial['set_id'], picked) != 'start':
                            self._log('Cycle start cancelled at wrong-tip warning')
                            return None
                    break
                # choice == 'no': SAME TIP (KEEP TOTALS)
                break

        if idle and prog_info is not None:
            self._active_program_info = prog_info
            self._handled_transitions = set()
            self._transition_return_pending = None
            self._current_transition = None
            self._job_seen_running = False
            self._job_start_wait = 0
            cur_num = self._current_material_num()
            if cur_num < 1000000:
                self._saved_material_num = cur_num
            elif prog_info.get('orig_material_num') is not None:
                self._saved_material_num = prog_info['orig_material_num']
            if prog_info.get('has_dimples') and prog_info.get('spotting'):
                self._apply_spotting_settings(prog_info['spotting'])

        return self._orig_run(*a, **k)

    def _save_wrapper(self, *a, **k):
        r = self._orig_save(*a, **k)
        try:
            self._correct_saved_totals()
        except Exception as e:
            self._log('statistics save hook error: {}'.format(e))
        return r

    def _install_hooks(self):
        if self._hooks_done:
            return
        h = self.h
        if hasattr(h, 'run_clicked'):
            self._orig_run = h.run_clicked
            h.run_clicked = self._run_wrapper
            run_btn = getattr(h.w, 'run', None)
            if run_btn is not None:
                try:
                    run_btn.clicked.disconnect()
                except TypeError:
                    # Not connected yet during early init; QtPlasmaC connects h.run_clicked next.
                    pass
                except Exception as e:
                    self._log('run signal hook warning: {}'.format(e))
                else:
                    run_btn.clicked.connect(self._run_wrapper)
        else:
            self._orig_run = h.cycle_start_pressed
            h.cycle_start_pressed = self._run_wrapper
            try:
                h.w.cycle_start.pressed.disconnect()
                h.w.cycle_start.pressed.connect(self._run_wrapper)
            except Exception as e:
                self._log('cycle_start signal hook warning: {}'.format(e))
        self._orig_save = h.statistics_save
        h.statistics_save = self._save_wrapper
        if hasattr(h, 'change_consumables') and getattr(h, 'change_consumables', None) != self._change_consumables_wrapper:
            self._orig_change_consumables = h.change_consumables
            h.change_consumables = self._change_consumables_wrapper
        self._install_resume_filter()
        self._hooks_done = True

    def _install_resume_filter(self):
        from PyQt5.QtCore import QEvent, QObject
        ctrl = self
        class _ResumeFilter(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.MouseButtonPress and ctrl._cc_prompt_pending:
                    ctrl._hold_resume_from_button()
                    return True
                return False
        self._resume_filter = _ResumeFilter(self.h.w)
        for attr in ('run', 'cycle_start', 'pause', 'pause_resume'):
            btn = getattr(self.h.w, attr, None)
            if btn is not None:
                try:
                    btn.installEventFilter(self._resume_filter)
                except Exception:
                    pass

    def _changing(self):
        return bool(self._pin('plasmac.consumable-changing', False))

    def _hold_resume_from_button(self):
        self._resume_held = True
        self._log('Cycle resume held until the tip-change prompt is answered')

    def _ext_resume_check(self):
        if not self._cc_prompt_pending:
            return
        if self._pin('plasmac.consumable-change', 0):
            try:
                self.hal.set_p('plasmac.consumable-change', '0')
            except Exception:
                pass
            self._resume_held = True
            self._log('Cycle resume held until the tip-change prompt is answered')

    def _check_dimple_to_mark_restore(self):
        """Restore dimple pierce height when dimpling transitions to marking without an M0 pause."""
        if self._saved_pierce_height is None:
            return
        info = self._active_program_info
        if not info or not info.get('has_dimples') or not info.get('has_marks'):
            return
        dimple_phase = next((p for p in info['phases'] if p['kind'] == 'dimple'), None)
        if not dimple_phase:
            return
        try:
            st = self.status.stat
            st.poll()
            cur = int(getattr(st, 'current_line', 0) or 0)
        except Exception:
            return
        if cur > dimple_phase['last_line']:
            self._restore_pierce_height('dimpling -> marking')

    def _check_transition_pause(self):
        """Detect when the program pauses at an M0 phase transition."""
        if not self._paused() or self._dialog_open or self._changing() or self._cc_active or self._cc_prompt_pending:
            return
        info = self._active_program_info
        loaded_path = self._loaded_program_path()
        if info is None or (loaded_path and info.get('path') != loaded_path):
            if loaded_path:
                try:
                    info = self._current_program_info()
                    self._active_program_info = info
                except Exception:
                    return
        if not info or not info.get('transitions'):
            return
        try:
            st = self.status.stat
            st.poll()
            cur = int(getattr(st, 'current_line', 0) or 0)
            mot = int(getattr(st, 'motion_line', 0) or 0)
            rd = int(getattr(st, 'read_line', 0) or 0)
        except Exception:
            return
        for tr in info['transitions']:
            p_line = tr['pause_line']
            if p_line in self._handled_transitions:
                continue
            prev_last = tr['prev_last_line']
            next_first = tr['next_first_line']
            # At an M0/M00 pause in LinuxCNC 2.9:
            # - st.read_line is the M0 line (p_line),
            # - st.motion_line stays on the last motion line before M05/M0 (often prev_last - 1),
            # - st.current_line may be 0, motion_line, or p_line.
            # Requiring motion_line near prev_last (or 0) prevents false popups when
            # the operator manually pauses mid-phase while the interpreter has read ahead to M0.
            cur_match = (cur == p_line) or (cur > 0 and prev_last <= cur <= next_first)
            rd_match = (
                rd > 0
                and prev_last <= rd <= next_first
                and (mot == 0 or (prev_last - 6 <= mot <= next_first))
            )
            mot_match = (
                mot > 0
                and prev_last - 2 <= mot <= next_first
                and (cur == 0 or cur == mot or cur >= p_line - 1)
                and (rd == 0 or rd >= prev_last)
            )
            if cur_match or rd_match or mot_match:
                self._handled_transitions.add(p_line)
                self._show_transition_dialog(tr)
                return

    # ------------------------------------- CP-63 transition dialog stays open
    def _setup_transition_park(self, dlg, lay, tr, widgets):
        """Add the parked-state status line and in-window tip recording to a transition dialog."""
        from PyQt5.QtCore import Qt, QTimer
        from PyQt5.QtWidgets import (QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
                                     QButtonGroup)
        to_phase = tr['to_phase']
        st = {'started': False, 'seen_changing': False, 'record': False, 'recorded': False,
              'selected': None, 'placed': False}
        self._transition_dialog_open = True

        status = QLabel('', dlg)
        status.setObjectName('arcrunner_tip_park_status')
        status.setAlignment(Qt.AlignCenter)
        status.setWordWrap(True)
        status.hide()
        # Put the status line just above the button rows.
        idx = lay.count() - 2 if lay.count() >= 2 else lay.count()
        lay.insertWidget(max(0, idx), status)

        rec = QWidget(dlg)
        rec.setObjectName('arcrunner_tip_record')
        rl = QVBoxLayout(rec)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        inst_lines = _install_info_lines(_phase_short_name(to_phase), to_phase.get('set_id'),
                                         self._phase_amps_text(to_phase))
        inst = QLabel('\n'.join(inst_lines), rec)
        inst.setObjectName('arcrunner_tip_next')
        inst.setAlignment(Qt.AlignCenter)
        rl.addWidget(inst)
        head = QLabel('Check the tip in the torch. The recommended set is already selected.\n'
                      'If you fitted a brand-new tip, press NEW TIP (RESET TOTALS).\n'
                      'If you refitted the same tip, press SAME TIP (KEEP TOTALS).', rec)
        head.setAlignment(Qt.AlignCenter)
        rl.addWidget(head)
        group = QButtonGroup(rec)
        group.setExclusive(True)
        set_buttons = {}
        rec_id = to_phase.get('set_id')
        for sid in CONSUMABLE_SET_ORDER:
            cs = CONSUMABLE_SETS[sid]
            b = QPushButton('', rec)
            b.setObjectName('arcrunner_tip_choice')
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setDefault(False)
            b.setFocusPolicy(Qt.NoFocus)
            group.addButton(b)
            def _tog(checked, v=sid):
                if checked:
                    st['selected'] = v
                    _sync()
            b.toggled.connect(_tog)
            rl.addWidget(b)
            set_buttons[sid] = b
        row = QHBoxLayout()
        row.addStretch(1)
        b_cancel = QPushButton('KEEP PREVIOUS\nTIP RECORD', rec)
        b_new = QPushButton('NEW TIP\n(RESET TOTALS)', rec)
        b_same = QPushButton('SAME TIP\n(KEEP TOTALS)', rec)
        for b in (b_cancel, b_new, b_same):
            b.setAutoDefault(False)
            b.setDefault(False)
        row.addWidget(b_cancel)
        row.addWidget(b_new)
        row.addWidget(b_same)
        row.addStretch(1)
        rl.addLayout(row)
        rec.hide()
        lay.insertWidget(max(0, idx + 1), rec)

        b_cc = widgets['b_cc']
        b_rec = widgets['b_rec']
        b_cont = widgets['b_cont']
        cc_label = b_cc.text()

        def _sync():
            has = st['selected'] in CONSUMABLE_SETS
            b_new.setEnabled(has)
            b_same.setEnabled(has)

        def _fill_set_buttons():
            current = self.installed_set()
            for sid, b in set_buttons.items():
                cs = CONSUMABLE_SETS[sid]
                tags = []
                if sid == rec_id:
                    tags.append('RECOMMENDED')
                if sid == current:
                    tags.append('PREVIOUS')
                tag_str = '   [{}]'.format(' / '.join(tags)) if tags else ''
                b.setText('{}{}   ({})\n{}\n{}'.format(
                    cs['name'], tag_str, self._set_usage_summary(sid),
                    cs['parts_line1'], cs['parts_line2']))
                b.setProperty('recommended', sid == rec_id)
                b.style().unpolish(b)
                b.style().polish(b)

        def _set_nonmodal(on):
            try:
                dlg.setModal(not on)
                dlg.setWindowModality(Qt.NonModal if on else Qt.ApplicationModal)
                dlg.setAttribute(Qt.WA_ShowWithoutActivating, bool(on))
            except Exception:
                pass

        def _enter_record():
            st['record'] = True
            _fill_set_buttons()
            for w in widgets['hide_in_record']:
                w.hide()
            b_cc.hide()
            b_rec.hide()
            b_cont.setEnabled(False)
            status.setText('TORCH BACK. Pick the installed tip, then NEW TIP or SAME TIP.')
            status.show()
            rec.show()
            if rec_id in set_buttons:
                set_buttons[rec_id].setChecked(True)
            _sync()
            _fit_tip_dialog_buttons(dlg)
            dlg.adjustSize()
            self._place_left(dlg)
            self._log('Torch returned from CHANGE TIP; recording installed tip in the transition window')

        def _leave_record():
            st['record'] = False
            rec.hide()
            for w in widgets['hide_in_record']:
                w.show()
            b_cc.show()
            b_rec.show()
            to_name = _phase_short_name(to_phase).upper()
            status.setText('Tip recorded. Check the setup above, then press CONTINUE TO {}\n'
                           'to carry on, or STAY PAUSED to keep the machine paused.'.format(to_name))
            status.show()
            _set_nonmodal(False)
            try:
                widgets['refresh_banner']()
            except Exception:
                pass
            _fit_tip_dialog_buttons(dlg)
            dlg.adjustSize()
            self._place_left(dlg)

        def _record(action):
            sid = st['selected']
            if sid in CONSUMABLE_SETS:
                self.set_installed_set(sid, 'CHANGE TIP')
                if action == 'reset':
                    self.reset_consumables('CHANGE TIP', set_id=sid)
            st['recorded'] = True
            self._transition_return_pending = None
            _leave_record()

        def _skip(_checked=False):
            self._transition_return_pending = None
            _leave_record()
        b_new.clicked.connect(lambda _c=False: _record('reset'))
        b_same.clicked.connect(lambda _c=False: _record('keep'))
        b_cancel.clicked.connect(_skip)
        _sync()

        def _cc_clicked(_checked=False):
            if st['record']:
                return
            if self._changing():
                # Parked: same as pressing the main-screen CHANGE TIP again -> return.
                if self._is_in_motion():
                    return
                self._log('RETURN TORCH pressed in the phase-transition window')
                try:
                    self.h.change_consumables(1)
                except Exception as e:
                    self._log('RETURN TORCH error: {}'.format(e))
                return
            if not self._can_change_consumables():
                return
            self._transition_return_pending = tr
            st['started'] = True
            self._log('Operator requested CHANGE TIP from phase-transition pause (window stays open)')
            try:
                self.h.change_consumables(1)
            except Exception as e:
                self._transition_return_pending = None
                st['started'] = False
                self._log('CHANGE TIP error: {}'.format(e))
                return
            _set_nonmodal(True)
            self._hide_park_panel()
        try:
            b_cc.clicked.disconnect()
        except Exception:
            pass
        b_cc.clicked.connect(_cc_clicked)

        def _poll():
            try:
                if not dlg.isVisible():
                    return
            except RuntimeError:
                return
            changing = self._changing()
            if changing:
                if not st['seen_changing']:
                    st['seen_changing'] = True
                    self._transition_return_pending = tr
                    _set_nonmodal(True)
                    self._hide_park_panel()
                    if not st['placed']:
                        st['placed'] = True
                        self._place_left(dlg)
                moving = self._is_in_motion()
                returning = False
                try:
                    returning = not bool(self._pin('plasmac.consumable-change', 0))
                except Exception:
                    pass
                if moving and returning:
                    status.setText('RETURNING TORCH — wait until the torch stops.')
                elif moving:
                    status.setText('MOVING TORCH TO TIP CHANGE POSITION — wait until it stops.')
                else:
                    status.setText('TORCH PARKED: swap tip, then press RETURN TORCH.\n'
                                   'You can jog the torch if needed. The main-screen CHANGE TIP button also returns it.')
                status.show()
                if b_cc.text() != 'RETURN TORCH\n(MOVES TORCH BACK)':
                    b_cc.setText('RETURN TORCH\n(MOVES TORCH BACK)')
                    _fit_tip_dialog_buttons(dlg)
                    dlg.adjustSize()
                    self._place_left(dlg)
                b_cc.setEnabled((not moving) and bool(returning is False))
                b_rec.setEnabled(False)
                b_cont.setEnabled(False)
                self._status_msg('TORCH PARKED: swap tip, then press RETURN TORCH (or the main CHANGE TIP button).', 5000)
                return
            if st['seen_changing']:
                st['seen_changing'] = False
                st['started'] = False
                b_cc.setText(cc_label)
                b_rec.setEnabled(True)
                if not self._paused():
                    # Stopped / aborted while parked: nothing to record here.
                    self._transition_return_pending = None
                    dlg.reject()
                    return
                _enter_record()
                return
            if st['record']:
                b_cont.setEnabled(False)
                return
            if b_cc.text() != cc_label:
                b_cc.setText(cc_label)
            b_cc.setEnabled(self._can_change_consumables())
            b_cont.setEnabled(True)

        timer = QTimer(dlg)
        timer.timeout.connect(_poll)
        timer.start(150)
        dlg._ar_park_timer = timer
        dlg._ar_park_state = st
        return timer

    # ------------------------------------------------- CP-63 parked instructions
    def _phase_amps_text(self, phase):
        try:
            amps_val = phase.get('amps') if phase else None
            if phase and phase.get('kind') == 'cut' and not _positive_amps(amps_val):
                amps_val = self._reminder_cut_amps()
            if not _positive_amps(amps_val):
                return ''
            return plasma_amps_reminder_text(amps_val, _machine_name())
        except Exception:
            return ''

    def _next_tip_info(self):
        """(phase_name, set_id, amps_text) for the tip the operator should install now.

        Uses the pending/current phase transition when there is one. Otherwise,
        while paused, the phase the program is in; while idle, the loaded
        program's first phase (or the selected material's cutting set).
        Returns ('', '', '') when it cannot be worked out.
        """
        tr = self._transition_return_pending or self._current_transition
        if tr and tr.get('to_phase'):
            ph = tr['to_phase']
            return _phase_short_name(ph), ph.get('set_id', ''), self._phase_amps_text(ph)
        try:
            info = self._active_program_info
            if info is None and self._loaded_program_path():
                info = self._current_program_info()
            if self._idle():
                if info and info.get('initial_phase'):
                    ph = info['initial_phase']
                    return _phase_short_name(ph), ph.get('set_id', ''), self._phase_amps_text(ph)
                name = self._selected_material_name()
                if name:
                    sid = required_cutting_set(name, cut_amps=self._selected_cut_amps())
                    amps = self._reminder_cut_amps()
                    return 'Cutting', sid, (plasma_amps_reminder_text(amps, _machine_name()) if _positive_amps(amps) else '')
                return '', '', ''
            if self._paused() and info and info.get('phases'):
                st = self.status.stat
                st.poll()
                line = int(getattr(st, 'motion_line', 0) or 0) or int(getattr(st, 'current_line', 0) or 0)
                phases = info['phases']
                cur = None
                for ph in phases:
                    if line and int(ph.get('first_line', 0)) <= line:
                        cur = ph
                if cur is None and line == 0:
                    cur = phases[0]
                if cur is not None:
                    return _phase_short_name(cur), cur.get('set_id', ''), self._phase_amps_text(cur)
        except Exception as e:
            self._log('next tip info error: {}'.format(e))
        return '', '', ''

    def _park_panel_texts(self, mode):
        """(title, steps list, status message) for the parked panel."""
        if mode == 'idle':
            title = 'TORCH PARKED FOR TIP CHANGE'
            steps = [
                'Swap the tip, then pick the tip you installed and press NEW TIP or SAME TIP.',
                'The torch stays here (no automatic return). You can jog it if needed.',
            ]
            status = ('TORCH PARKED FOR TIP CHANGE: swap the tip, then pick the tip you installed '
                      'and press NEW TIP or SAME TIP. No automatic return: move the torch back '
                      'with the jog controls or GOTO HOME.')
        else:
            title = 'TORCH PARKED FOR TIP CHANGE'
            steps = [
                '1.  Swap the tip (you can jog the torch if needed).',
                '2.  Press the amber CHANGE TIP button to return the torch.',
                '3.  Pick the installed tip (NEW TIP or SAME TIP).',
                '4.  To carry on with the job, press CYCLE RESUME.',
            ]
            status = 'TORCH PARKED: swap the tip, then press the amber CHANGE TIP button to return the torch.'
        return title, steps, status

    def _build_park_panel(self):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QFrame, QLabel, QVBoxLayout, QPushButton, QHBoxLayout
        parent = getattr(self.h, 'w', None)
        pnl = QFrame(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                     | Qt.WindowDoesNotAcceptFocus)
        pnl.setObjectName('arcrunner_park_panel')
        pnl.setAttribute(Qt.WA_ShowWithoutActivating, True)
        pnl.setAttribute(Qt.WA_StyledBackground, True)
        pnl.setFocusPolicy(Qt.NoFocus)
        pnl.setStyleSheet(PARK_PANEL_QSS)
        lay = QVBoxLayout(pnl)
        lay.setContentsMargins(14, 18, 14, 18)
        lay.setSpacing(8)
        t = QLabel('', pnl)
        t.setObjectName('arcrunner_park_title')
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        inst = QLabel('', pnl)
        inst.setObjectName('arcrunner_park_install')
        inst.setAlignment(Qt.AlignCenter)
        lay.addWidget(inst)
        steps = QLabel('', pnl)
        steps.setObjectName('arcrunner_park_steps')
        steps.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lay.addWidget(steps)
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton('CLOSE', pnl)
        b.setObjectName('arcrunner_park_close')
        b.setFocusPolicy(Qt.NoFocus)
        b.setAutoDefault(False)
        def _close(_checked=False):
            self._idle_panel_dismissed = True
            self._hide_park_panel()
        b.clicked.connect(_close)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        pnl._ar_title = t
        pnl._ar_install = inst
        pnl._ar_steps = steps
        pnl._ar_close = b
        self._build_idle_picker(pnl, lay)
        return pnl

    # ------------------------------------------------- CP-67 idle tip picker
    def _build_idle_picker(self, pnl, lay):
        """Add the tip picker shown in the idle parked panel (hidden in paused mode)."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QButtonGroup
        pick = QWidget(pnl)
        pick.setObjectName('arcrunner_park_picker')
        pl = QVBoxLayout(pick)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        group = QButtonGroup(pick)
        group.setExclusive(True)
        pnl._ar_pick_state = {'selected': None, 'rec': None}
        pnl._ar_pick_buttons = {}
        pnl._ar_pick_group = group
        for sid in CONSUMABLE_SET_ORDER:
            b = QPushButton('', pick)
            b.setObjectName('arcrunner_tip_choice')
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setDefault(False)
            b.setFocusPolicy(Qt.NoFocus)
            group.addButton(b)
            def _tog(checked, v=sid):
                if checked:
                    pnl._ar_pick_state['selected'] = v
                    self._sync_idle_picker(pnl)
            b.toggled.connect(_tog)
            pl.addWidget(b)
            pnl._ar_pick_buttons[sid] = b
        hint = QLabel('Tap the tip you installed above, then press NEW TIP or SAME TIP.', pick)
        hint.setObjectName('arcrunner_tip_note')
        hint.setAlignment(Qt.AlignCenter)
        pl.addWidget(hint)
        row = QHBoxLayout()
        b_prev = QPushButton('KEEP PREVIOUS\nTIP RECORD', pick)
        b_new = QPushButton('NEW TIP\n(RESET TOTALS)', pick)
        b_same = QPushButton('SAME TIP\n(KEEP TOTALS)', pick)
        for x in (b_prev, b_new, b_same):
            x.setAutoDefault(False)
            x.setDefault(False)
            x.setFocusPolicy(Qt.NoFocus)
        # Everyone in the shop is right-handed: the action buttons go on the right.
        row.addWidget(b_prev)
        row.addStretch(1)
        row.addWidget(b_new)
        row.addWidget(b_same)
        pl.addLayout(row)
        b_new.clicked.connect(lambda _c=False: self._idle_picker_record('reset'))
        b_same.clicked.connect(lambda _c=False: self._idle_picker_record('keep'))
        b_prev.clicked.connect(lambda _c=False: self._idle_picker_keep_previous())
        # Insert the picker above the CLOSE row.
        lay.insertWidget(max(0, lay.count() - 1), pick)
        pnl._ar_pick = pick
        pnl._ar_pick_hint = hint
        pnl._ar_pick_prev = b_prev
        pnl._ar_pick_new = b_new
        pnl._ar_pick_same = b_same
        # Keep button sizes against the app stylesheet (same keeper as the tip dialogs).
        try:
            flt = _tip_size_filter_class()(pnl)
            pnl._ar_size_filter = flt
            pnl.installEventFilter(flt)
            for x in pick.findChildren(QPushButton):
                x.installEventFilter(flt)
        except Exception:
            pass
        pick.hide()

    def _sync_idle_picker(self, pnl):
        has = pnl._ar_pick_state['selected'] in CONSUMABLE_SETS
        pnl._ar_pick_new.setEnabled(has)
        pnl._ar_pick_same.setEnabled(has)
        pnl._ar_pick_hint.setVisible(not has)

    def _fill_idle_picker(self, pnl):
        """Refresh the set buttons and preselect the recommended (or installed) set."""
        ph_name, rec_id, _amps = self._next_tip_info()
        if rec_id not in CONSUMABLE_SETS:
            rec_id = None
        current = self.installed_set()
        pre = rec_id or (current if current in CONSUMABLE_SETS else None)
        pnl._ar_pick_state['rec'] = rec_id
        pnl._ar_pick_state['selected'] = None
        grp = pnl._ar_pick_group
        grp.setExclusive(False)
        for sid, b in pnl._ar_pick_buttons.items():
            b.setChecked(False)
        grp.setExclusive(True)
        for sid, b in pnl._ar_pick_buttons.items():
            cs = CONSUMABLE_SETS[sid]
            tags = []
            if sid == rec_id:
                tags.append('RECOMMENDED')
            if sid == current:
                tags.append('INSTALLED NOW')
            tag_str = '   [{}]'.format(' / '.join(tags)) if tags else ''
            b.setText('{}{}   ({})\n{}\n{}'.format(
                cs['name'], tag_str, self._set_usage_summary(sid),
                cs['parts_line1'], cs['parts_line2']))
            b.setProperty('recommended', sid == rec_id)
            b.style().unpolish(b)
            b.style().polish(b)
        if pre in pnl._ar_pick_buttons:
            pnl._ar_pick_buttons[pre].setChecked(True)
        self._sync_idle_picker(pnl)
        try:
            _fit_tip_dialog_buttons(pnl)
        except Exception:
            pass

    def _idle_picker_record(self, action):
        pnl = getattr(self, '_park_panel', None)
        if pnl is None or getattr(pnl, '_ar_mode', '') != 'idle':
            return
        sid = pnl._ar_pick_state['selected']
        if sid not in CONSUMABLE_SETS:
            return
        # Same recording as _after_tip_change.
        self.set_installed_set(sid, 'idle CHANGE TIP')
        if action == 'reset':
            self.reset_consumables('idle CHANGE TIP', set_id=sid)
        else:
            self._log('Consumable totals kept for {} after idle CHANGE TIP'.format(
                CONSUMABLE_SETS[sid]['name']))
        self._idle_tip_recorded = True
        self._idle_panel_active = False
        self._idle_panel_dismissed = True
        self._hide_park_panel()
        how = 'new tip, totals reset' if action == 'reset' else 'totals kept'
        msg = 'Tip recorded: {} ({}). Move the torch back with the jog controls or GOTO HOME.'.format(
            CONSUMABLE_SETS[sid]['name'], how)
        self._status_msg(msg, 15000)
        self._park_status_text = ''
        self._log(msg)

    def _idle_picker_keep_previous(self):
        pnl = getattr(self, '_park_panel', None)
        if pnl is None or getattr(pnl, '_ar_mode', '') != 'idle':
            return
        self._idle_panel_active = False
        self._idle_panel_dismissed = True
        self._hide_park_panel()
        cur = self.installed_set()
        cs = consumable_set_info(cur) if cur else None
        who = ' ({})'.format(cs['name']) if cs else ''
        msg = ('Tip record not changed{}. The next CYCLE START will ask about the tip. '
               'Move the torch back with the jog controls or GOTO HOME.').format(who)
        self._status_msg(msg, 15000)
        self._park_status_text = ''
        self._log(msg)

    def _place_left(self, wdg, width_limit=930):
        """Place a window centred in the preview area (left part of the 1920x1080 screen)."""
        try:
            wdg.adjustSize()
        except Exception:
            pass
        gx, gy, gw, gh = 0, 0, 1920, 1080
        parent = getattr(self.h, 'w', None)
        try:
            if parent is not None:
                pg = parent.frameGeometry()
                if pg.width() >= 640 and pg.height() >= 480:
                    gx, gy, gw, gh = pg.x(), pg.y(), pg.width(), pg.height()
        except Exception:
            pass
        area_w = min(width_limit, gw)
        x = gx + max(4, (area_w - wdg.width()) // 2)
        y = gy + max(4, (gh - wdg.height()) // 2)
        try:
            wdg.move(int(x), int(y))
        except Exception:
            pass

    def _show_park_panel(self, mode):
        try:
            pnl = getattr(self, '_park_panel', None)
            if pnl is None:
                pnl = self._build_park_panel()
                self._park_panel = pnl
            title, steps, status = self._park_panel_texts(mode)
            pnl._ar_title.setText(title)
            pnl._ar_steps.setText('\n'.join(steps))
            ph_name, sid, amps = self._next_tip_info()
            lines = _install_info_lines(ph_name, sid, amps)
            pnl._ar_install.setText('\n'.join(lines))
            pnl._ar_install.setVisible(bool(lines))
            pnl._ar_close.setVisible(False)
            pick = getattr(pnl, '_ar_pick', None)
            if pick is not None:
                if mode == 'idle':
                    self._fill_idle_picker(pnl)
                    pick.show()
                else:
                    pick.hide()
            pnl._ar_mode = mode
            self._place_left(pnl)
            pnl.show()
            pnl.raise_()
            self._status_msg(status, 15000)
            self._park_status_text = status
            self._park_status_mono = time.monotonic()
        except Exception as e:
            self._log('parked panel error: {}'.format(e))

    def _hide_park_panel(self):
        pnl = getattr(self, '_park_panel', None)
        if pnl is not None:
            try:
                pnl.hide()
            except Exception:
                pass

    def _park_panel_visible(self):
        pnl = getattr(self, '_park_panel', None)
        try:
            return pnl is not None and pnl.isVisible()
        except Exception:
            return False

    def _update_park_panel(self):
        """Show/hide the parked-torch instruction panel (main-button CHANGE TIP only)."""
        changing = self._changing()
        if changing:
            self._idle_panel_active = False
            if self._transition_dialog_open:
                self._hide_park_panel()
                return
            if not self._park_panel_visible() or getattr(self._park_panel, '_ar_mode', '') != 'paused':
                if not getattr(self, '_paused_panel_shown', False):
                    self._paused_panel_shown = True
                    self._show_park_panel('paused')
            self._refresh_park_status()
            return
        if getattr(self, '_paused_panel_shown', False):
            self._paused_panel_shown = False
            if self._park_panel_visible() and getattr(self._park_panel, '_ar_mode', '') == 'paused':
                self._hide_park_panel()

        # Idle CHANGE TIP: panel from arrival until CLOSE, a job starts, or the machine is off.
        if self._idle_cc_moving:
            return
        if getattr(self, '_idle_cc_arrived', False):
            self._idle_cc_arrived = False
            if self._idle() and not self._idle_panel_dismissed:
                self._idle_panel_active = True
                self._show_park_panel('idle')
        if getattr(self, '_idle_panel_active', False):
            if (not self._idle()) or (not self._is_machine_on()) or self._dialog_open:
                self._idle_panel_active = False
                if self._park_panel_visible() and getattr(self._park_panel, '_ar_mode', '') == 'idle':
                    self._hide_park_panel()
            else:
                self._refresh_park_status()

    def _refresh_park_status(self):
        txt = getattr(self, '_park_status_text', '')
        if txt and time.monotonic() - getattr(self, '_park_status_mono', 0) > 10.0:
            self._status_msg(txt, 15000)
            self._park_status_mono = time.monotonic()

    # ------------------------------------------------------------- periodic
    def tick(self):
        if not self._hooks_done:
            try:
                self._install_hooks()
            except Exception:
                return

        # Track last real (< 1000000) cutting material when not on a temp marking material.
        cur_mat = self._current_material_num()
        if cur_mat < 1000000:
            self._selected_material_name()
            self._selected_cut_amps()

        # Continuously attribute HAL pin deltas to the currently installed set.
        self._absorb_pin_deltas()
        if self._totals_dirty and (time.monotonic() - self._last_persist_mono) >= 10.0:
            self._persist_set_totals()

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

        # Restore dimple pierce height before marking begins (even when no M0 sits between them).
        self._check_dimple_to_mark_restore()

        # Check for phase-transition M0 pause.
        self._check_transition_pause()

        # When back to idle, restore any temp material and dimple pierce height & flush totals.
        starting = False
        if self._active_program_info is not None and not self._job_seen_running and self._idle():
            self._job_start_wait += 1
            starting = self._job_start_wait <= 20
        if self._idle() and not self._dialog_open and not starting:
            self._current_transition = None
            if self._current_material_num() >= 1000000:
                self._restore_original_material('job idle')
            if self._saved_pierce_height is not None:
                self._restore_pierce_height('job idle')
            if self._active_program_info is not None:
                self._active_program_info = None
                self._handled_transitions = set()
                self._transition_return_pending = None
                self._saved_material_num = None
            if self._totals_dirty:
                self._persist_set_totals()

        try:
            self._update_wear()
        except Exception:
            pass

        try:
            self._update_cc_button()
        except Exception:
            pass

        try:
            self._update_park_panel()
        except Exception as e:
            self._log('parked panel tick error: {}'.format(e))

    def _after_tip_change(self):
        resume_after = self._resume_held and self._paused()
        self._resume_held = False
        pending_tr = self._transition_return_pending or self._current_transition
        self._transition_return_pending = None

        rec_id = pending_tr['to_phase']['set_id'] if pending_tr else None
        if not rec_id:
            rec_id = self._next_tip_info()[1] or None
        picked_set, choice = self._ask_after_tip_change(recommended_id=rec_id)
        if picked_set in CONSUMABLE_SETS:
            self.set_installed_set(picked_set, 'CHANGE TIP')
            if choice == 'reset':
                self.reset_consumables('CHANGE TIP', set_id=picked_set)
            else:
                self._log('Consumable totals kept for {} after CHANGE TIP'.format(
                    CONSUMABLE_SETS[picked_set]['name']))
        if pending_tr is not None and self._paused():
            self._show_transition_dialog(pending_tr)
            return
        if resume_after and self._paused():
            try:
                self.action.PAUSE()
            except Exception:
                pass
