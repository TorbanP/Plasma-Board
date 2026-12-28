"""plasma_machine.py - Plasma cutter profile loader for ArcRunner QtPlasmaC.

Centralizes all cutter-specific data (machine name, associated material file,
consumable sets and part numbers, modes, amperage limits, supported gases,
duty-cycle curve, dimple chart, and marking charts) in JSON profiles under
plasma_machines/<id>.json so swapping plasma cutters only requires selecting
or adding a profile.

Default profile: powermax45xp (Hypertherm Powermax 45XP).
"""

from __future__ import annotations

import configparser
import json
import os
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

DEFAULT_MACHINE_ID = "powermax45xp"
PROFILES_DIRNAME = "plasma_machines"
ENV_MACHINE_ID = "ARCRUNNER_PLASMA_MACHINE"
PREFS_SECTION = "ARCRUNNER_MACHINE"
PREF_MACHINE_ID = "Plasma machine"

_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}
_ACTIVE_OVERRIDE: Optional[Dict[str, Any]] = None
_RE_AMPS_IN_NAME = re.compile(r"\b(\d+(?:\.\d+)?)\s*A\b", re.IGNORECASE)


def _default_profiles_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), PROFILES_DIRNAME)


def _default_config_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def _log_warn(msg: str, logger: Optional[Callable[[str], None]] = None) -> None:
    if logger is not None:
        try:
            logger(msg)
        except Exception:
            pass
    try:
        sys.stderr.write(f"[plasma_machine] {msg}\n")
    except Exception:
        pass


def clear_cache() -> None:
    """Clear the in-process profile cache."""
    _CACHE.clear()


def validate_machine_profile(data: Any, path: str = "") -> Tuple[bool, List[str]]:
    """Validate a loaded plasma machine profile dict.

    Returns (is_valid, list_of_error_messages).
    """
    errors: List[str] = []
    src = f" ({path})" if path else ""
    if not isinstance(data, dict):
        return False, [f"Profile root must be a JSON object{src}"]

    for field in ("id", "name", "material_file"):
        val = data.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Missing or empty '{field}'{src}")

    sets = data.get("consumable_sets")
    if not isinstance(sets, dict) or not sets:
        errors.append(f"'consumable_sets' must be a non-empty object{src}")
    else:
        for sid, entry in sets.items():
            if not isinstance(entry, dict):
                errors.append(f"consumable_sets['{sid}'] must be an object{src}")
                continue
            if not isinstance(entry.get("name"), str) or not entry["name"].strip():
                errors.append(f"consumable_sets['{sid}'] missing 'name'{src}")

    order = data.get("consumable_set_order")
    if order is not None:
        if not isinstance(order, list) or not all(isinstance(x, str) and x.strip() for x in order):
            errors.append(f"'consumable_set_order' must be a list of set id strings{src}")
        elif isinstance(sets, dict):
            missing = [x for x in order if x not in sets]
            if missing:
                errors.append(f"'consumable_set_order' references unknown sets {missing}{src}")

    default_set = data.get("default_cutting_set")
    if default_set is not None and isinstance(sets, dict) and sets:
        if not isinstance(default_set, str) or default_set not in sets:
            errors.append(f"'default_cutting_set' ({default_set!r}) not found in consumable_sets{src}")

    dc = data.get("duty_cycle")
    if not isinstance(dc, dict):
        errors.append(f"'duty_cycle' must be an object{src}")
    else:
        try:
            win = float(dc.get("window_sec", 600.0))
            if win <= 0:
                errors.append(f"'duty_cycle.window_sec' must be > 0{src}")
        except (TypeError, ValueError):
            errors.append(f"'duty_cycle.window_sec' must be numeric{src}")
        ratings = dc.get("ratings")
        if not isinstance(ratings, list) or not ratings:
            errors.append(f"'duty_cycle.ratings' must be a non-empty list of [amps, fraction]{src}")
        else:
            for idx, row in enumerate(ratings):
                if not isinstance(row, (list, tuple)) or len(row) < 2:
                    errors.append(f"'duty_cycle.ratings[{idx}]' must be [amps, fraction]{src}")
                    continue
                try:
                    a = float(row[0])
                    f = float(row[1])
                    if a <= 0 or f <= 0 or f > 1.0:
                        errors.append(f"'duty_cycle.ratings[{idx}]' out of range ({a}, {f}){src}")
                except (TypeError, ValueError):
                    errors.append(f"'duty_cycle.ratings[{idx}]' must be numeric{src}")

    amp = data.get("amperage")
    if amp is not None:
        if not isinstance(amp, dict):
            errors.append(f"'amperage' must be an object{src}")
        else:
            for k in ("min", "max"):
                if k in amp:
                    try:
                        if float(amp[k]) <= 0:
                            errors.append(f"'amperage.{k}' must be > 0{src}")
                    except (TypeError, ValueError):
                        errors.append(f"'amperage.{k}' must be numeric{src}")

    return (len(errors) == 0), errors


def _normalize_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure optional display fields on consumable_sets exist as strings."""
    sets = data.get("consumable_sets")
    if isinstance(sets, dict):
        for sid, entry in sets.items():
            if isinstance(entry, dict):
                entry.setdefault("id", str(sid))
                entry.setdefault("nozzle", str(entry.get("name") or sid))
                entry.setdefault("parts_line1", str(entry.get("name") or sid))
                entry.setdefault("parts_line2", "")
    return data


def discover_machine_profiles(
    profiles_dir: Optional[str] = None,
    logger: Optional[Callable[[str], None]] = None,
) -> List[Dict[str, Any]]:
    """Scan profiles_dir for all valid *.json machine configs.

    Broken or invalid configs are logged and skipped instead of raising.
    """
    d = profiles_dir or _default_profiles_dir()
    if not os.path.isdir(d):
        return []
    found: List[Dict[str, Any]] = []
    seen_ids = set()
    for fn in sorted(os.listdir(d)):
        if not fn.lower().endswith(".json"):
            continue
        path = os.path.join(d, fn)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            _log_warn(f"Skipping broken machine config {fn}: {exc}", logger)
            continue
        ok, errs = validate_machine_profile(data, path=fn)
        if not ok:
            _log_warn(f"Skipping invalid machine config {fn}: {'; '.join(errs)}", logger)
            continue
        mid = str(data["id"]).strip()
        if mid in seen_ids:
            _log_warn(f"Skipping duplicate machine id '{mid}' in {fn}", logger)
            continue
        seen_ids.add(mid)
        _normalize_profile(data)
        _CACHE[(d, mid)] = data
        found.append(data)
    # Keep default machine first, then alphabetical by display name
    found.sort(key=lambda p: (0 if p.get("id") == DEFAULT_MACHINE_ID else 1, str(p.get("name") or p.get("id")).lower()))
    return found


def list_machine_profiles(
    profiles_dir: Optional[str] = None,
    logger: Optional[Callable[[str], None]] = None,
) -> List[str]:
    """Return IDs of all valid machine configs found in profiles_dir."""
    return [str(p["id"]) for p in discover_machine_profiles(profiles_dir=profiles_dir, logger=logger)]


def read_active_machine_id(
    config_dir: Optional[str] = None,
    prefs: Any = None,
) -> str:
    """Read the persisted active machine ID from QtPlasmaC prefs or disk.

    Falls back to DEFAULT_MACHINE_ID if not set or unreadable.
    """
    if prefs is not None:
        try:
            if hasattr(prefs, "has_option") and prefs.has_option(PREFS_SECTION, PREF_MACHINE_ID):
                val = str(prefs.getpref(PREF_MACHINE_ID, DEFAULT_MACHINE_ID, str, PREFS_SECTION) or "").strip()
                if val:
                    return val
        except Exception:
            pass

    cdir = config_dir or _default_config_dir()
    if cdir and os.path.isdir(cdir):
        candidates: List[str] = []
        for fn in sorted(os.listdir(cdir)):
            if fn.endswith(".prefs") and fn != "qtvcp.prefs":
                candidates.append(os.path.join(cdir, fn))
        # Prefer metric prefs if multiple exist
        candidates.sort(key=lambda p: (0 if "metric" in os.path.basename(p).lower() else 1, p))
        for ppath in candidates:
            try:
                cp = configparser.RawConfigParser()
                cp.optionxform = str
                cp.read(ppath, encoding="utf-8")
                if cp.has_option(PREFS_SECTION, PREF_MACHINE_ID):
                    val = str(cp.get(PREFS_SECTION, PREF_MACHINE_ID) or "").strip()
                    if val:
                        return val
            except Exception:
                continue
    return DEFAULT_MACHINE_ID


def set_active_profile(profile: Optional[Dict[str, Any]]) -> None:
    """Override the active profile in-process (used by machine selector and tests)."""
    global _ACTIVE_OVERRIDE
    _ACTIVE_OVERRIDE = profile


def _load_one_file(path: str, logger: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    ok, errs = validate_machine_profile(data, path=os.path.basename(path))
    if not ok:
        raise ValueError("; ".join(errs))
    return _normalize_profile(data)


def load_machine_profile(
    machine_id: Optional[str] = None,
    profiles_dir: Optional[str] = None,
    config_dir: Optional[str] = None,
    logger: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Load and cache a validated plasma machine profile JSON."""
    if _ACTIVE_OVERRIDE is not None and machine_id is None and profiles_dir is None:
        return _ACTIVE_OVERRIDE

    explicit = machine_id is not None
    env_id = (os.environ.get(ENV_MACHINE_ID) or "").strip()
    if machine_id is not None:
        mid = str(machine_id).strip() or DEFAULT_MACHINE_ID
    elif env_id:
        mid = env_id
    else:
        mid = read_active_machine_id(config_dir=config_dir)

    pdir = profiles_dir or _default_profiles_dir()
    key = (pdir, mid)
    if key in _CACHE:
        return _CACHE[key]

    path = os.path.join(pdir, f"{mid}.json")
    try:
        if not os.path.isfile(path):
            # A user-added config may use a file name that differs from its id.
            for cand in discover_machine_profiles(profiles_dir=pdir, logger=logger):
                if str(cand.get("id") or "").strip() == mid:
                    return cand
        data = _load_one_file(path, logger=logger)
        _CACHE[key] = data
        return data
    except Exception as exc:
        if explicit:
            raise
        _log_warn(f"Could not load active profile '{mid}' ({exc}); falling back to '{DEFAULT_MACHINE_ID}'", logger)
        # Fallback to DEFAULT_MACHINE_ID, or first valid discovered profile
        if mid != DEFAULT_MACHINE_ID:
            fb_key = (pdir, DEFAULT_MACHINE_ID)
            if fb_key in _CACHE:
                return _CACHE[fb_key]
            fb_path = os.path.join(pdir, f"{DEFAULT_MACHINE_ID}.json")
            try:
                data = _load_one_file(fb_path, logger=logger)
                _CACHE[fb_key] = data
                return data
            except Exception as fb_exc:
                _log_warn(f"Fallback profile '{DEFAULT_MACHINE_ID}' also failed ({fb_exc})", logger)
        valid = discover_machine_profiles(profiles_dir=pdir, logger=logger)
        if valid:
            return valid[0]
        raise


def get_profile(profile: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return profile if profile is not None else load_machine_profile()


def resolve_material_file(
    profile: Optional[Dict[str, Any]] = None,
    profiles_dir: Optional[str] = None,
    config_dir: Optional[str] = None,
) -> str:
    """Resolve the canonical path for a machine's material .cfg file.

    Prefers <profiles_dir>/<material_file> (inside plasma_machines/). If that
    file does not yet exist and config_dir has <material_file>, returns the
    existing config_dir path so callers can read it, while new writes go to
    plasma_machines/.
    """
    p = get_profile(profile)
    mat = str(p.get("material_file") or "").strip()
    if not mat:
        mid = str(p.get("id") or DEFAULT_MACHINE_ID).strip()
        mat = f"{mid}_material.cfg"
    if os.path.isabs(mat):
        return mat
    pdir = profiles_dir or _default_profiles_dir()
    in_pm = os.path.join(pdir, mat)
    if os.path.isfile(in_pm):
        return in_pm
    if config_dir:
        in_cfg = os.path.join(config_dir, mat)
        if os.path.isfile(in_cfg):
            return in_cfg
    return in_pm


def material_metal(material_name: str) -> str:
    """Classify selected material as 'aluminum', 'stainless', or 'mild_steel'."""
    u = (material_name or "").upper()
    if "ALUMINUM" in u or "ALUMINIUM" in u:
        return "aluminum"
    if "STAINLESS" in u:
        return "stainless"
    return "mild_steel"


def machine_short_name(profile: Optional[Dict[str, Any]] = None) -> str:
    p = get_profile(profile)
    return str(p.get("short_name") or p.get("name") or "Plasma")


def gas_display_name(gas: str, profile: Optional[Dict[str, Any]] = None) -> str:
    g = (gas or "air").strip().lower()
    p = get_profile(profile)
    gases = p.get("supported_gases") or {}
    if isinstance(gases, dict) and g in gases:
        entry = gases[g]
        if isinstance(entry, dict) and entry.get("name"):
            return str(entry["name"])
    return g.capitalize() if g else "Air"


def consumable_set_order(profile: Optional[Dict[str, Any]] = None) -> Tuple[str, ...]:
    p = get_profile(profile)
    order = p.get("consumable_set_order")
    if isinstance(order, list) and order:
        return tuple(str(x) for x in order)
    sets = p.get("consumable_sets") or {}
    return tuple(sets.keys())


def consumable_sets(profile: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    p = get_profile(profile)
    sets = p.get("consumable_sets")
    return dict(sets) if isinstance(sets, dict) else {}


def _parse_amps_for_rules(material_name: str, cut_amps: Optional[float] = None) -> Optional[float]:
    if cut_amps is not None:
        try:
            v = float(cut_amps)
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    m = _RE_AMPS_IN_NAME.search(material_name or "")
    if m:
        try:
            v = float(m.group(1))
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    return None


def required_cutting_set(
    material_name: str,
    profile: Optional[Dict[str, Any]] = None,
    cut_amps: Optional[float] = None,
) -> str:
    p = get_profile(profile)
    u = (material_name or "").upper()
    amps = _parse_amps_for_rules(material_name, cut_amps=cut_amps)
    for rule in p.get("cutting_set_rules") or []:
        if not isinstance(rule, dict):
            continue
        sid = str(rule.get("set_id") or "")
        if not sid:
            continue
        tokens = rule.get("match_any")
        if isinstance(tokens, list) and tokens:
            if any(str(tok).upper() in u for tok in tokens):
                return sid
        if "max_amps" in rule or "min_amps" in rule:
            if amps is not None:
                try:
                    lo = float(rule["min_amps"]) if "min_amps" in rule and rule["min_amps"] is not None else None
                    hi = float(rule["max_amps"]) if "max_amps" in rule and rule["max_amps"] is not None else None
                    if (lo is None or amps >= lo) and (hi is None or amps <= hi):
                        return sid
                except (TypeError, ValueError):
                    pass
    default_set = str(p.get("default_cutting_set") or "")
    sets = consumable_sets(p)
    if default_set and default_set in sets:
        return default_set
    order = consumable_set_order(p)
    return order[0] if order else "std_45a"


def duty_cycle_spec(profile: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    p = get_profile(profile)
    dc = p.get("duty_cycle") or {}
    raw_ratings = dc.get("ratings") or [[32.0, 1.0], [41.0, 0.6], [45.0, 0.5]]
    ratings = tuple((float(a), float(f)) for a, f in raw_ratings)
    return {
        "cutter_name": str(p.get("name") or "Hypertherm Powermax 45XP"),
        "window_sec": float(dc.get("window_sec", 600.0)),
        "default_amps": float(dc.get("default_amps", (p.get("amperage") or {}).get("default_cut", 45.0))),
        "ratings": ratings,
    }


def wear_limits(profile: Optional[Dict[str, Any]] = None) -> Tuple[float, int]:
    p = get_profile(profile)
    wl = p.get("wear_limits") or {}
    return (float(wl.get("torch_hours", 3.0)), int(wl.get("pierce_count", 0)))


def dimple_settings(
    material_name: str,
    gas: Optional[str] = None,
    profile: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    p = get_profile(profile)
    dimp = p.get("dimple")
    if not isinstance(dimp, dict):
        return None
    use_gas = (gas or dimp.get("gas") or "air").strip().lower()
    charts = dimp.get("charts") or {}
    gas_chart = charts.get(use_gas) if isinstance(charts, dict) else None
    if not isinstance(gas_chart, dict):
        return None
    metal = material_metal(material_name)
    row = gas_chart.get(metal) or gas_chart.get("mild_steel")
    if not isinstance(row, dict):
        return None
    return {
        "pierce_height_mm": float(row["pierce_height_mm"]),
        "spotting_time_ms": float(row["spotting_time_ms"]),
        "amps": int(round(float(row["amps"]))),
        "gas": use_gas,
        "set_id": str(dimp.get("consumable_set") or "marking"),
        "mode": str(dimp.get("mode") or (p.get("modes") or {}).get("marking") or "Gouge / Marking"),
        "metal": metal,
    }


def has_marking(profile: Optional[Dict[str, Any]] = None, gas: Optional[str] = None) -> bool:
    p = get_profile(profile)
    mk = p.get("marking")
    if not isinstance(mk, dict):
        return False
    charts = mk.get("charts")
    if not isinstance(charts, dict) or not charts:
        return False
    if gas is not None:
        g = gas.strip().lower()
        return isinstance(charts.get(g), dict) and bool(charts.get(g))
    return True


def marking_settings(
    material_name: str,
    gas: str = "air",
    style: str = "light",
    profile: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Return marking parameters for (material_name, gas, style) or None if unsupported.

    Enforces profile marking.max_amps (never exceeds 25 A on the Powermax 45XP).
    """
    p = get_profile(profile)
    mk = p.get("marking")
    if not isinstance(mk, dict):
        return None
    charts = mk.get("charts")
    if not isinstance(charts, dict):
        return None
    g = (gas or "air").strip().lower()
    gas_chart = charts.get(g)
    if not isinstance(gas_chart, dict):
        return None
    metal = material_metal(material_name)
    metal_chart = gas_chart.get(metal)
    if not isinstance(metal_chart, dict):
        return None

    st = (style or mk.get("default_style") or "light").strip().lower()
    if st not in ("light", "heavy"):
        st = "light"

    single_style = bool(metal_chart.get("single_style", False))
    row = metal_chart.get(st)
    if not isinstance(row, dict):
        row = metal_chart.get("default") or metal_chart.get("light") or metal_chart.get("heavy")
        single_style = True
    if not isinstance(row, dict):
        return None

    max_amps = int(round(float(mk.get("max_amps", (p.get("amperage") or {}).get("marking_max", 25)))))
    amps = int(round(float(row["amps"])))
    if max_amps > 0 and amps > max_amps:
        amps = max_amps

    return {
        "gas": g,
        "gas_name": gas_display_name(g, p),
        "metal": metal,
        "style": st,
        "single_style": single_style,
        "amps": amps,
        "cut_height_mm": float(row["cut_height_mm"]),
        "pierce_height_mm": float(row["pierce_height_mm"]),
        "pierce_delay_s": float(row.get("pierce_delay_s", 0.0)),
        "speed_mm_min": float(row["speed_mm_min"]),
        "arc_voltage": float(row["arc_voltage"]),
        "thc": int(mk.get("thc", 0)),
        "set_id": str(mk.get("consumable_set") or "marking"),
        "mode": str(mk.get("mode") or (p.get("modes") or {}).get("marking") or "Gouge / Marking"),
    }


def has_dimple(profile: Optional[Dict[str, Any]] = None, gas: Optional[str] = None) -> bool:
    p = get_profile(profile)
    dimp = p.get("dimple")
    if not isinstance(dimp, dict):
        return False
    charts = dimp.get("charts")
    if not isinstance(charts, dict) or not charts:
        return False
    if gas is not None:
        g = gas.strip().lower()
        return isinstance(charts.get(g), dict) and bool(charts.get(g))
    return True


def air_pressure_reminder(
    amps: Optional[float] = None,
    profile: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Return an optional manual air-pressure reminder string, or None if auto-regulated."""
    p = get_profile(profile)
    ap = p.get("air_pressure")
    if not ap:
        return None
    if isinstance(ap, str):
        return ap.strip() or None
    if not isinstance(ap, dict):
        return None
    unit = str(ap.get("unit") or "psi")
    by_amps = ap.get("by_amps")
    if isinstance(by_amps, list) and by_amps and amps is not None:
        try:
            a = float(amps)
            pts = sorted((float(row[0]), row[1]) for row in by_amps if isinstance(row, (list, tuple)) and len(row) >= 2)
            if pts:
                chosen = pts[-1][1]
                for ra, val in pts:
                    if a <= ra:
                        chosen = val
                        break
                note = str(ap.get("note") or "").strip()
                base = f"{chosen} {unit}"
                return f"{base} ({note})" if note else base
        except Exception:
            pass
    note = str(ap.get("note") or "").strip()
    return note or None
