ArcRunner QtPlasmaC 2.9.10 Setup Pack (v2.4)
torban.ca theme, fonts, plasma machine profiles, LightBurn kerf/marking filter, and operator helpers

1. Copy this setup-pack folder into the G-Code share so it lands in ~/linuxcnc/nc_files/G-Code/setup-pack/.
2. Close ArcRunner / QtPlasmaC first (it rewrites its .prefs file when it exits).
3. Run:  bash ~/linuxcnc/nc_files/G-Code/setup-pack/install-pack.sh
4. The installer finds ~/linuxcnc/configs/sim.qtplasmac/ (or any qtplasmac* config folder), reads MACHINE from the INI/#INCLUDE, and updates <machine>.prefs and <machine>_material.cfg.
5. Existing material files, .prefs, INI files, qtplasmac_custom.qss, and dro_units.py are backed up with a .bak-<timestamp> suffix before anything is changed. Existing profiles in plasma_machines/ are never overwritten.
6. Installs: IBM Plex Sans / IBM Plex Mono / Oxanium fonts, torban.ca colors, 4-second ArcRunner boot splash, ArcRunner icon & window title, full-screen startup, sample laser offset X 0.0 / Y -50.0 mm (replace with your calibrated offset), and 64x64 px touch jog buttons.
7. User buttons fill all 20 [BUTTONS] slots:
   - BUTTONS panel (rows 1-8, slots 1-16): FULL SCREEN / EXIT, PROBE TEST / TORCH PULSE, SINGLE CUT / NORMAL CUT, BOX FRAME / BAND FRAME, CHANGE TIP / SAFE PARK, WATER UP / WATER DOWN, AUTO DRAIN / TORCH MODE (LASER MODE), ARC MANUAL / QT MANUAL.
   - BUTTONS panel (row 9, slots 19-20): G-CODE REF (gcode_reference.py cheat sheet, usable while running) / CALC (shop_calc.py, opens the built-in calculator; usable while running).
   - DRO top bar (slots 17-18): GOTO HOME / CUT SETUP (kerf_review.py).
8. Plasma machine profiles (plasma_machine.py, machine_selector.py, plasma_machines/):
   - Open SETTINGS -> UTILITIES -> PLASMA MACHINE while idle to switch between Hypertherm Powermax 45XP and PrimeWeld CUT60 (or any custom *.json + *_material.cfg added to plasma_machines/; see plasma_machines/README.md).
   - Switching saves live material edits and wear totals to the outgoing machine, loads the incoming machine's material table live, and reloads duty_cycle, tip_change, and kerf_review.
9. LightBurn kerf/speed/marking filter & CUT SETUP (custom_filter.py, kerf_core.py, kerf_review.py, cut_setup.py):
   - Export plain geometry from LightBurn (no kerf, no lead-in/out; LightBurn speed/power ignored). Detected automatically from the LightBurn header comment.
   - Applies kerf offset, CW outside / CCW inside direction, inside-first ordering, lead-in (default max(5 mm, thickness)), lead-out (default 0 mm), and DIMPLE -> MARKAIR -> MARKARGON -> CUT phases (Light/Heavy style).
   - CUT SETUP opens automatically on load and can be reopened while idle with FLIP SHAPE and PLACE LEAD.
10. Status bar readouts:
   - JOB <elapsed>/<est> (job_estimate.py): always-visible live job time estimate and progress bar.
   - DUTY <amps> <pct>% <used>/<allow> (duty_cycle.py): rolling 10-minute duty-cycle limiter driven by the active machine profile; pauses between cuts via qtplasmac.duty_hold (never mid-cut) and auto-resumes unless manually paused.
   - TIP <used>/<limit> (tip_change.py): per-set wear indicator for the installed consumable set (turns amber over limit).
11. Per-set tip tracking & prompts (tip_change.py):
   - Tracks torch-on time, pierces, cut time, and cut length per consumable set per machine.
   - CYCLE START shows recommended tip/part numbers, mode, amps, gas, and air pressure (for manual-regulator cutters like CUT60) with NEW TIP / SWAPPED TIP / SAME TIP / CANCEL and wrong-tip warning.
   - Phase-transition M0 pauses open a modal prompt with zero automatic motion (amber buttons are the ones that move the machine).
12. Per-axis DRO GO buttons (axis_goto.py): GO button beside each axis readout opens a touch number pad (mm or inch) and rapids only that axis (G90 G0) after checking soft limits.
13. Real-machine ClearPath-SD on-demand rehoming files (clearpath_rehome.comp, clearpath_rehome.hal, arcrunner_homing.ini, clearpath_msp_settings.md) and gamepad_postgui.hal are copied into the config folder without enabling them so simulator configs keep working.
