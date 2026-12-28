"""plasma_machine.py - Plasma cutter profile loader for ArcRunner QtPlasmaC.

Centralizes all cutter-specific data (machine name, associated material file,
consumable sets and part numbers, modes, amperage limits, supported gases,
duty-cycle curve, dimple chart, and marking charts) in JSON profiles under
plasma_machines/<id>.json so swapping plasma cutters later only requires
selecting or adding a profile.

Default (and currently only) profile: powermax45xp (Hypertherm Powermax 45XP).
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_MACHINE_ID = "powermax45xp"
PROFILES_DIRNAME = "plasma_machines"
ENV_MACHINE_ID = "ARCRUNNER_PLASMA_MACHINE"

_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}
_ACTIVE_OVERRIDE: Optional[Dict[str, Any]] = None


def _default_profiles_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), PROFILES_DIRNAME)


def list_machine_profiles(profiles_dir: Optional[str] = None) -> List[str]:
    d = profiles_dir or _default_profiles_dir()
    if not os.path.isdir(d):
        return []
    out: List[str] = []
    for fn in sorted(os.listdir(d)):
        if fn.lower().endswith(".json"):
            out.append(fn[:-5])
    return out


def set_active_profile(profile: Optional[Dict[str, Any]]) -> None:
    """Override the active profile in-process (mainly for tests or future selector)."""
    global _ACTIVE_OVERRIDE
    _ACTIVE_OVERRIDE = profile


def load_machine_profile(
    machine_id: Optional[str] = None,
    profiles_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Load and cache a plasma machine profile JSON."""
    if _ACTIVE_OVERRIDE is not None and machine_id is None and profiles_dir is None:
        return _ACTIVE_OVERRIDE
    mid = (machine_id or os.environ.get(ENV_MACHINE_ID) or DEFAULT_MACHINE_ID).strip()
    if not mid:
        mid = DEFAULT_MACHINE_ID
    pdir = profiles_dir or _default_profiles_dir()
    key = (pdir, mid)
    if key in _CACHE:
        return _CACHE[key]
    path = os.path.join(pdir, f"{mid}.json")
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid plasma machine profile in {path}")
    _CACHE[key] = data
    return data


def get_profile(profile: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return profile if profile is not None else load_machine_profile()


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


def required_cutting_set(material_name: str, profile: Optional[Dict[str, Any]] = None) -> str:
    p = get_profile(profile)
    u = (material_name or "").upper()
    for rule in p.get("cutting_set_rules") or []:
        if not isinstance(rule, dict):
            continue
        tokens = rule.get("match_any") or []
        if any(str(tok).upper() in u for tok in tokens):
            sid = str(rule.get("set_id") or "")
            if sid:
                return sid
    return str(p.get("default_cutting_set") or "std_45a")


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
