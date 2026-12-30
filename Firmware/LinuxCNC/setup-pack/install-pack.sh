#!/usr/bin/env bash
# install-pack.sh - torban.ca QtPlasmaC 2.9.10 setup pack
# Installs fonts, Powermax 45XP material table, torban.ca colors, laser offset,
# custom QSS fonts, user buttons, the ArcRunner splash + icon, the modal Torch/Laser gamepad
# subroutines, and the (not yet enabled) gamepad_postgui.hal template into a QtPlasmaC config.
# Also installs the dynamic-label TORCH MODE / LASER MODE toggle button (slot 14) and the
# UNITS MM / UNITS INCH button in the DRO top bar: qtplasmac_custom.py, user_periodic.py,
# arcrunner_postgui.hal. User buttons are 8 rows of 2 (slots 1-16); slots 17-18 are in the DRO
# top bar; slot 19 is G-CODE REF and slot 20 is CALC, the shop calculator (bottom row).
set -euo pipefail

PACK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_ROOT="${LINUXCNC_CONFIG_ROOT:-$HOME/linuxcnc/configs}"
STAMP="$(date +%Y%m%d-%H%M%S)"

if pgrep -f "qtvcp.*qtplasmac" >/dev/null 2>&1; then
    echo "QtPlasmaC is running. Close it first (it rewrites its .prefs file on exit), then run this again."
    exit 1
fi

# ---------- 1. Fonts ----------
FONT_DST="$HOME/.local/share/fonts/torban-ca"
mkdir -p "$FONT_DST"
cp -f "$PACK_DIR"/fonts/*.otf "$PACK_DIR"/fonts/*.ttf "$FONT_DST"/ 2>/dev/null || true
if command -v fc-cache >/dev/null 2>&1; then
    fc-cache -f "$FONT_DST" >/dev/null 2>&1 || fc-cache -f >/dev/null 2>&1 || true
fi
echo "Fonts installed to $FONT_DST"

# ---------- 2. Find the QtPlasmaC config ----------
if [ ! -d "$CONFIG_ROOT" ]; then
    echo "No $CONFIG_ROOT directory found."
    echo "Launch the QtPlasmaC sample config once first (Applications -> CNC -> LinuxCNC -> sample configs -> qtplasmac), then run this again."
    exit 1
fi

mapfile -t CANDIDATES < <(find "$CONFIG_ROOT" -mindepth 1 -maxdepth 2 -type d -iname '*qtplasmac*' | sort)
if [ "${#CANDIDATES[@]}" -eq 0 ]; then
    echo "No QtPlasmaC config found under $CONFIG_ROOT."
    echo "Launch qtplasmac_l_metric (sample config sim/qtplasmac) once and copy it to your home folder, then run this again."
    exit 1
fi

# Prefer a directory that holds qtplasmac_l_metric.ini, then one already launched (has a .prefs), else the first.
CFG=""
for d in "${CANDIDATES[@]}"; do
    if [ -f "$d/qtplasmac_l_metric.ini" ]; then CFG="$d"; break; fi
done
if [ -z "$CFG" ]; then
    for d in "${CANDIDATES[@]}"; do
        if compgen -G "$d/*.prefs" >/dev/null; then CFG="$d"; break; fi
    done
fi
[ -z "$CFG" ] && CFG="${CANDIDATES[0]}"
if [ "${#CANDIDATES[@]}" -gt 1 ]; then
    echo "Found several QtPlasmaC configs; using: $CFG"
    printf '  %s\n' "${CANDIDATES[@]}"
fi

# Pick the INI: qtplasmac_l_metric.ini if present, else a metric ini, else any ini.
INI=""
if [ -f "$CFG/qtplasmac_l_metric.ini" ]; then
    INI="$CFG/qtplasmac_l_metric.ini"
else
    for f in "$CFG"/*.ini; do
        [ -e "$f" ] || continue
        case "$f" in *metric*) INI="$f"; break;; esac
        [ -z "$INI" ] && INI="$f"
    done
fi
if [ -z "$INI" ]; then
    echo "No .ini file found in $CFG. Launch the QtPlasmaC config once first, then run this again."
    exit 1
fi

# Machine name = [EMC] MACHINE, following #INCLUDE files (sample sim keeps it in qtplasmac_metric_ini.inc).
MACHINE="$(python3 - "$INI" <<'PY'
import os, re, sys
def machine(path, depth=0):
    if depth > 4 or not os.path.isfile(path):
        return None
    inc = []
    in_emc = False
    for raw in open(path, encoding="utf-8", errors="replace"):
        line = raw.strip()
        m = re.match(r"#\s*INCLUDE\s+(\S+)", line, re.I)
        if m:
            inc.append(m.group(1)); continue
        if line.startswith("["):
            in_emc = line.upper().startswith("[EMC]")
            continue
        if in_emc and "=" in line and line.split("=", 1)[0].strip().upper() == "MACHINE":
            return line.split("=", 1)[1].strip()
    for i in inc:
        r = machine(os.path.join(os.path.dirname(path), i), depth + 1)
        if r:
            return r
    return None
print(machine(sys.argv[1]) or "")
PY
)"
if [ -z "$MACHINE" ]; then
    MACHINE="$(basename "$INI" .ini)"
    echo "Could not read [EMC] MACHINE from $INI; assuming machine name '$MACHINE'."
fi

PREFS="$CFG/$MACHINE.prefs"
MATERIAL="$CFG/${MACHINE}_material.cfg"
echo "Config:   $CFG"
echo "INI:      $INI"
echo "Machine:  $MACHINE"
echo "Prefs:    $PREFS"
echo "Material: $MATERIAL"

# ---------- 3. Backups ----------
backup() {
    if [ -f "$1" ]; then
        cp -p "$1" "$1.bak-$STAMP"
        echo "Backup:   $1.bak-$STAMP"
    fi
}
backup "$MATERIAL"
backup "$PREFS"
for f in "$CFG"/*.ini "$CFG/qtplasmac_custom.qss" "$CFG/dro_units.py"; do
    [ -e "$f" ] && backup "$f"
done

# ---------- 4. Material table ----------
# Keep the live material table of whichever plasma machine is selected.
ACTIVE_PM=""
if [ -f "$PREFS" ]; then
    ACTIVE_PM="$(sed -n '/^\[ARCRUNNER_MACHINE\]/,/^\[/ s/^Plasma machine *= *//p' "$PREFS" | head -n1 | tr -d '\r')"
fi
if [ -n "$ACTIVE_PM" ] && [ "$ACTIVE_PM" != "powermax45xp" ] && [ -f "$MATERIAL" ]; then
    echo "  kept $MATERIAL for plasma machine $ACTIVE_PM"
else
    cp -f "$PACK_DIR/qtplasmac-metric_material.cfg" "$MATERIAL"
fi

# ---------- 5. Prefs: colors, laser offset, buttons (line based, keeps comments/format) ----------
if [ ! -f "$PREFS" ]; then
    # Not launched yet: seed from the sample prefs shipped in the copied sim folder, if present.
    SEED=""
    for s in "$CFG/$MACHINE.prefs" "$CFG/qtplasmac-metric.prefs"; do
        [ -f "$s" ] && [ "$s" != "$PREFS" ] && SEED="$s" && break
    done
    if [ -n "$SEED" ]; then
        cp -p "$SEED" "$PREFS"
        echo "Created $PREFS from $SEED"
    else
        printf '[GUI_OPTIONS]\nCustom style = None\n' > "$PREFS"
        echo "Created a new $PREFS (QtPlasmaC fills in its defaults on first launch)"
    fi
fi

cp -f "$PACK_DIR/dro_units.py" "$CFG/dro_units.py"
chmod +x "$CFG/dro_units.py"
cp -f "$PACK_DIR/window_ctl.py" "$CFG/window_ctl.py"
chmod +x "$CFG/window_ctl.py"
cp -f "$PACK_DIR/open_manual.py" "$CFG/open_manual.py"
chmod +x "$CFG/open_manual.py"
cp -f "$PACK_DIR/gcode_reference.py" "$CFG/gcode_reference.py"
chmod +x "$CFG/gcode_reference.py"
cp -f "$PACK_DIR/band_frame.py" "$CFG/band_frame.py"
chmod +x "$CFG/band_frame.py"
cp -f "$PACK_DIR/cut_setup.py" "$CFG/cut_setup.py"
chmod +x "$CFG/cut_setup.py"
if [ -f "$PACK_DIR/ArcRunner_Manual.pdf" ]; then
    cp -f "$PACK_DIR/ArcRunner_Manual.pdf" "$CFG/ArcRunner_Manual.pdf"
elif [ -f "$PACK_DIR/../ArcRunner_Manual.pdf" ]; then
    cp -f "$PACK_DIR/../ArcRunner_Manual.pdf" "$CFG/ArcRunner_Manual.pdf"
fi

python3 - "$PREFS" "$INI" <<'PY'
import os, re, sys
path = sys.argv[1]
ini_path = sys.argv[2]
lines = open(path, encoding="utf-8", errors="replace").read().splitlines()

def read_ini_float(fp, section, key, depth=0):
    if depth > 4 or not os.path.isfile(fp):
        return None
    inc = []
    in_sec = False
    for raw in open(fp, encoding="utf-8", errors="replace"):
        line = raw.strip()
        m = re.match(r"#\s*INCLUDE\s+(\S+)", line, re.I)
        if m:
            inc.append(m.group(1)); continue
        if line.startswith("[") and line.endswith("]"):
            in_sec = line[1:-1].strip().upper() == section.upper()
            continue
        if in_sec and "=" in line and not line.startswith(("#", ";")):
            k, v = line.split("=", 1)
            if k.strip().upper() == key.upper():
                try:
                    return float(v.split("#")[0].strip())
                except ValueError:
                    pass
    for i in inc:
        r = read_ini_float(os.path.join(os.path.dirname(fp), i), section, key, depth + 1)
        if r is not None:
            return r
    return None

def find_section(name):
    start = None
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith("[") and s.endswith("]"):
            if start is not None:
                return start, i
            if s[1:-1].strip() == name:
                start = i
    if start is not None:
        return start, len(lines)
    return None

def set_opt(section, key, value):
    loc = find_section(section)
    if loc is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        lines.append(f"{key} = {value}")
        return
    a, b = loc
    for i in range(a + 1, b):
        s = lines[i].strip()
        if "=" in s and not s.startswith(("#", ";")) and s.split("=", 1)[0].strip() == key:
            lines[i] = f"{key} = {value}"
            return
    # insert before trailing blank lines of the section
    j = b
    while j - 1 > a and not lines[j - 1].strip():
        j -= 1
    lines.insert(j, f"{key} = {value}")

def get_opt(section, key):
    loc = find_section(section)
    if loc is None:
        return None
    a, b = loc
    for i in range(a + 1, b):
        s = lines[i].strip()
        if "=" in s and not s.startswith(("#", ";")) and s.split("=", 1)[0].strip() == key:
            return s.split("=", 1)[1].strip()
    return None

colors = {
    "Foreground": "#5cff8d",
    "Highlight": "#00ff66",
    "LED": "#00ff66",
    "Background": "#050906",
    "Background Alt": "#0b140d",
    "Frames": "#2ee06b",
    "Estop": "#ff4d4d",
    "Disabled": "#2d7545",
    "Preview": "#040805",
}
for k, v in colors.items():
    set_opt("COLOR_OPTIONS", k, v)

# Custom stylesheet mode would ignore COLOR_OPTIONS and qtplasmac_custom.qss; keep standard styling.
cs = get_opt("GUI_OPTIONS", "Custom style")
if cs is not None and cs != "None":
    print(f"Note: [GUI_OPTIONS] Custom style was '{cs}'; set to None so colors + qtplasmac_custom.qss apply.")
set_opt("GUI_OPTIONS", "Custom style", "None")

# Non-zero laser offset makes the LASER button appear in the DRO panel. Sample value until calibrated.
set_opt("LASER_OFFSET", "X axis", "0.0")
set_opt("LASER_OFFSET", "Y axis", "-50.0")

# Compute safe PARK coordinates 5 mm inside [AXIS_Z]/[AXIS_Y] MAX_LIMIT (works on both sim and 4x4 table).
z_max = read_ini_float(ini_path, "AXIS_Z", "MAX_LIMIT")
y_max = read_ini_float(ini_path, "AXIS_Y", "MAX_LIMIT")
park_z = round(max(0.0, z_max - 5.0), 1) if z_max is not None else 90.0
park_y = round(max(0.0, y_max - 5.0), 1) if y_max is not None else 595.0
# Unit-safe multiplier: 1.0 in G21 (mm), 1/25.4 in G20 (inches), so G53 buttons work in either mode.
u = "[[#<_metric>*24.4+1]/25.4]"
park_code = f"G90 G53 G0 Z[{park_z:g}*{u}] \\ G90 G53 G0 X0 Y[{park_y:g}*{u}]"
home_code = f"G90 G53 G0 X[#<_ini[joint_0]home>*{u}] Y[#<_ini[joint_1]home>*{u}] Z[#<_ini[joint_3]home>*{u}]"

# Snapshot any existing buttons by normalized name so stock QtPlasmaC codes are preserved verbatim.
existing_by_name = {}
for n in range(1, 21):
    nm = (get_opt("BUTTONS", f"{n} Name") or "").strip()
    cd = (get_opt("BUTTONS", f"{n} Code") or "").strip()
    if nm and cd:
        existing_by_name[nm.upper()] = (nm, cd)

def keep(default_name, fallback_code):
    hit = existing_by_name.get(default_name.upper())
    return hit if hit else (default_name, fallback_code)

def keep_renamed(old_names, new_name, fallback_code):
    # Like keep(), but the button gets a new label. The code is kept from the
    # existing button, found by its old name (or by the new name on a re-run).
    for nm in list(old_names) + [new_name]:
        hit = existing_by_name.get(nm.upper())
        if hit:
            return (new_name, hit[1])
    return (new_name, fallback_code)

# Clean paired 2-column layout: 8 rows of 2 below EDIT / MDI (Dec 27, 2026).
# LASER HEIGHT was removed (a leftover from the angled-laser idea), and
# UNITS MM / UNITS INCH moved to the DRO top bar, where user_periodic.py adds
# its own button between WCS and CAMERA.
# CP-25: GOTO HOME moved to the DRO top bar next to HOME ALL. It stays a real
# user button in slot 17, and user_periodic.py moves that button widget into the
# DRO bar, so QtPlasmaC still runs its G-code and applies its enable rules.
# FRAME was renamed BOX FRAME (stock rectangle) and BAND FRAME was added beside
# it (rubber-band outline, handled by qtplasmac_custom.py). CHANGE TIP moved
# next to SAFE PARK. Slots 18-20 are left empty and hidden, and user_periodic.py
# lets the remaining rows grow taller to fill the panel.
layout = [
    # Row 1
    ("FULL\\SCREEN", "%./window_ctl.py fullscreen"),
    ("EXIT", "%./window_ctl.py close"),
    # Row 2
    keep("PROBE\\TEST", "probe-test 10"),
    keep("TORCH\\PULSE", "torch-pulse 0.5"),
    # Row 3
    keep("SINGLE\\CUT", "single-cut"),
    keep("NORMAL\\CUT", "normal-cut"),
    # Row 4: BOX FRAME was FRAME (FRAMING before that). BAND FRAME runs
    # %./band_frame.py, a no-op; qtplasmac_custom.py does the work on press.
    keep_renamed(["FRAME", "FRAMING"], "BOX\\FRAME", "framing f7500"),
    ("BAND\\FRAME", "%./band_frame.py"),
    # Row 5: CHANGE TIP was CHANGE CONS. SAFE PARK was PARK.
    keep_renamed(["CHANGE\\CONS"], "CHANGE\\TIP", "change-consumables"),
    keep_renamed(["PARK"], "SAFE\\PARK", park_code),
    # Row 6
    ("WATER\\UP", "toggle-halpin qtplasmac.ext_out_0"),
    ("WATER\\DOWN", "toggle-halpin qtplasmac.ext_out_1"),
    # Row 7
    # Slot 14, beside AUTO DRAIN: toggles qtplasmac.laser_touch; arcrunner_postgui.hal turns
    # each flip into a toggle of the shared Torch/Laser latch, and user_periodic.py
    # relabels the button TORCH MODE / LASER MODE.
    ("AUTO\\DRAIN", "toggle-halpin qtplasmac.ext_out_2"),
    ("TORCH\\MODE", "toggle-halpin qtplasmac.laser_touch"),
    # Row 8
    ("ARC\\MANUAL", "%./open_manual.py"),
    ("QT\\MANUAL", "user-manual"),
    # Slot 17: GOTO HOME, shown in the DRO top bar next to HOME ALL.
    keep("GOTO\\HOME", home_code),
    # Slot 18: CUT SETUP, shown in the DRO top bar beside GOTO HOME.
    ("CUT\\SETUP", "%./cut_setup.py"),
    # Row 9 (bottom row of BUTTONS, Dec 28, 2026):
    # Slot 19: G-CODE REF opens the G-code cheat sheet (gcode_reference.py).
    # An external % command is always enabled, so it also works while a job runs.
    ("G-CODE\\REF", "%./gcode_reference.py"),
    # Slot 20: CALC, opens LinuxCNC's built-in calculator as a shop calculator
    # (shop_calc.py, loaded by qtplasmac_custom.py). QtPlasmaC needs both a name
    # and a code, so it keeps a harmless external no-op command, which also
    # makes QtPlasmaC keep the button always enabled. shop_calc.py takes over
    # the press, so the no-op command is not run and nothing moves.
    ("CALC", "%/bin/true"),
]

for slot, (name, code) in enumerate(layout, start=1):
    set_opt("BUTTONS", f"{slot} Name", name)
    set_opt("BUTTONS", f"{slot} Code", code)
    print(f"Button {slot:2d}: {name.replace(chr(92), ' '):14s} ->  {code}")

for slot in range(len(layout) + 1, 21):
    set_opt("BUTTONS", f"{slot} Name", "")
    set_opt("BUTTONS", f"{slot} Code", "")

open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY

# ---------- 5b. Dynamic-label buttons: custom pins + periodic label updater ----------
# qtplasmac_custom.py creates qtplasmac.laser_touch and qtplasmac.units_toggle at startup.
# user_periodic.py rewrites the TORCH MODE / LASER MODE label (found by its code) and the
# DRO top bar UNITS MM / UNITS INCH label every ~100 ms.
for f in qtplasmac_custom.py user_periodic.py plasma_machine.py machine_selector.py duty_cycle.py tip_change.py job_estimate.py axis_goto.py shop_calc.py sheet_align.py kerf_core.py kerf_review.py custom_filter.py arcrunner_postgui.hal; do
    if [ ! -f "$PACK_DIR/$f" ]; then
        echo "Missing $PACK_DIR/$f"
        exit 1
    fi
done
for f in qtplasmac_custom.py user_periodic.py; do
    if [ -f "$CFG/$f" ] && ! cmp -s "$PACK_DIR/$f" "$CFG/$f"; then
        if grep -q "ArcRunner setup pack" "$CFG/$f"; then
            backup "$CFG/$f"
        else
            # Someone else's custom code: keep it, install ours beside it.
            cp -f "$PACK_DIR/$f" "$CFG/$f.arcrunner"
            echo "WARNING: $CFG/$f already exists and was not written by this setup pack."
            echo "         Left unchanged; the setup-pack version was saved as $CFG/$f.arcrunner."
            echo "         Merge the two by hand, or these toggle buttons will not work."
            continue
        fi
    fi
    cp -f "$PACK_DIR/$f" "$CFG/$f"
    echo "Dynamic-label helper -> $CFG/$f"
done

# plasma_machine.py, machine_selector.py & plasma_machines/: plasma cutter profile data.
if [ -f "$CFG/plasma_machine.py" ] && ! cmp -s "$PACK_DIR/plasma_machine.py" "$CFG/plasma_machine.py"; then
    backup "$CFG/plasma_machine.py"
fi
cp -f "$PACK_DIR/plasma_machine.py" "$CFG/plasma_machine.py"
if [ -f "$CFG/machine_selector.py" ] && ! cmp -s "$PACK_DIR/machine_selector.py" "$CFG/machine_selector.py"; then
    backup "$CFG/machine_selector.py"
fi
cp -f "$PACK_DIR/machine_selector.py" "$CFG/machine_selector.py"
mkdir -p "$CFG/plasma_machines"
# Never overwrite existing machine configs (.json) or material tables (.cfg) on reinstall,
# so user edits and custom-added machines are preserved.
for pmf in "$PACK_DIR"/plasma_machines/*.json "$PACK_DIR"/plasma_machines/*.cfg; do
    [ -f "$pmf" ] || continue
    pmbase="$(basename "$pmf")"
    if [ ! -f "$CFG/plasma_machines/$pmbase" ]; then
        cp "$pmf" "$CFG/plasma_machines/$pmbase"
    else
        echo "  kept existing $CFG/plasma_machines/$pmbase"
    fi
done
if [ -f "$PACK_DIR/plasma_machines/README.md" ]; then
    cp -f "$PACK_DIR/plasma_machines/README.md" "$CFG/plasma_machines/README.md"
fi
echo "Plasma machine profiles -> $CFG/plasma_machine.py + $CFG/machine_selector.py + $CFG/plasma_machines/"

# duty_cycle.py: plasma duty-cycle limiter module (imported by qtplasmac_custom.py).
if [ -f "$CFG/duty_cycle.py" ] && ! cmp -s "$PACK_DIR/duty_cycle.py" "$CFG/duty_cycle.py"; then
    backup "$CFG/duty_cycle.py"
fi
cp -f "$PACK_DIR/duty_cycle.py" "$CFG/duty_cycle.py"
echo "Duty-cycle limiter -> $CFG/duty_cycle.py"

# job_estimate.py: job time estimate readout (imported by qtplasmac_custom.py).
if [ -f "$CFG/job_estimate.py" ] && ! cmp -s "$PACK_DIR/job_estimate.py" "$CFG/job_estimate.py"; then
    backup "$CFG/job_estimate.py"
fi
cp -f "$PACK_DIR/job_estimate.py" "$CFG/job_estimate.py"
echo "Job time estimate -> $CFG/job_estimate.py"

# axis_goto.py: per-axis GO buttons in the DRO (imported by qtplasmac_custom.py).
if [ -f "$CFG/axis_goto.py" ] && ! cmp -s "$PACK_DIR/axis_goto.py" "$CFG/axis_goto.py"; then
    backup "$CFG/axis_goto.py"
fi
cp -f "$PACK_DIR/axis_goto.py" "$CFG/axis_goto.py"
echo "Axis GO buttons -> $CFG/axis_goto.py"

# shop_calc.py: CALC button (slot 20) opens the built-in calculator (imported by qtplasmac_custom.py).
if [ -f "$CFG/shop_calc.py" ] && ! cmp -s "$PACK_DIR/shop_calc.py" "$CFG/shop_calc.py"; then
    backup "$CFG/shop_calc.py"
fi
cp -f "$PACK_DIR/shop_calc.py" "$CFG/shop_calc.py"
echo "CALC calculator button -> $CFG/shop_calc.py"

# frame_speed.py: FRAME SPEED setting on the SETTINGS tab (imported by qtplasmac_custom.py).
if [ ! -f "$PACK_DIR/frame_speed.py" ]; then
    echo "Missing $PACK_DIR/frame_speed.py"
    exit 1
fi
if [ -f "$CFG/frame_speed.py" ] && ! cmp -s "$PACK_DIR/frame_speed.py" "$CFG/frame_speed.py"; then
    backup "$CFG/frame_speed.py"
fi
cp -f "$PACK_DIR/frame_speed.py" "$CFG/frame_speed.py"
echo "FRAME SPEED setting -> $CFG/frame_speed.py"

# sheet_align.py: ArcRunner SHEET ALIGN flow on the DRO laser button (imported by qtplasmac_custom.py).
if [ -f "$CFG/sheet_align.py" ] && ! cmp -s "$PACK_DIR/sheet_align.py" "$CFG/sheet_align.py"; then
    backup "$CFG/sheet_align.py"
fi
cp -f "$PACK_DIR/sheet_align.py" "$CFG/sheet_align.py"
echo "Sheet alignment button -> $CFG/sheet_align.py"

# preview_goto.py: safe one-shot preview tap-to-go target button (imported by qtplasmac_custom.py).
if [ -f "$CFG/preview_goto.py" ] && ! cmp -s "$PACK_DIR/preview_goto.py" "$CFG/preview_goto.py"; then
    backup "$CFG/preview_goto.py"
fi
cp -f "$PACK_DIR/preview_goto.py" "$CFG/preview_goto.py"
echo "Preview tap-to-go button -> $CFG/preview_goto.py"

# preview_overlay.py: always-on torch/laser crosshairs, STOCK layer, and saved fixtures.
if [ -f "$CFG/preview_overlay.py" ] && ! cmp -s "$PACK_DIR/preview_overlay.py" "$CFG/preview_overlay.py"; then
    backup "$CFG/preview_overlay.py"
fi
cp -f "$PACK_DIR/preview_overlay.py" "$CFG/preview_overlay.py"
echo "Preview overlay -> $CFG/preview_overlay.py"

# param_overlay.py: plain-language green cut-parameter row on the preview (imported by qtplasmac_custom.py).
if [ -f "$CFG/param_overlay.py" ] && ! cmp -s "$PACK_DIR/param_overlay.py" "$CFG/param_overlay.py"; then
    backup "$CFG/param_overlay.py"
fi
cp -f "$PACK_DIR/param_overlay.py" "$CFG/param_overlay.py"
echo "Preview cut-parameter readout -> $CFG/param_overlay.py"

# Sample arcrunner_fixtures.gc: copy only if no fixtures file exists yet.
FIXTURES_DIR="$HOME/linuxcnc/nc_files/G-Code"
FIXTURES_DST="$FIXTURES_DIR/arcrunner_fixtures.gc"
if [ -f "$PACK_DIR/arcrunner_fixtures.gc" ] && [ ! -f "$FIXTURES_DST" ]; then
    mkdir -p "$FIXTURES_DIR"
    cp "$PACK_DIR/arcrunner_fixtures.gc" "$FIXTURES_DST"
    echo "Sample fixtures file -> $FIXTURES_DST"
fi

# tip_change.py: tip-change consumable-life reset prompts (imported by qtplasmac_custom.py).
if [ -f "$CFG/tip_change.py" ] && ! cmp -s "$PACK_DIR/tip_change.py" "$CFG/tip_change.py"; then
    backup "$CFG/tip_change.py"
fi
cp -f "$PACK_DIR/tip_change.py" "$CFG/tip_change.py"
echo "Tip-change reset prompts -> $CFG/tip_change.py"

# ArcRunner LightBurn kerf and speed filter (kerf_core.py, kerf_review.py, custom_filter.py).
for kf in kerf_core.py kerf_review.py custom_filter.py; do
    if [ -f "$CFG/$kf" ] && ! cmp -s "$PACK_DIR/$kf" "$CFG/$kf"; then
        backup "$CFG/$kf"
    fi
    cp -f "$PACK_DIR/$kf" "$CFG/$kf"
done
echo "LightBurn kerf filter -> $CFG/{kerf_core.py,kerf_review.py,custom_filter.py}"

# arcrunner_postgui.hal: always loaded (safe without the gamepad).
if [ -f "$CFG/arcrunner_postgui.hal" ] && ! cmp -s "$PACK_DIR/arcrunner_postgui.hal" "$CFG/arcrunner_postgui.hal"; then
    backup "$CFG/arcrunner_postgui.hal"
fi
cp -f "$PACK_DIR/arcrunner_postgui.hal" "$CFG/arcrunner_postgui.hal"
echo "ArcRunner postgui HAL -> $CFG/arcrunner_postgui.hal"

# ---------- 6. Fonts stylesheet (appended by QtPlasmaC to its standard style) ----------
cp -f "$PACK_DIR/torban_ca.qss" "$CFG/qtplasmac_custom.qss"

# ---------- 7. ArcRunner splash screen and desktop icon ----------
# Copy the ASCII boot splash next to the INI. LinuxCNC looks for INTRO_GRAPHIC
# in the same folder as the INI file.
if [ ! -f "$PACK_DIR/arcrunner-splash.png" ]; then
    echo "Missing $PACK_DIR/arcrunner-splash.png"
    exit 1
fi
cp -f "$PACK_DIR/arcrunner-splash.png" "$CFG/arcrunner-splash.png"
if [ ! -f "$PACK_DIR/arcrunner-icon.png" ]; then
    echo "Missing $PACK_DIR/arcrunner-icon.png"
    exit 1
fi
cp -f "$PACK_DIR/arcrunner-icon.png" "$CFG/arcrunner-icon.png"

# Set INTRO_GRAPHIC and INTRO_TIME under [DISPLAY] in the INI.
# If a key is already there, rewrite that line; otherwise add it under [DISPLAY].
python3 - "$INI" <<'PY'
import sys
path = sys.argv[1]
lines = open(path, encoding="utf-8", errors="replace").read().splitlines()

def find_section(name):
    start = None
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith("[") and s.endswith("]"):
            if start is not None:
                return start, i
            if s[1:-1].strip().upper() == name.upper():
                start = i
    if start is not None:
        return start, len(lines)
    return None

def set_ini(section, key, value):
    loc = find_section(section)
    if loc is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        lines.append(f"{key} = {value}")
        return "added section"
    a, b = loc
    for i in range(a + 1, b):
        s = lines[i].strip()
        if s.startswith(("#", ";")) or "=" not in s:
            continue
        if s.split("=", 1)[0].strip().upper() == key.upper():
            lines[i] = f"{key} = {value}"
            return "updated"
    # Insert before any #INCLUDE in this section. Lines after an #INCLUDE
    # belong to whatever section the included file ends in, not [DISPLAY].
    j = b
    for i in range(a + 1, b):
        if lines[i].strip().upper().startswith("#INCLUDE") or lines[i].strip().upper().startswith("# INCLUDE"):
            j = i
            break
    while j - 1 > a and not lines[j - 1].strip():
        j -= 1
    lines.insert(j, f"{key} = {value}")
    return "added"

for key, value in (
    ("INTRO_GRAPHIC", "arcrunner-splash.png"),
    ("INTRO_TIME", "4"),
    ("TITLE", "ArcRunner"),
    ("ICON", "arcrunner-icon.png"),
):
    how = set_ini("DISPLAY", key, value)
    print(f"INI [DISPLAY] {key} = {value} ({how})")

# Ensure [DISPLAY] DISPLAY = qtvcp ... includes -f (full-screen, no OS title bar).
loc = find_section("DISPLAY")
if loc is not None:
    a, b = loc
    for i in range(a + 1, b):
        st = lines[i].strip()
        if st.startswith(("#", ";")) or "=" not in st:
            continue
        k, v = st.split("=", 1)
        if k.strip().upper() == "DISPLAY":
            parts = v.strip().split()
            if parts and parts[0] == "qtvcp":
                parts = [tok for tok in parts if tok != "-m"]
                if "-f" not in parts:
                    parts.insert(1, "-f")
                new_v = " ".join(parts)
                lines[i] = f"DISPLAY = {new_v}"
                print(f"INI [DISPLAY] DISPLAY = {new_v} (fullscreen)")
            break

open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY

# Desktop / panel icon. ~/.local/share/icons is the per-user icon folder.
if [ ! -f "$PACK_DIR/arcrunner-icon.png" ]; then
    echo "Missing $PACK_DIR/arcrunner-icon.png"
    exit 1
fi
ICON_DST="$HOME/.local/share/icons"
mkdir -p "$ICON_DST"
cp -f "$PACK_DIR/arcrunner-icon.png" "$ICON_DST/arcrunner-icon.png"

# If the QtPlasmaC desktop shortcut exists, point it at the ArcRunner icon and name.
# The Icon= line gets the real home path, because .desktop files do not expand $HOME.
DESKTOP="$HOME/Desktop/QtPlasmaC.desktop"
if [ -f "$DESKTOP" ]; then
    backup "$DESKTOP"
    python3 - "$DESKTOP" "$ICON_DST/arcrunner-icon.png" <<'PY'
import sys
path, icon = sys.argv[1], sys.argv[2]
lines = open(path, encoding="utf-8", errors="replace").read().splitlines()

def set_key(key, value):
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith(("#", ";")) or "=" not in s:
            continue
        if s.split("=", 1)[0].strip() == key:
            lines[i] = f"{key}={value}"
            return
    # insert after [Desktop Entry] if present, else append
    for i, l in enumerate(lines):
        if l.strip() == "[Desktop Entry]":
            lines.insert(i + 1, f"{key}={value}")
            return
    lines.append(f"{key}={value}")

set_key("Icon", icon)
set_key("Name", "ArcRunner")
open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
    echo "Desktop shortcut updated: $DESKTOP"
else
    echo "No $DESKTOP; desktop shortcut left unchanged."
fi

# ---------- 8. Gamepad subroutines and gamepad HAL template ----------
# Five modal Torch/Laser + safe-Z subroutines called by the gamepad buttons.
SUB_DST="$HOME/linuxcnc/nc_files/subroutines"
for s in goto_torch goto_laser zero_x zero_y zero_xy; do
    if [ ! -f "$PACK_DIR/subroutines/$s.ngc" ]; then
        echo "Missing $PACK_DIR/subroutines/$s.ngc"
        exit 1
    fi
done
mkdir -p "$SUB_DST"
for s in goto_torch goto_laser zero_x zero_y zero_xy; do
    # Keep a backup if an existing subroutine was edited (for example a calibrated laser offset).
    if [ -f "$SUB_DST/$s.ngc" ] && ! cmp -s "$PACK_DIR/subroutines/$s.ngc" "$SUB_DST/$s.ngc"; then
        backup "$SUB_DST/$s.ngc"
    fi
    cp -f "$PACK_DIR/subroutines/$s.ngc" "$SUB_DST/$s.ngc"
done
echo "Gamepad subroutines -> $SUB_DST"

# Sample framing program: two parts, a hole, and a parabola. It selects material 0
# and uses that material's cut feed rate, so QtPlasmaC does not warn about F2000.
if [ ! -f "$PACK_DIR/arcrunner_frame_test.ngc" ]; then
    echo "Missing $PACK_DIR/arcrunner_frame_test.ngc"
    exit 1
fi
NC_DST="$HOME/linuxcnc/nc_files"
mkdir -p "$NC_DST"
if [ -f "$NC_DST/arcrunner_frame_test.ngc" ] && ! cmp -s "$PACK_DIR/arcrunner_frame_test.ngc" "$NC_DST/arcrunner_frame_test.ngc"; then
    backup "$NC_DST/arcrunner_frame_test.ngc"
fi
cp -f "$PACK_DIR/arcrunner_frame_test.ngc" "$NC_DST/arcrunner_frame_test.ngc"
echo "Frame test program -> $NC_DST/arcrunner_frame_test.ngc"

# Gamepad HAL template: copied next to the INI, but NOT enabled (see note at the end).
if [ ! -f "$PACK_DIR/gamepad_postgui.hal" ]; then
    echo "Missing $PACK_DIR/gamepad_postgui.hal"
    exit 1
fi
if [ -f "$CFG/gamepad_postgui.hal" ] && ! cmp -s "$PACK_DIR/gamepad_postgui.hal" "$CFG/gamepad_postgui.hal"; then
    backup "$CFG/gamepad_postgui.hal"
fi
cp -f "$PACK_DIR/gamepad_postgui.hal" "$CFG/gamepad_postgui.hal"
echo "Gamepad HAL template -> $CFG/gamepad_postgui.hal (not enabled)"

# ClearPath-SD on-demand rehoming files (real M720q / Mesa 7I76E machine only; NOT enabled here
# so simulator configs without hm2_7i76e hardware keep starting cleanly).
for f in clearpath_rehome.comp clearpath_rehome.hal arcrunner_homing.ini clearpath_msp_settings.md; do
    if [ ! -f "$PACK_DIR/$f" ]; then
        echo "Missing $PACK_DIR/$f"
        exit 1
    fi
    if [ -f "$CFG/$f" ] && ! cmp -s "$PACK_DIR/$f" "$CFG/$f"; then
        backup "$CFG/$f"
    fi
    cp -f "$PACK_DIR/$f" "$CFG/$f"
done
echo "ClearPath-SD rehoming files -> $CFG/ (real machine only; not enabled)"

# INI: [RS274NGC] SUBROUTINE_PATH and [HALUI] MDI_COMMAND.
# QtPlasmaC keeps [RS274NGC] in an #INCLUDE file (qtplasmac_metric_ini.inc). LinuxCNC expands
# #INCLUDE in place and uses the FIRST matching section/key, so edit the file that holds the
# effective section instead of adding a second copy to the top-level INI.
python3 - "$INI" "$HOME" "$STAMP" <<'PY'
import os, re, shutil, sys
ini, home, stamp = sys.argv[1], sys.argv[2], sys.argv[3]

def expand(path, depth=0):
    """Return [(file, line), ...] in the order LinuxCNC's handle_includes expands them."""
    out = []
    if depth > 4 or not os.path.isfile(path):
        return out
    for raw in open(path, encoding="utf-8", errors="replace").read().splitlines():
        m = re.match(r"\s*#INCLUDE\s+(\S+)", raw, re.I)
        if m:
            inc = os.path.expanduser(os.path.expandvars(m.group(1)))
            if not os.path.isabs(inc):
                inc = os.path.join(os.path.dirname(path), inc)
            out.extend(expand(inc, depth + 1))
        else:
            out.append((path, raw))
    return out

expanded = expand(ini)

def effective_section_file(name):
    """File holding the first [name] section in expansion order, or None."""
    for f, raw in expanded:
        s = raw.strip()
        if s.startswith("[") and s.endswith("]") and s[1:-1].strip().upper() == name.upper():
            return f
    return None

files = {}
backed_up = set()
def load(path):
    if path not in files:
        files[path] = open(path, encoding="utf-8", errors="replace").read().splitlines()
    return files[path]

def find_section(lines, name):
    start = None
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith("[") and s.endswith("]"):
            if start is not None:
                return start, i
            if s[1:-1].strip().upper() == name.upper():
                start = i
    if start is not None:
        return start, len(lines)
    return None

def section_end_for_insert(lines, a, b):
    # Insert before any #INCLUDE inside the section and before trailing blank lines.
    j = b
    for i in range(a + 1, b):
        if re.match(r"\s*#\s*INCLUDE", lines[i], re.I):
            j = i
            break
    while j - 1 > a and not lines[j - 1].strip():
        j -= 1
    return j

def key_of(line):
    s = line.strip()
    if s.startswith(("#", ";")) or "=" not in s:
        return None
    return s.split("=", 1)[0].strip().upper()

def value_of(line):
    return line.strip().split("=", 1)[1].strip()


# ---- [FILTER] .gc support for LightBurn exports ----
flt_file = effective_section_file("FILTER")
if flt_file is None:
    flt_file = ini
    lines = load(flt_file)
    idx = next((i for i, l in enumerate(lines) if re.match(r"\s*#\s*INCLUDE", l, re.I)), len(lines))
    lines[idx:idx] = [
        "[FILTER]",
        "PROGRAM_EXTENSION = .ngc,.nc,.tap,.gc GCode File (*.ngc, *.nc, *.tap, *.gc)",
        "ngc = qtplasmac_gcode",
        "nc = qtplasmac_gcode",
        "tap = qtplasmac_gcode",
        "gc = qtplasmac_gcode",
        "",
    ]
    print(f"INI [FILTER] section created in {flt_file} with .gc support")
else:
    lines = load(flt_file)
    a, b = find_section(lines, "FILTER")
    pe_hit = next((i for i in range(a + 1, b) if key_of(lines[i]) == "PROGRAM_EXTENSION"), None)
    if pe_hit is None:
        j = section_end_for_insert(lines, a, b)
        lines.insert(j, "PROGRAM_EXTENSION = .ngc,.nc,.tap,.gc GCode File (*.ngc, *.nc, *.tap, *.gc)")
        b += 1
        print(f"INI [FILTER] PROGRAM_EXTENSION added with .gc in {flt_file}")
    else:
        cur_pe = value_of(lines[pe_hit])
        if ".gc" not in cur_pe.lower().split()[0].split(","):
            parts = cur_pe.split(None, 1)
            exts = parts[0] + ",.gc"
            desc = parts[1] if len(parts) > 1 else "GCode File"
            if "*.gc" not in desc.lower() and ")" in desc:
                desc = desc.replace(")", ", *.gc)", 1)
            lines[pe_hit] = f"PROGRAM_EXTENSION = {exts} {desc}"
            print(f"INI [FILTER] PROGRAM_EXTENSION updated with .gc in {flt_file}")
        else:
            print(f"INI [FILTER] PROGRAM_EXTENSION already includes .gc in {flt_file}")
    gc_hit = next((i for i in range(a + 1, b) if key_of(lines[i]) == "GC"), None)
    if gc_hit is None:
        j = section_end_for_insert(lines, a, b)
        lines.insert(j, "gc = qtplasmac_gcode")
        print(f"INI [FILTER] gc = qtplasmac_gcode (added in {flt_file})")
    else:
        print(f"INI [FILTER] gc = {value_of(lines[gc_hit])} (already set in {flt_file})")

# ---- [RS274NGC] SUBROUTINE_PATH ----
sub_dir = "~/linuxcnc/nc_files/subroutines"   # LinuxCNC expands ~/ to $HOME
def norm(p):
    p = p.strip()
    if p.startswith("$HOME/"):
        p = home + p[5:]
    p = os.path.expanduser(p)
    if not os.path.isabs(p):
        return p.rstrip("/")
    return os.path.normpath(p)
want = {norm(sub_dir), os.path.normpath(os.path.join(home, "linuxcnc/nc_files/subroutines"))}

rs_file = effective_section_file("RS274NGC")
if rs_file is None:
    rs_file = ini
    lines = load(rs_file)
    # Put a new section before the first #INCLUDE so it is read first.
    idx = next((i for i, l in enumerate(lines) if re.match(r"\s*#\s*INCLUDE", l, re.I)), len(lines))
    lines[idx:idx] = ["[RS274NGC]", f"SUBROUTINE_PATH = {sub_dir}", ""]
    print(f"INI [RS274NGC] section created in {rs_file}; SUBROUTINE_PATH = {sub_dir} (added)")
else:
    lines = load(rs_file)
    a, b = find_section(lines, "RS274NGC")
    hit = next((i for i in range(a + 1, b) if key_of(lines[i]) == "SUBROUTINE_PATH"), None)
    if hit is None:
        j = section_end_for_insert(lines, a, b)
        lines.insert(j, f"SUBROUTINE_PATH = {sub_dir}")
        print(f"INI [RS274NGC] SUBROUTINE_PATH = {sub_dir} (added in {rs_file})")
    else:
        cur = value_of(lines[hit])
        parts = [p for p in cur.split(":") if p.strip()]
        if any(norm(p) in want for p in parts):
            print(f"INI [RS274NGC] SUBROUTINE_PATH = {cur} (already includes subroutines, in {rs_file})")
        else:
            new = (cur.rstrip(":") + ":" if cur else "") + sub_dir
            lines[hit] = f"SUBROUTINE_PATH = {new}"
            print(f"INI [RS274NGC] SUBROUTINE_PATH = {new} (appended in {rs_file})")

# ---- [HALUI] MDI_COMMAND ----
cmds = ["o<zero_x> call", "o<zero_y> call", "o<zero_xy> call", "o<goto_torch> call", "o<goto_laser> call"]
def cnorm(c):
    return re.sub(r"\s+", "", c).lower()
wanted = [cnorm(c) for c in cmds]

hal_file = effective_section_file("HALUI")
if hal_file is None:
    hal_file = ini
    lines = load(hal_file)
    if lines and lines[-1].strip():
        lines.append("")
    lines.append("[HALUI]")
    lines.extend(f"MDI_COMMAND = {c}" for c in cmds)
    print(f"INI [HALUI] section created in {hal_file} with MDI_COMMAND 00-04")
else:
    lines = load(hal_file)
    a, b = find_section(lines, "HALUI")
    idx = [i for i in range(a + 1, b) if key_of(lines[i]) == "MDI_COMMAND"]
    existing = [cnorm(value_of(lines[i])) for i in idx]
    if existing[:5] == wanted:
        print(f"INI [HALUI] MDI_COMMAND 00-04 already set for the gamepad subroutines (in {hal_file})")
    elif any(w in existing for w in wanted):
        pos = {c: existing.index(cnorm(c)) for c in cmds if cnorm(c) in existing}
        print(f"WARNING: [HALUI] in {hal_file} already has some gamepad MDI_COMMAND lines but not as 00-04: "
              + ", ".join(f"{c} is command {n:02d}" for c, n in pos.items())
              + ". Left unchanged; fix the order by hand or update the mdi-command numbers in gamepad_postgui.hal.")
    elif not existing:
        j = section_end_for_insert(lines, a, b)
        lines[j:j] = [f"MDI_COMMAND = {c}" for c in cmds]
        print(f"INI [HALUI] MDI_COMMAND 00-04 added in {hal_file}")
    else:
        # Other MDI commands exist: put ours first so they stay halui.mdi-command-00..04.
        lines[idx[0]:idx[0]] = [f"MDI_COMMAND = {c}" for c in cmds]
        print(f"INI [HALUI] MDI_COMMAND 00-04 inserted before {len(existing)} existing MDI_COMMAND line(s) in {hal_file}; "
              f"those existing commands are now numbered from {5:02d}.")

# ---- [HAL] POSTGUI_HALFILE = arcrunner_postgui.hal ----
# All POSTGUI_HALFILE lines are loaded, in order, so add ours without touching the others.
# It goes before gamepad_postgui.hal if that is ever enabled, because the gamepad file
# uses the mode latch created by arcrunner_postgui.hal.
def base(v):
    return os.path.basename(v.split("#")[0].strip())
post_lines = []   # (file, value) of every POSTGUI_HALFILE line in expansion order
cur_sec = None
for f, raw in expanded:
    st = raw.strip()
    if st.startswith("[") and st.endswith("]"):
        cur_sec = st[1:-1].strip().upper()
        continue
    if cur_sec == "HAL" and "=" in st and not st.startswith(("#", ";")):
        if st.split("=", 1)[0].strip().upper() == "POSTGUI_HALFILE":
            post_lines.append((f, st.split("=", 1)[1]))
def postgui_indexes(lines):
    out, in_hal = [], False
    for i, l in enumerate(lines):
        st = l.strip()
        if st.startswith("[") and st.endswith("]"):
            in_hal = st[1:-1].strip().upper() == "HAL"
            continue
        if in_hal and key_of(l) == "POSTGUI_HALFILE":
            out.append(i)
    return out
all_post = [(f, base(v)) for f, v in post_lines]
if any(n == "arcrunner_postgui.hal" for _, n in all_post):
    print("INI [HAL] POSTGUI_HALFILE = arcrunner_postgui.hal (already present)")
else:
    gp = next((f for f, n in all_post if n == "gamepad_postgui.hal"), None)
    if gp is not None:
        lines = load(gp)
        idx = next(i for i in postgui_indexes(lines) if base(value_of(lines[i])) == "gamepad_postgui.hal")
        lines.insert(idx, "POSTGUI_HALFILE = arcrunner_postgui.hal")
        print(f"INI [HAL] POSTGUI_HALFILE = arcrunner_postgui.hal (inserted before gamepad_postgui.hal in {gp})")
    elif all_post:
        f = all_post[-1][0]
        lines = load(f)
        idx = postgui_indexes(lines)[-1]
        lines.insert(idx + 1, "POSTGUI_HALFILE = arcrunner_postgui.hal")
        print(f"INI [HAL] POSTGUI_HALFILE = arcrunner_postgui.hal (added after existing POSTGUI_HALFILE lines in {f})")
    else:
        f = effective_section_file("HAL") or ini
        lines = load(f)
        loc = find_section(lines, "HAL")
        if loc is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(["[HAL]", "POSTGUI_HALFILE = arcrunner_postgui.hal"])
        else:
            a, b = loc
            lines.insert(section_end_for_insert(lines, a, b), "POSTGUI_HALFILE = arcrunner_postgui.hal")
        print(f"INI [HAL] POSTGUI_HALFILE = arcrunner_postgui.hal (added in {f})")

for path, lines in files.items():
    old = open(path, encoding="utf-8", errors="replace").read().splitlines()
    if old == lines:
        continue
    bak = f"{path}.bak-{stamp}"
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
        print(f"Backup:   {bak}")
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY

echo
echo "Done. Installed:"
echo "  - fonts: IBM Plex Sans, IBM Plex Mono, Oxanium -> $FONT_DST"
echo "  - material table -> $MATERIAL"
echo "  - torban.ca colors, laser offset 0.0 / -50.0, user buttons -> $PREFS"
echo "  - fonts stylesheet -> $CFG/qtplasmac_custom.qss"
echo "  - MM / INCH helper -> $CFG/dro_units.py"
echo "  - FULL SCREEN / EXIT helper -> $CFG/window_ctl.py"
echo "  - ArcRunner manual button -> $CFG/open_manual.py ($CFG/ArcRunner_Manual.pdf)"
echo "  - G-code cheat sheet button (slot 19) -> $CFG/gcode_reference.py"
echo "  - ArcRunner splash -> $CFG/arcrunner-splash.png (INTRO_GRAPHIC, 4 s)"
echo "  - ArcRunner fullscreen, title & icon -> [DISPLAY] qtvcp -f, TITLE=ArcRunner, ICON=arcrunner-icon.png"
echo "  - ArcRunner desktop icon -> $HOME/.local/share/icons/arcrunner-icon.png"
echo "  - gamepad subroutines (goto_torch, goto_laser, zero_x, zero_y, zero_xy) -> $SUB_DST"
echo "  - [RS274NGC] SUBROUTINE_PATH includes ~/linuxcnc/nc_files/subroutines"
echo "  - [HALUI] MDI_COMMAND 00-04 call the five gamepad subroutines"
echo "  - gamepad HAL template -> $CFG/gamepad_postgui.hal"
echo "  - ClearPath-SD rehoming files -> $CFG/clearpath_rehome.{comp,hal}, arcrunner_homing.ini, clearpath_msp_settings.md (real machine only; not enabled)"
echo "  - user buttons 1-16 (8 rows of 2) incl. TORCH MODE / LASER MODE (slot 14)"
echo "  - bottom row: slot 19 G-CODE REF (cheat sheet), slot 20 CALC (shop calculator)"
echo "  - UNITS MM / UNITS INCH button in the DRO top bar (between WCS and CAMERA)"
echo "  - dynamic button labels -> $CFG/qtplasmac_custom.py, $CFG/user_periodic.py"
echo "  - plasma duty-cycle limiter -> $CFG/duty_cycle.py (status bar readout + rolling 10-min history)"
echo "  - job time estimate -> $CFG/job_estimate.py (status bar JOB elapsed/total + progress bar)"
echo "  - axis GO buttons -> $CFG/axis_goto.py (GO beside each DRO 0 button, touch number pad)"
echo "  - preview tap-to-go -> $CFG/preview_goto.py (target button under Z in preview strip, amber MOVE panel)"
echo "  - tip-change reset prompts -> $CFG/tip_change.py (after CHANGE TIP, and at CYCLE START)"
echo "  - mode latch + units watcher + duty-cycle HAL gate -> $CFG/arcrunner_postgui.hal (loaded by POSTGUI_HALFILE)"
echo
echo "Launch QtPlasmaC with:"
echo "  linuxcnc \"$INI\""
echo "or from the desktop shortcut / CNC menu entry for this config."

echo
echo "Gamepad (not enabled yet): $CFG/gamepad_postgui.hal was copied but is NOT loaded."
echo "  loadusr -W hal_input stops LinuxCNC from starting if the controller dongle is not plugged in,"
echo "  so it is left out of POSTGUI_HALFILE on purpose."
echo "  To enable it later, plug in the dongle, check the controller name in the file, then add this line"
echo "  under [HAL] in $INI (after the existing POSTGUI_HALFILE lines, including arcrunner_postgui.hal):"
echo "    POSTGUI_HALFILE = gamepad_postgui.hal"

echo
echo "ClearPath-SD on-demand rehoming (real M720q / Mesa 7I76E machine only; NOT enabled):"
echo "  clearpath_rehome.comp, clearpath_rehome.hal, arcrunner_homing.ini and"
echo "  clearpath_msp_settings.md were copied to $CFG/ but left out of [HAL] HALFILE"
echo "  so the simulator config (which has no hm2_7i76e pins) continues to run."
echo "  To activate on the real table:"
echo "    1. Compile and install the realtime HAL component once:"
echo "         sudo halcompile --install "$CFG/clearpath_rehome.comp""
echo "    2. Configure all 4 ClearPath-SD motors in MSP per $CFG/clearpath_msp_settings.md"
echo "       (Manual Hardstop Homing 'User Seeks Home', Upon Every Enable; HLFB = ASG-MT 45 Hz)."
echo "    3. Apply the homing parameters from $CFG/arcrunner_homing.ini to your real machine .ini."
echo "    4. Add this line under [HAL] in your real machine .ini AFTER your pncconf HAL file,"
echo "       qtplasmac_comp.hal, and custom.hal (do NOT enable on sim.qtplasmac):"
echo "         HALFILE = clearpath_rehome.hal"
