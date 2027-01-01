# Plasma Machine Profiles

This folder holds one JSON config file and one QtPlasmaC material file for each
plasma cutter that ArcRunner knows about.

QtPlasmaC automatically discovers every valid `.json` file in this folder and
lists it in the **PLASMA MACHINE** selector on the **SETTINGS** tab (in the
**UTILITIES** column, above **SET OFFSETS**).

Reinstalling the setup pack will never overwrite a machine config or material
file that already exists here, so your edits and custom machines stay safe.

---

## How to add a new plasma machine

1. **Copy an existing config** in this folder, for example:
   - Copy `powermax45xp.json` if your cutter supports marking/dimpling, or
   - Copy `primeweld_cut60.json` if your cutter is cutting-only with a manual
     air regulator.
2. **Rename the copy** using lowercase letters, numbers, and underscores
   (for example `my_cutter_65.json`).
3. **Copy a material file** (such as `primeweld_cut60_material.cfg`) to match
   (for example `my_cutter_65_material.cfg`) and fill in your cutter's
   thicknesses, kerf, pierce height/delay, cut height, speed, amps, and volts.
4. **Edit the new `.json` file** so `id` matches the filename (without
   `.json`) and `material_file` matches your new `.cfg` filename, then
   update the settings below.
5. **Select it in QtPlasmaC**: open the **SETTINGS** tab, tap **PLASMA MACHINE**,
   and pick your new cutter while the machine is idle. (If you added the file
   while QtPlasmaC was already open, just tap **PLASMA MACHINE** — it scans the
   folder each time you open the dialog.)

If a `.json` file has a syntax error or is missing required fields, QtPlasmaC
logs a warning and skips that file instead of crashing.

---

## What each setting means

### Identity & material table

- `schema_version` — Always `1`.
- `id` — Short unique ID matching the filename without `.json` (e.g. `"primeweld_cut60"`). Used to save per-machine consumable wear and installed tip state.
- `name` — Full display name shown in the machine selector and duty-cycle readout (e.g. `"PrimeWeld CUT60"`).
- `short_name` — Short label shown in setup prompts (e.g. `"CUT60"` -> `CUT60 Mode:`, `CUT60 Amps:`).
- `manufacturer` — Cutter brand (informational).
- `manual` — Reference manual name or number (informational).
- `material_file` — Filename of this machine's QtPlasmaC material table inside `plasma_machines/` (e.g. `"primeweld_cut60_material.cfg"`). When you switch machines, ArcRunner saves any edits you made in QtPlasmaC back to the outgoing machine's file before loading the incoming machine's file.
- `default_material` — Optional. Material number selected whenever QtPlasmaC would normally fall back to its default material: at LinuxCNC startup, after `CLEAR`, and for `M190 P-1`. The Powermax 45XP profile sets `8` (`45A-STD | 6.4mm (1/4") Mild Steel`); the PrimeWeld CUT60 profile sets `0`, the stock default. If the field is missing, or the number is not in that machine's material table, QtPlasmaC's own default is used (the `Default material` setting on the `SETTINGS` tab, saved in the `.prefs` file). ArcRunner changes QtPlasmaC's default in memory only and does not write the `.prefs` file. A material picked by hand in the `MATERIAL` drop-down or in `CUT SETUP` is kept, and the selection is never changed while a job is running.

### Electrical & gas basics

- `amperage` — Cutter output limits:
  - `min` / `max` — Minimum and maximum cutting amps.
  - `default_cut` — Fallback amperage if a material row has no `CUT_AMPS`.
  - `marking_max` — Optional cap for marking amperage (omit if the machine has no marking mode).
- `supported_gases` — Dictionary of gases the cutter supports (at minimum `"air"`). Each entry has `id` and display `name`.
- `default_cut_gas` — Gas key used for normal cutting (usually `"air"`).
- `modes` — Text reminders for the cutter's front-panel mode switch:
  - `cut` — Mode shown on cutting setup prompts (e.g. `"Cut"` or `"Expanded Metal (CNC recommended)"`).
  - `marking` — Optional mode shown on marking/dimpling prompts.

### Duty cycle & wear limits

- `duty_cycle` — Used by the rolling-window duty-cycle limiter:
  - `window_sec` — Rolling window length in seconds (`600` = 10 minutes).
  - `default_amps` — Amperage assumed if the current material does not specify `CUT_AMPS`.
  - `ratings` — List of `[amps, duty_fraction]` points sorted from lowest to highest amps (for example `[[46, 1.0], [60, 0.6]]` means 100% duty at 46 A and 60% duty at 60 A). Between points, the limiter conservatively uses the next higher amperage's duty cycle.
- `wear_limits` — Default tip-wear warning thresholds:
  - `torch_hours` — Arc-on hours before the status bar turns amber/red (e.g. `3`).
  - `pierce_count` — Pierce count limit (`0` disables pierce-count warnings).

### Consumable sets & selection rules

- `consumable_set_order` — List of consumable set IDs in the order they should appear on the tip-change picker.
- `default_cutting_set` — Fallback set ID if none of `cutting_set_rules` match.
- `cutting_set_rules` — Rules evaluated in order to pick the required cutting tip set for the selected material. Each rule can use:
  - `match_any`: list of substrings matched against the material name (case-insensitive), e.g. `["FINECUT", "FINE CUT"]`, OR
  - `max_amps` (and optional `min_amps`): matched against the material's `CUT_AMPS` (or amps parsed from its name like `40A`), e.g. `{"max_amps": 40, "set_id": "tip_0_9"}`.
- `consumable_sets` — Dictionary of consumable sets keyed by set ID. Each set has:
  - `id` — Same as its key.
  - `name` — Friendly label shown on buttons and prompts.
  - `nozzle` — Short tip/nozzle identifier shown in mismatch warnings and the status bar.
  - `parts_line1` / `parts_line2` — Two summary lines shown on CYCLE START and tip-change setup prompts.
  - Optional individual part fields (`shield`, `cap`, `cap_ohmic`, `electrode`, `swirl`).

### Optional features

- `air_pressure` — Set to `null` if the cutter regulates air pressure automatically (like the Powermax 45XP). For manual-regulator cutters, provide an object with `unit` (e.g. `"psi"`), `note`, and `by_amps` (list of `[amps, pressure]` pairs) so setup prompts remind the operator what pressure to dial in.
- `dimple` — Set to `null` if the cutter has no dimpling/spotting process. LightBurn `DIMPLE` layers will be skipped cleanly with a warning. Otherwise provide `consumable_set`, `mode`, `gas`, and `charts` by gas and metal (`mild_steel`, `stainless`, `aluminum`).
- `marking` — Set to `null` if the cutter has no plasma marking process. LightBurn `MARKAIR` / `MARKARGON` layers will be skipped cleanly with a warning. Otherwise provide `consumable_set`, `mode`, `max_amps`, `thc`, `default_style`, and `charts` by gas, metal, and style (`light` / `heavy` or `default`).
