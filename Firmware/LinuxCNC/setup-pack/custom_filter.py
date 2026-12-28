# custom_filter.py - ArcRunner LightBurn kerf and speed filter hook for QtPlasmaC 2.9.10
#
# QtPlasmaC's qtplasmac_gcode.py exec()s this file inside Filter.__init__()
# immediately before self.process_file().
#
# Only LightBurn exports are filtered: a file is a LightBurn export when a
# comment line near the top starts with the word "LightBurn" (any version),
# e.g. ";LightBurn 1.7.08". Any other file makes this hook return immediately
# and qtplasmac_gcode processes it completely unchanged.

import json as _ar_json
import os as _ar_os
import subprocess as _ar_sub
import sys as _ar_sys

try:
    if DIR and DIR not in _ar_sys.path:
        _ar_sys.path.insert(0, DIR)
    import kerf_core as _ar_kc

    if self.inFile and _ar_os.path.isfile(self.inFile):
        with open(self.inFile, "r", encoding="utf-8", errors="replace") as _ar_fh:
            _ar_raw = _ar_fh.read()

        if _ar_kc.has_marker(_ar_raw):
            _ar_state_path = _ar_os.path.join(self.tmpPath, "arcrunner_kerf_state.json")
            _ar_state = {}
            if _ar_os.path.isfile(_ar_state_path):
                try:
                    with open(_ar_state_path, "r", encoding="utf-8") as _ar_sf:
                        _ar_state = _ar_json.load(_ar_sf) or {}
                except Exception:
                    _ar_state = {}

            _ar_kerf = _ar_state.get("kerf_width", None)
            if _ar_kerf is None:
                try:
                    _ar_out = _ar_sub.check_output(
                        ["halcmd", "getp", "plasmac.kerf-width"],
                        stderr=_ar_sub.DEVNULL,
                        timeout=2,
                    ).decode("utf-8", errors="replace").strip()
                    _ar_kerf = float(_ar_out)
                except Exception:
                    _ar_kerf = 1.35

            _ar_real_in = _ar_os.path.abspath(self.inFile)
            _ar_all_ov = _ar_state.get("overrides", {})
            _ar_file_ov_raw = _ar_all_ov.get(_ar_real_in, {}) if isinstance(_ar_all_ov, dict) else {}
            # No helper functions here: this file is exec()'d inside a method, so
            # a nested function cannot see these local variables.
            _ar_all_pl = _ar_state.get("placements", {})
            _ar_file_pl_raw = _ar_all_pl.get(_ar_real_in, {}) if isinstance(_ar_all_pl, dict) else {}
            if not isinstance(_ar_file_pl_raw, dict):
                _ar_file_pl_raw = {}

            _ar_file_ov = {}
            if isinstance(_ar_file_ov_raw, dict):
                for _k, _v in _ar_file_ov_raw.items():
                    try:
                        _ar_file_ov[int(_k)] = str(_v)
                    except Exception:
                        pass

            # Manual lead-in placements for this file (shape id -> [x, y])
            _ar_file_pl = {}
            for _k, _v in _ar_file_pl_raw.items():
                try:
                    _ar_file_pl[int(_k)] = (float(_v[0]), float(_v[1]))
                except Exception:
                    pass

            # Lead-in length: the operator's manual value for this file if one was
            # applied, otherwise the greater of 5 mm and the material thickness
            # (thickness is read from the material name; the material table has no
            # thickness field).
            _ar_manual = _ar_state.get("lead_in_by_file", {})
            _ar_lead_in = None
            if isinstance(_ar_manual, dict) and _ar_real_in in _ar_manual:
                try:
                    _ar_lead_in = float(_ar_manual[_ar_real_in])
                except Exception:
                    _ar_lead_in = None
            if _ar_lead_in is None:
                if hasattr(_ar_kc, "default_lead_in_len"):
                    _ar_lead_in = _ar_kc.default_lead_in_len(str(_ar_state.get("material_name", "")))
                else:
                    # Older kerf_core still loaded in a running QtPlasmaC session
                    _ar_lead_in = float(_ar_state.get("lead_in_len", 5.0))

            _ar_mat_num = _ar_state.get("material_num", None)
            if _ar_mat_num is None:
                try:
                    _ar_mn_out = _ar_sub.check_output(
                        ["halcmd", "getp", self.matNumPin],
                        stderr=_ar_sub.DEVNULL,
                        timeout=2,
                    ).decode("utf-8", errors="replace").strip()
                    _ar_mn_val = int(float(_ar_mn_out))
                    if 0 <= _ar_mn_val < 1000000:
                        _ar_mat_num = _ar_mn_val
                except Exception:
                    _ar_mat_num = 0
            else:
                try:
                    _ar_mat_num = int(_ar_mat_num)
                    if _ar_mat_num < 0 or _ar_mat_num >= 1000000:
                        _ar_mat_num = 0
                except Exception:
                    _ar_mat_num = 0

            _ar_profile = None
            try:
                import plasma_machine as _ar_pm
                _ar_pm.clear_cache()
                _ar_mid = str(_ar_state.get("machine_id") or "").strip() or None
                if _ar_mid:
                    try:
                        _ar_profile = _ar_pm.load_machine_profile(machine_id=_ar_mid, config_dir=DIR)
                    except Exception:
                        _ar_profile = _ar_pm.load_machine_profile(config_dir=DIR)
                else:
                    _ar_profile = _ar_pm.load_machine_profile(config_dir=DIR)
            except Exception:
                _ar_profile = None

            # CUT SETUP kerf override for this job only (kept in the /tmp state
            # file, never in prefs or the material file). Keyed by the file path.
            _ar_kerf_ovr = None
            _ar_all_ko = _ar_state.get("kerf_override_by_file", {})
            if isinstance(_ar_all_ko, dict) and _ar_real_in in _ar_all_ko:
                try:
                    _ar_kerf_ovr = float(_ar_all_ko[_ar_real_in])
                except Exception:
                    _ar_kerf_ovr = None

            _ar_res = _ar_kc.process_gcode(
                _ar_raw,
                kerf_width=float(_ar_kerf),
                lead_in_len=float(_ar_lead_in),
                lead_in_style=str(_ar_state.get("lead_in_style", "arc")),
                lead_out_len=float(_ar_state.get("lead_out_len", 0.0)),
                lead_out_style=str(_ar_state.get("lead_out_style", "line")),
                overrides=_ar_file_ov,
                material_name=str(_ar_state.get("material_name", "")),
                require_marker=True,
                **({"placements": _ar_file_pl} if "placements" in _ar_kc.process_gcode.__code__.co_varnames else {}),
                **({"marking_style": str(_ar_state.get("marking_style", "light"))} if "marking_style" in _ar_kc.process_gcode.__code__.co_varnames else {}),
                **({"material_num": _ar_mat_num} if "material_num" in _ar_kc.process_gcode.__code__.co_varnames else {}),
                **({"machine_profile": _ar_profile} if (_ar_profile is not None and "machine_profile" in _ar_kc.process_gcode.__code__.co_varnames) else {}),
                **({"kerf_override": _ar_kerf_ovr} if (_ar_kerf_ovr is not None and "kerf_override" in _ar_kc.process_gcode.__code__.co_varnames) else {}),
            )

            _ar_out_file = _ar_os.path.join(self.tmpPath, "arcrunner_kerf_filtered.ngc")
            with open(_ar_out_file, "w", encoding="utf-8") as _ar_of:
                _ar_of.write(_ar_res.gcode)
            self.inFile = _ar_out_file
except Exception as _ar_err:
    try:
        self.codeWarn = True
        self.errorFile and open(self.errorFile, "a").write(f"ArcRunner kerf filter error: {_ar_err}\n")
    except Exception:
        pass
