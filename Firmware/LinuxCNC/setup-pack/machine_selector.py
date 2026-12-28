"""machine_selector.py - Plasma machine profile selector for ArcRunner QtPlasmaC.

Adds a PLASMA MACHINE button in the UTILITIES column on the SETTINGS tab
(above SET OFFSETS). Tapping it opens a touch-friendly dialog listing every
valid machine profile discovered in plasma_machines/*.json.

Switching machines (idle-only):
  1. Flushes live consumable wear totals to the outgoing machine.
  2. Saves the live QtPlasmaC material file back to the outgoing machine's
     material file in plasma_machines/ so operator edits are preserved.
  3. Copies the incoming machine's material file into QtPlasmaC's live
     material file and reloads self.MATS + load_material_file(False) live.
  4. Persists the selected machine ID via self.PREFS.putpref(...).
  5. Reloads duty_cycle, tip_change, and kerf_review (which reloads any
     loaded G-code so custom_filter.py re-filters with the new profile).

No system .ui or handler file is modified.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from typing import Any, Callable, Dict, List, Optional

import plasma_machine as _pm

# Phosphor green theme palette (matches torban_ca.qss / tip_change.py / kerf_review.py)
C_BG = "#0a0d0b"
C_CARD = "#111714"
C_CARD_ACTIVE = "#122419"
C_BORDER = "#244030"
C_GREEN = "#00ff66"
C_GREEN_DIM = "#1f8f4d"
C_TEXT = "#e6f5ec"
C_DIM = "#8aa897"
C_AMBER = "#f5a623"
C_AMBER_BG = "#2b1f0b"

DIALOG_QSS = f"""
QDialog {{
    background-color: {C_BG};
    color: {C_TEXT};
    font-family: 'IBM Plex Sans', 'DejaVu Sans', sans-serif;
}}
QLabel#ms_title {{
    color: {C_GREEN};
    font-family: 'Oxanium', 'IBM Plex Sans', sans-serif;
    font-size: 16pt;
    font-weight: bold;
    padding: 4px 0px;
}}
QLabel#ms_subtitle {{
    color: {C_DIM};
    font-size: 10.5pt;
    padding-bottom: 6px;
}}
QLabel#ms_body {{
    color: {C_TEXT};
    font-size: 11pt;
}}
QLabel#ms_warn {{
    color: {C_AMBER};
    background-color: {C_AMBER_BG};
    border: 1px solid {C_AMBER};
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 10.5pt;
    font-weight: bold;
}}
QFrame#ms_card {{
    background-color: {C_CARD};
    border: 1px solid {C_BORDER};
    border-radius: 8px;
}}
QFrame#ms_card_active {{
    background-color: {C_CARD_ACTIVE};
    border: 2px solid {C_GREEN};
    border-radius: 8px;
}}
QLabel#ms_card_name {{
    color: {C_TEXT};
    font-size: 13pt;
    font-weight: bold;
}}
QLabel#ms_card_badge {{
    color: {C_BG};
    background-color: {C_GREEN};
    border-radius: 4px;
    padding: 2px 8px;
    font-family: 'IBM Plex Mono', monospace;
    font-size: 9.5pt;
    font-weight: bold;
}}
QLabel#ms_card_meta {{
    color: {C_DIM};
    font-family: 'IBM Plex Mono', monospace;
    font-size: 9.5pt;
}}
QPushButton#ms_pick_btn {{
    background-color: #16261d;
    color: {C_GREEN};
    border: 1px solid {C_GREEN_DIM};
    border-radius: 6px;
    font-size: 11pt;
    font-weight: bold;
    padding: 10px 18px;
    min-width: 118px;
    min-height: 46px;
}}
QPushButton#ms_pick_btn:hover {{
    background-color: #1e3829;
    border-color: {C_GREEN};
}}
QPushButton#ms_pick_btn:pressed {{
    background-color: {C_GREEN};
    color: {C_BG};
}}
QPushButton#ms_pick_btn:disabled {{
    background-color: #121a15;
    color: {C_DIM};
    border-color: {C_BORDER};
}}
QPushButton#ms_confirm_btn {{
    background-color: #173623;
    color: {C_GREEN};
    border: 2px solid {C_GREEN};
    border-radius: 6px;
    font-size: 12pt;
    font-weight: bold;
    padding: 12px 22px;
    min-height: 52px;
}}
QPushButton#ms_confirm_btn:hover {{
    background-color: #1f4a30;
}}
QPushButton#ms_confirm_btn:pressed {{
    background-color: {C_GREEN};
    color: {C_BG};
}}
QPushButton#ms_cancel_btn {{
    background-color: #191f1c;
    color: {C_TEXT};
    border: 1px solid {C_BORDER};
    border-radius: 6px;
    font-size: 11.5pt;
    font-weight: bold;
    padding: 10px 20px;
    min-height: 48px;
}}
QPushButton#ms_cancel_btn:hover {{
    border-color: {C_DIM};
}}
"""


def _atomic_copy(src: str, dst: str) -> None:
    """Copy src to dst atomically via a temporary file in dst's directory."""
    dst_dir = os.path.dirname(os.path.abspath(dst))
    os.makedirs(dst_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".arcrunner_mat_", suffix=".tmp", dir=dst_dir)
    try:
        os.close(fd)
        shutil.copyfile(src, tmp_path)
        os.replace(tmp_path, dst)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except Exception:
            pass
        raise


def _profile_summary_lines(profile: Dict[str, Any]) -> str:
    """Build a compact two-line technical summary for the selector card."""
    amp = profile.get("amperage") or {}
    a_min = amp.get("min", "?")
    a_max = amp.get("max", "?")

    dc = profile.get("duty_cycle") or {}
    ratings = dc.get("ratings") or []
    dc_parts = []
    for row in ratings:
        try:
            dc_parts.append(f"{int(round(float(row[1]) * 100))}% @ {int(round(float(row[0])))}A")
        except Exception:
            pass
    dc_str = ", ".join(dc_parts) if dc_parts else "n/a"

    features = []
    if _pm.has_marking(profile):
        features.append("Marking")
    if _pm.has_dimple(profile):
        features.append("Dimpling")
    if not features:
        features.append("Cutting only")
    if profile.get("air_pressure"):
        features.append("Manual air")
    else:
        features.append("Auto air")

    sets = _pm.consumable_set_order(profile)
    line1 = f"Range: {a_min}-{a_max} A   |   Duty: {dc_str}"
    line2 = f"Tips: {len(sets)} sets   |   {' / '.join(features)}"
    return f"{line1}\n{line2}"


def build_selector_dialog(
    profiles: List[Dict[str, Any]],
    active_id: str,
    parent: Any = None,
    profiles_dir: str = "",
) -> Any:
    """Create the touch-friendly Plasma Machine selector QDialog."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import (
        QDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
        QWidget,
    )

    dlg = QDialog(parent)
    dlg.setWindowTitle("Plasma Machine")
    dlg.setModal(True)
    dlg.setMinimumWidth(640)
    dlg.setMaximumWidth(780)
    dlg.setStyleSheet(DIALOG_QSS)
    dlg.selected_machine_id = None  # type: ignore[attr-defined]

    root = QVBoxLayout(dlg)
    root.setContentsMargins(18, 16, 18, 16)
    root.setSpacing(10)

    title = QLabel("PLASMA MACHINE", dlg)
    title.setObjectName("ms_title")
    title.setAlignment(Qt.AlignCenter)
    root.addWidget(title)

    sub = QLabel(
        "Select the plasma cutter connected to the table.\n"
        "Materials, consumable sets, duty cycle, and wear tracking switch together.",
        dlg,
    )
    sub.setObjectName("ms_subtitle")
    sub.setAlignment(Qt.AlignCenter)
    sub.setWordWrap(True)
    root.addWidget(sub)

    scroll = QScrollArea(dlg)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setStyleSheet(f"QScrollArea {{ background: {C_BG}; }}")
    container = QWidget(scroll)
    container.setStyleSheet(f"background: {C_BG};")
    cl = QVBoxLayout(container)
    cl.setContentsMargins(2, 2, 2, 2)
    cl.setSpacing(10)

    if not profiles:
        empty = QLabel(
            f"No valid machine configs found in {profiles_dir or _pm.PROFILES_DIRNAME}/.",
            container,
        )
        empty.setObjectName("ms_warn")
        empty.setAlignment(Qt.AlignCenter)
        empty.setWordWrap(True)
        cl.addWidget(empty)
    else:
        for prof in profiles:
            mid = str(prof.get("id") or "")
            is_active = (mid == active_id)

            card = QFrame(container)
            card.setObjectName("ms_card_active" if is_active else "ms_card")
            hl = QHBoxLayout(card)
            hl.setContentsMargins(14, 12, 14, 12)
            hl.setSpacing(12)

            info_col = QVBoxLayout()
            info_col.setSpacing(4)

            top_row = QHBoxLayout()
            top_row.setSpacing(8)
            name_lbl = QLabel(str(prof.get("name") or mid), card)
            name_lbl.setObjectName("ms_card_name")
            top_row.addWidget(name_lbl)
            if is_active:
                badge = QLabel("ACTIVE", card)
                badge.setObjectName("ms_card_badge")
                top_row.addWidget(badge)
            top_row.addStretch(1)
            info_col.addLayout(top_row)

            meta_lbl = QLabel(_profile_summary_lines(prof), card)
            meta_lbl.setObjectName("ms_card_meta")
            meta_lbl.setWordWrap(True)
            info_col.addWidget(meta_lbl)

            hl.addLayout(info_col, 1)

            btn = QPushButton("ACTIVE" if is_active else "SELECT", card)
            btn.setObjectName("ms_pick_btn")
            btn.setEnabled(not is_active)
            if not is_active:
                def _on_pick(_checked=False, _mid=mid, _dlg=dlg):
                    _dlg.selected_machine_id = _mid
                    _dlg.accept()
                btn.clicked.connect(_on_pick)
            hl.addWidget(btn)

            cl.addWidget(card)

    cl.addStretch(1)
    scroll.setWidget(container)
    # Give enough height for 2-3 cards without unnecessary scrolling
    scroll.setMinimumHeight(min(360, max(160, len(profiles) * 110 + 16)))
    root.addWidget(scroll, 1)

    footer = QHBoxLayout()
    footer.addStretch(1)
    close_btn = QPushButton("CLOSE", dlg)
    close_btn.setObjectName("ms_cancel_btn")
    close_btn.setMinimumWidth(140)
    close_btn.clicked.connect(dlg.reject)
    footer.addWidget(close_btn)
    root.addLayout(footer)

    return dlg


def build_confirm_dialog(
    old_profile: Dict[str, Any],
    new_profile: Dict[str, Any],
    parent: Any = None,
) -> Any:
    """Create the touch-friendly confirmation dialog before switching machines."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

    dlg = QDialog(parent)
    dlg.setWindowTitle("Confirm Plasma Machine Switch")
    dlg.setModal(True)
    dlg.setMinimumWidth(520)
    dlg.setStyleSheet(DIALOG_QSS)

    root = QVBoxLayout(dlg)
    root.setContentsMargins(20, 18, 20, 18)
    root.setSpacing(12)

    title = QLabel("SWITCH PLASMA MACHINE?", dlg)
    title.setObjectName("ms_title")
    title.setAlignment(Qt.AlignCenter)
    root.addWidget(title)

    old_name = str(old_profile.get("name") or old_profile.get("id") or "Current")
    new_name = str(new_profile.get("name") or new_profile.get("id") or "New")

    body = QLabel(
        f"Switch from:\n  {old_name}\n\nto:\n  {new_name}\n\n"
        "This will:\n"
        "  • Save any material edits back to the current machine's file\n"
        "  • Load the new machine's material table\n"
        "  • Switch consumable sets, wear tracking, duty cycle, and prompts\n"
        "  • Reload any loaded G-code file",
        dlg,
    )
    body.setObjectName("ms_body")
    body.setWordWrap(True)
    root.addWidget(body)

    if not _pm.has_marking(new_profile) and not _pm.has_dimple(new_profile):
        note = QLabel(
            f"Note: {new_name} has no marking or dimpling chart. "
            "Any MARKAIR, MARKARGON, or DIMPLE layers will be skipped with a warning.",
            dlg,
        )
        note.setObjectName("ms_warn")
        note.setWordWrap(True)
        root.addWidget(note)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(12)
    cancel_btn = QPushButton("CANCEL", dlg)
    cancel_btn.setObjectName("ms_cancel_btn")
    cancel_btn.clicked.connect(dlg.reject)
    confirm_btn = QPushButton(f"SWITCH TO {_pm.machine_short_name(new_profile).upper()}", dlg)
    confirm_btn.setObjectName("ms_confirm_btn")
    confirm_btn.clicked.connect(dlg.accept)
    btn_row.addWidget(cancel_btn, 1)
    btn_row.addWidget(confirm_btn, 2)
    root.addLayout(btn_row)

    return dlg


class MachineSelectorController:
    """Manages the active plasma machine profile and SETTINGS -> UTILITIES button."""

    def __init__(self, handler: Any, status_obj: Any, linuxcnc_mod: Any):
        self.h = handler
        self.status = status_obj
        self.linuxcnc = linuxcnc_mod
        self.config_dir = getattr(getattr(handler, "PATHS", None), "CONFIGPATH", "") or os.path.dirname(os.path.abspath(__file__))
        self.profiles_dir = os.path.join(self.config_dir, _pm.PROFILES_DIRNAME)
        self.button = None
        self._last_enabled: Optional[bool] = None
        self._active_profile: Dict[str, Any] = {}

        # Load persisted machine choice immediately so downstream controllers
        # (duty_cycle, tip_change, kerf_review) see it at startup.
        self._init_active_profile()
        self._ensure_button()

    def _log(self, msg: str) -> None:
        try:
            self.status.emit("update-machine-log", f"Plasma Machine: {msg}", "TIME")
        except Exception:
            pass

    def _init_active_profile(self) -> None:
        prefs = getattr(self.h, "PREFS", None)
        saved_id = _pm.read_active_machine_id(config_dir=self.config_dir, prefs=prefs)
        _pm.clear_cache()
        try:
            prof = _pm.load_machine_profile(
                machine_id=saved_id,
                profiles_dir=self.profiles_dir,
                config_dir=self.config_dir,
                logger=self._log,
            )
        except Exception as exc:
            self._log(f"Saved machine '{saved_id}' unavailable ({exc}); using default.")
            prof = _pm.load_machine_profile(
                machine_id=None,
                profiles_dir=self.profiles_dir,
                config_dir=self.config_dir,
                logger=self._log,
            )
        self._active_profile = prof
        _pm.set_active_profile(prof)
        os.environ[_pm.ENV_MACHINE_ID] = str(prof.get("id") or _pm.DEFAULT_MACHINE_ID)

    @property
    def active_profile(self) -> Dict[str, Any]:
        return self._active_profile

    @property
    def active_id(self) -> str:
        return str(self._active_profile.get("id") or _pm.DEFAULT_MACHINE_ID)

    def _is_idle(self) -> bool:
        try:
            st = self.status.stat
            st.poll()
            if st.interp_state != self.linuxcnc.INTERP_IDLE:
                return False
            if getattr(st, "paused", False):
                return False
            return True
        except Exception:
            return True

    def _ensure_button(self) -> None:
        if self.button is not None:
            return
        w = getattr(self.h, "w", None)
        if w is None:
            return
        frame = getattr(w, "frame_48", None)
        set_offsets = getattr(w, "set_offsets", None)
        if frame is None or set_offsets is None:
            return
        lay = frame.layout()
        if lay is None:
            return

        from PyQt5.QtWidgets import QPushButton, QSizePolicy

        idx = lay.indexOf(set_offsets)
        if idx < 0:
            idx = lay.count()

        btn = QPushButton("PLASMA\nMACHINE", frame)
        btn.setObjectName("plasma_machine_btn")
        btn.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        btn.setMinimumSize(90, 50)
        btn.setMaximumSize(90, 50)
        btn.setToolTip(f"Active plasma cutter: {self._active_profile.get('name', self.active_id)}")
        btn.clicked.connect(self.open_dialog)
        lay.insertWidget(idx, btn)
        self.button = btn

    def tick(self) -> None:
        self._ensure_button()
        if self.button is None:
            return
        idle = self._is_idle()
        if idle != self._last_enabled:
            self.button.setEnabled(idle)
            self._last_enabled = idle

    def open_dialog(self) -> None:
        if not self._is_idle():
            self._log("Cannot switch plasma machine while a job is running or paused.")
            return
        _pm.clear_cache()
        profiles = _pm.discover_machine_profiles(profiles_dir=self.profiles_dir, logger=self._log)
        parent = getattr(self.h, "w", None)
        dlg = build_selector_dialog(
            profiles=profiles,
            active_id=self.active_id,
            parent=parent,
            profiles_dir=self.profiles_dir,
        )
        if not dlg.exec_():
            return
        picked_id = getattr(dlg, "selected_machine_id", None)
        if not picked_id or picked_id == self.active_id:
            return
        target = next((p for p in profiles if str(p.get("id")) == picked_id), None)
        if target is None:
            self._log(f"Selected profile '{picked_id}' not found.")
            return
        confirm = build_confirm_dialog(self._active_profile, target, parent=parent)
        if not confirm.exec_():
            return
        self.switch_machine(picked_id, target_profile=target)

    def _reload_live_materials(self) -> bool:
        """Reload QtPlasmaC's live material table in-place without restart."""
        mat_file = getattr(self.h, "materialFile", None)
        mats_obj = getattr(self.h, "MATS", None)
        if not mat_file or mats_obj is None:
            return False
        try:
            self.h.MATS = type(mats_obj)(mat_file)
            self.h.materialUpdate = True
            try:
                self.h.load_material_file(False)
            finally:
                self.h.materialUpdate = False
            if hasattr(self.h, "overlay_update"):
                try:
                    self.h.overlay_update(None)
                except Exception:
                    pass
            return True
        except Exception as exc:
            self._log(f"Live material reload failed ({exc}); restart QtPlasmaC to apply.")
            return False

    def switch_machine(
        self,
        new_machine_id: str,
        target_profile: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Switch the active plasma machine profile, preserving operator material edits."""
        if not self._is_idle():
            self._log("Switch refused: machine is not idle.")
            return False

        old_profile = self._active_profile
        old_id = self.active_id

        if target_profile is None:
            _pm.clear_cache()
            try:
                target_profile = _pm.load_machine_profile(
                    machine_id=new_machine_id,
                    profiles_dir=self.profiles_dir,
                    config_dir=self.config_dir,
                    logger=self._log,
                )
            except Exception as exc:
                self._log(f"Cannot switch to '{new_machine_id}': {exc}")
                return False

        new_id = str(target_profile.get("id") or new_machine_id)
        if new_id == old_id:
            return True

        # 1. Flush outgoing consumable wear before changing active profile
        tip_ctrl = getattr(self.h, "arcrunnerTipChange", None)
        if tip_ctrl is not None and hasattr(tip_ctrl, "flush_before_switch"):
            try:
                tip_ctrl.flush_before_switch()
            except Exception as exc:
                self._log(f"Warning flushing wear totals: {exc}")

        # 2. Save live material file back to outgoing machine's file in plasma_machines/
        live_mat = getattr(self.h, "materialFile", None)
        old_mat_dest = _pm.resolve_material_file(
            old_profile, profiles_dir=self.profiles_dir, config_dir=None
        )
        new_mat_src = _pm.resolve_material_file(
            target_profile, profiles_dir=self.profiles_dir, config_dir=self.config_dir
        )

        if live_mat and not os.path.isfile(new_mat_src):
            self._log(f"Switch refused: material file not found for '{new_id}' ({new_mat_src}).")
            try:
                from PyQt5.QtWidgets import QMessageBox
                self.h.dialog_show_ok(
                    QMessageBox.Warning,
                    "Material File Missing",
                    f"Can't switch to {target_profile.get('name', new_id)}.\n"
                    f"Its material file is missing:\n{os.path.basename(new_mat_src)}",
                )
            except Exception:
                pass
            return False

        if live_mat and os.path.isfile(live_mat):
            try:
                _atomic_copy(live_mat, old_mat_dest)
            except Exception as exc:
                self._log(f"Failed saving outgoing material file {old_mat_dest}: {exc}")
                return False

        # 3. Copy incoming machine's material file into live material file
        if live_mat and os.path.isfile(new_mat_src):
            try:
                _atomic_copy(new_mat_src, live_mat)
            except Exception as exc:
                self._log(f"Failed loading incoming material file {new_mat_src}: {exc}")
                return False
        elif live_mat:
            self._log(f"Warning: material file not found for '{new_id}' ({new_mat_src}).")

        # 4. Persist selection via self.PREFS and update in-process active profile
        prefs = getattr(self.h, "PREFS", None)
        if prefs is not None:
            try:
                prefs.putpref(_pm.PREF_MACHINE_ID, new_id, str, _pm.PREFS_SECTION)
            except Exception as exc:
                self._log(f"Warning saving machine preference: {exc}")

        self._active_profile = target_profile
        _pm.set_active_profile(target_profile)
        os.environ[_pm.ENV_MACHINE_ID] = new_id

        if self.button is not None:
            self.button.setToolTip(f"Active plasma cutter: {target_profile.get('name', new_id)}")

        # 5. Live-reload QtPlasmaC material table
        reloaded_ok = self._reload_live_materials()

        # 6. Reload all ArcRunner controllers that cache profile data
        duty_ctrl = getattr(self.h, "arcrunnerDuty", None)
        if duty_ctrl is not None and hasattr(duty_ctrl, "reload_profile"):
            try:
                duty_ctrl.reload_profile(target_profile)
            except Exception as exc:
                self._log(f"Duty cycle reload warning: {exc}")
        else:
            try:
                import duty_cycle as _dc
                _dc.reload_profile(target_profile)
            except Exception:
                pass

        if tip_ctrl is not None and hasattr(tip_ctrl, "reload_profile"):
            try:
                tip_ctrl.reload_profile(target_profile)
            except Exception as exc:
                self._log(f"Tip change reload warning: {exc}")
        else:
            try:
                import tip_change as _tc
                _tc.reload_profile(target_profile)
            except Exception:
                pass

        kerf_ctrl = getattr(self.h, "arcrunnerKerf", None)
        if kerf_ctrl is not None and hasattr(kerf_ctrl, "reload_profile"):
            try:
                kerf_ctrl.reload_profile(target_profile)
            except Exception as exc:
                self._log(f"Kerf filter reload warning: {exc}")
        else:
            # Fallback: reload loaded program directly if one is open
            try:
                st = self.status.stat
                st.poll()
                if getattr(st, "file", "") and hasattr(self.h, "file_reload_clicked"):
                    self.h.file_reload_clicked()
            except Exception:
                pass

        self._log(f"Switched active plasma cutter to {target_profile.get('name', new_id)}.")

        if not reloaded_ok:
            try:
                from PyQt5.QtWidgets import QMessageBox
                if hasattr(self.h, "dialog_show_ok"):
                    self.h.dialog_show_ok(
                        QMessageBox.Information,
                        "Restart Required",
                        f"Switched to {target_profile.get('name', new_id)}.\n"
                        "Please restart QtPlasmaC to finish reloading the material table.",
                    )
            except Exception:
                pass

        return True
