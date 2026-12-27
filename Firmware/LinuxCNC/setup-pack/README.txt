QtPlasmaC 2.9.10 setup pack - torban.ca theme, fonts, Powermax 45XP materials, user buttons
1. Copy this setup-pack folder into the LightBurn share so it lands in ~/linuxcnc/nc_files/LightBurn/setup-pack/ in the VM.
2. Close QtPlasmaC first (it rewrites its .prefs file when it exits).
3. Inside the VM, run:  bash ~/linuxcnc/nc_files/LightBurn/setup-pack/install-pack.sh
4. The installer finds ~/linuxcnc/configs/sim.qtplasmac/ (or any qtplasmac* config folder), reads MACHINE from the INI/#INCLUDE, and uses <machine>.prefs and <machine>_material.cfg (qtplasmac-metric.* for the sim).
5. It backs up the existing material file, prefs, INI files, qtplasmac_custom.qss and dro_units.py with a .bak-<timestamp> suffix before changing anything.
6. Installs: IBM Plex Sans / IBM Plex Mono / Oxanium fonts, the 49-entry Powermax 45XP metric material table, torban.ca colors, laser offset X 25.0 / Y -25.0 (sample, so the LASER button shows; replace with your calibrated offset).
7. User buttons go in the first free [BUTTONS] slots of the prefs file (10-14 on the stock sim): LASER HEIGHT, MM / INCH, WATER UP, WATER DOWN, AUTO DRAIN.
8. LASER HEIGHT moves Z to machine coordinate Z75 (G53 G0 Z75). The manual's probe-then-lift-75 sequence cannot be one button: probe-test must be a button's only command and the sim already uses it on PROBE TEST.
9. MM / INCH toggles G21/G20, which flips the DRO units too. WATER UP/DOWN and AUTO DRAIN toggle the GUI pins qtplasmac.ext_out_0/1/2, which is harmless in the sim and can be wired in custom_postgui.hal on the M720q. No M64 is used (motion digital outs 1-3 belong to QtPlasmaC).
10. Start it again with:  linuxcnc ~/linuxcnc/configs/sim.qtplasmac/qtplasmac_l_metric.ini   (buttons 10-14 show when the window is tall enough; all buttons are listed under SETTINGS).
