# ArcRunner — CNC Plasma Table Manual
**Version 2.5 (2026-12-29) — ArcRunner 4'×4' CNC Plasma Table — Torban Peterson**
*Controller: Lenovo ThinkCentre M720q • Motion: Mesa 7I76E Rev B + THCAD-10 • Drives: 4× Teknic ClearPath-SD • Plasma: Selectable Profiles (Hypertherm Powermax 45XP primary; PrimeWeld CUT60 included)*

---

## Quick Machine Identity Card

| Parameter | Specification (Metric / Imperial) |
|---|---|
| **Controller PC** | Lenovo ThinkCentre M720q Tiny (`i5-8500T`, 16 GB DDR4, 256 GB NVMe, Intel GbE + Wi-Fi) |
| **Operator Display** | ASUS VT229H 21.5" 1080p IPS Capacitive Touchscreen (`hid-multitouch`) |
| **Operating System** | Official Debian 13 (Trixie) LinuxCNC 2.9.10 ISO (`PREEMPT-RT` kernel) |
| **Motion & THC Boards** | Mesa 7I76E Rev B (`10.10.10.10`) + Mesa THCAD-10 (`0–10 V` unipolar, `F/32`) |
| **Plasma Power Source** | Selectable in `SETTINGS → UTILITIES → PLASMA MACHINE` — **Hypertherm Powermax 45XP** primary (14-pin **CPC**, internal `50:1` divider); **PrimeWeld CUT60** profile included (Section 5.7) |
| **Servo Drives** | 4× Teknic ClearPath-SD (`X`, `Y1` Master, `Y2` Slave, `Z`) — Step/Dir + Hardstop Homing |
| **X / Y Drivetrain** | `ATP16XL050` (16T) → `ATP50XL050` (50T) XL belt (`3.125:1`) → `PSC1024` M1.0 24T pinion (`24.1274 mm/rev` / `0.9499 in/rev`) |
| **Z Drivetrain** | Direct-drive leadscrew/ballscrew (placeholder `5.0 mm` / `0.1969 in` pitch — calibrate in Section 9) |
| **Machine Scope / Cut Area** | **4'×4' Table (`1220 × 1220 mm` / `48.0 × 48.0 in`)** with Hypertherm Powermax 45XP |
| **Default Units** | Metric (`LINEAR_UNITS = mm`), full dual-unit workflow (`G21` mm / `G20` in) |
| **CAM & File Transfer** | LightBurn (Custom GCode, plain geometry + nesting; ArcRunner kerf/speed filter & `CUT SETUP`) + QtPlasmaC Conversational • Tailscale + Samba drop folder |
| **Alignment Assist** | Always-on 5 V crosshair laser (5 V Logic PSU + `0.5–1 A` inline fuse) + QtPlasmaC 2-Point Plate Alignment |

---

## Table of Contents

:::columns

**Part I — Daily Operator's Guide**

1. [Safety, Shop Environment & Water Table Rules](#1-safety-shop-environment--water-table-rules)
2. [Daily Operation — Conversational Shapes, Laser Alignment & Plate Squaring](#2-daily-operation--conversational-shapes-laser-alignment--plate-squaring)
3. [LightBurn → QtPlasmaC Workflow & Tailscale File Sharing](#3-lightburn--qtplasmac-workflow--tailscale-file-sharing)
4. [QtPlasmaC Touchscreen Interface & Operator Walkthrough](#4-qtplasmac-touchscreen-interface--operator-walkthrough)
5. [Plasma Cut Charts, Marking Settings & Machine Profiles (Metric + Imperial)](#5-plasma-cut-charts-marking-settings--machine-profiles-metric--imperial)
6. [Consumable Wear Inspection, QtPlasmaC Statistics & Cut Quality Troubleshooting](#6-consumable-wear-inspection-qtplasmac-statistics--cut-quality-troubleshooting)

**Part II — Build, Wiring & Installation**

7. [Hardware Architecture, Jumper Audit & I/O Pin Map](#7-hardware-architecture-jumper-audit--io-pin-map)
8. [Teknic ClearPath-SD Firmware, Configuration & Auto-Tune](#8-teknic-clearpath-sd-firmware-configuration--auto-tune)
9. [Drivetrain Math, `STEP_SCALE` & Z-Axis Calibration (Metric + Imperial)](#9-drivetrain-math-step_scale--z-axis-calibration-metric--imperial)
10. [Debian 13 + LinuxCNC 2.9.10 Installation & M720q Setup](#10-debian-13--linuxcnc-2910-installation--m720q-setup)
11. [LinuxCNC 2.9 (`pncconf`) & QtPlasmaC Configuration](#11-linuxcnc-29-pncconf--qtplasmac-configuration)

**Part III — Appendices**

- [Appendix A: Wireless Gamepad / Xbox-Style Controller Jogging](#appendix-a-wireless-gamepad--xbox-style-controller-jogging)
- [Appendix B: Future Rotary Pipe Cutter (A-Axis)](#appendix-b-future-rotary-pipe-cutter-a-axis)
- [Appendix C: Optional Upgrade — ClearPath HLFB Measured Torque (PWM) in LinuxCNC](#appendix-c-optional-upgrade--clearpath-hlfb-measured-torque-pwm-in-linuxcnc)
- [Appendix D: Optional Pressurized Sub-Tank Water-Table Level Control](#appendix-d-optional-pressurized-sub-tank-water-table-level-control)
- [Appendix E: Commissioning & First-Cut Sign-Off Checklist](#appendix-e-commissioning--first-cut-sign-off-checklist)
- [Appendix F: Full-Page Physical Wiring Diagrams (Sheets 1–3)](#appendix-f-full-page-physical-wiring-diagrams-sheets-13)
- [Revision History](#revision-history)

:::

---

## Part I — Daily Operator's Guide


## 1. Safety, Shop Environment & Water Table Rules

> **WARNING — EXPLOSION HAZARD: CUTTING ALUMINUM ON A WATER TABLE**
> Per Hypertherm Powermax 45XP Operator Manual (809240): **Do not cut aluminum alloys underwater or on a water table unless you can prevent the accumulation of hydrogen gas.** Molten aluminum dross reacts with water to liberate hydrogen gas, which can become trapped beneath a plate and detonate during plasma cutting. **Never cut aluminum-lithium alloys in the presence of water.** Before cutting aluminum, drain the water level below the slats (or use a dry tray) and ensure active shop ventilation.

> **WARNING — HIGH VOLTAGE & GALVANIC ISOLATION**
> The Powermax 45XP internal voltage divider PCB is a **non-isolated resistive divider** of raw plasma arc voltage (up to 16 V divided, up to 300+ V raw open-circuit). The Mesa THCAD-10 provides **2500 V RMS galvanic isolation** between its analog input (`P2`) and logic output (`P1`).
> - **Never** touch the THCAD-10 while system power is applied.
> - **Never** connect CPC Pin 13 (Chassis GND) to the THCAD `P2` shield or logic ground—doing so creates a ground loop and defeats isolation.
> - Keep **5 V Logic GND** (`P3`), **24 V Field 0 V** (`TB1`), and **75 V ClearPath Motor 0 V** strictly separate.

### Shop Enclosure & Safety Interlocks
- **Toxic Fumes:** Cutting stainless steel releases hexavalent chromium and other toxic fumes. Keep the water level raised to the bottom of the slats for mild and stainless steel, and maintain adequate shop ventilation.
- **M720q Enclosure Cooling:** Mount the ThinkCentre M720q inside a sealed or positive-pressure filtered electronics cabinet away from direct water-table splash, metal dust, and plasma slag. If vented, use a washable fine-mesh intake filter fan.
- **Hardwired E-Stop (`K_ESTOP` — 24 V DC 3PDT master hardware E-stop relay):** The NC mushroom E-Stop breaks the coil of `K_ESTOP`. In hardware—independent of LinuxCNC—tripping E-Stop simultaneously breaks the **shared ClearPath `Enable−` (0 V) return for all 4 motors** (`Contact 1: 11→14`), cuts **Torch Start Relay `K1`** (`Contact 2: 21→24`), and drops `TB6-5` (`IN4`) to `0 V` (`Contact 3: 31→34`) so LinuxCNC immediately enters E-Stop state.
- **Flyback Diodes:** Install a `1N4004` diode across **both** `K_ESTOP` and `K1` 24 V relay coils (cathode stripe toward `+24 V / A1`) to prevent inductive kickback from damaging Mesa 7I76E field outputs.

### Water Table Dimensions, Displacement & Fill Volume

These figures tell you how much water the table actually holds, how much that water weighs, and how big the pressurized sub-tank (Appendix D) should be. The **4'×4' ArcRunner table** figures come from measurements of the pan, slats and slat-holder rails. The **5'×10' table** has not been measured yet, so its figures are an **area-scaled estimate** at the same pan depth.

#### 4'×4' ArcRunner Table (Measured)

| Item | Specification (Metric / Imperial) |
|---|---|
| **Pan footprint** | `1359 × 1359 mm` (`53.5" × 53.5"`), `1.847 m²` (`19.9 sq ft`) |
| **Pan sidewall depth** | `78 mm` (`3.07"`) |
| **Center drain** | Sheet-metal base with a slight fold, modeled as a 4-sided inverted pyramid dropping `25.4 mm` (`1"`) to the center: adds `15.6 L` (`4.1 US gal` / `3.4 Imp gal`) |
| **Slats** | `17×` 3/16" (`4.73 mm` measured; nominal `4.76 mm`) flat-bar slats. Their tops sit `88.9 mm` (`3.5"`) above the pan floor, `10.9 mm` (`0.43"`) proud of the `78 mm` pan rim, so the sheet cannot be fully submerged. |
| **Slat holders** | `3×` slotted `3" × 3" × 7 mm` (`76.2 × 76.2 × 7 mm`) angle-iron rails, curved so the slats sit in a gentle arc |
| **Displacement** | Slats `~6.9–8.5 L` (`1.8–2.3 US gal`) + 3 slotted angle rails `~3.5–4.1 L` (`~1.0 US gal`) |
| **Connecting hose** | The hose joining the pan to the sub-tank holds only `~1–2 L` (`~0.3–0.5 US gal`) — inconsequential to the total volume |

**Net water in the 4'×4' pan (after slat and rail displacement):**

| Fill Level | Water Depth at Wall | Net Volume (Metric / Imperial) | Water Weight |
|---|---|---|---|
| **Brimful** | `78 mm` (`3.07"`) | **`~147 L`** (`38.8 US gal` / `32.3 Imp gal`) | `~147 kg` (`324 lbs`) |
| **Working fill**, `10 mm` below rim | `68 mm` (`2.68"`) | **`~130 L`** (`34.3 US gal` / `28.5 Imp gal`) | `~130 kg` (`287 lbs`) |
| **Working fill**, `15 mm` below rim | `63 mm` (`2.48"`) | **`~121 L`** (`32.0 US gal` / `26.6 Imp gal`) | `~121 kg` (`267 lbs`) |

- **Water weight:** the working fill of `~121–130 L` weighs **`~121–130 kg` (`267–287 lbs`)**. Brimful, `~147 L` weighs **`~147 kg` (`324 lbs`)**.
- **Wet bed load:** the slats and rails add about `~99 kg` (`~218 lbs`) of steel, so the total wet bed load at working fill is about **`~220–230 kg` (`~485–505 lbs`)**, not counting the sheet being cut.
- **Target air gap (Powermax 45XP):** filling `5–10 mm` below the `78 mm` pan rim puts the water **`16–21 mm` (`5/8"–13/16"`) below the underside of the sheet**. That is the ideal air-plasma window: close enough to trap sparks, dross and smoke, with enough air gap to keep water from splashing back into the shield cap or trapping hydrogen under the plate. Because the slats stand proud of the rim, full sheets also slide on and off without catching the pan lip.
- **Recommended sub-tank:** **45–55 US gal (`~170–210 L`)** gives comfortable air headspace above the water.
- **Evaporation reserve:** keep a modest excess of water in the sub-tank, about **15–25% above the working pan fill** — roughly **`~20–30 L` (`5–8 US gal`)** on the 4'×4'. Normal evaporation is then absorbed without constant top-ups, while the tank still keeps plenty of air headspace and does not carry an oversized water reserve.

#### 5'×10' Table (Area-Scaled Estimate — Until Measured)

The 5'×10' volumes are scaled linearly by pan area from the measured 4'×4' pan, keeping the same `78 mm` depth. The low end keeps the same `139 mm` total pan margin beyond the cutting area (`2.87×` the 4'×4' pan area); the high end uses the nominal cutting-area ratio of 50 vs 16 sq ft (`3.125×`). **Treat these as estimates until the 5'×10' pan is measured.**

| Fill Level | Estimated Volume (Metric / Imperial) | Estimated Water Weight |
|---|---|---|
| **Working fill**, `10–15 mm` below rim | **`~350–405 L`** (`92–107 US gal` / `77–89 Imp gal`) | `~350–405 kg` (`770–893 lbs`) |
| **Brimful** | **`~420–460 L`** (`111–122 US gal` / `92–101 Imp gal`) | `~420–460 kg` (`926–1,014 lbs`) |

- **Recommended sub-tank:** **120–150 US gal (`~450–570 L`)**, as a single tank or linked drums/reservoir, leaving room for the same 15–25% evaporation reserve.

---

## 2. Daily Operation — Conversational Shapes, Laser Alignment & Plate Squaring

### 2.1 Cutting Simple Shapes Without CAD (QtPlasmaC Conversational)
For brackets, baseplates, flanges, gussets, and bolt patterns, you never need to open a computer—use QtPlasmaC's built-in **Conversational** tab right on the 21.5" touchscreen:
1. Tap the **Conversational** tab and pick a shape: **Line, Circle, Rectangle, Polygon, Triangle, Slot, Gusset, Star, Bolt-Hole Circle, or Sector**.
2. Choose **Exterior** (outside cut) or **Interior** (hole cut), enter dimensions (in `mm` or `in` matching your DRO mode), lead-in length (`3–5 mm` / `0.12–0.20 in`), and tap **Preview**.
3. Tap **Add** to combine multiple features (e.g., a rectangle baseplate + 4 corner bolt holes) or use **Array** to nest copies across a sheet.
4. Tap **Send** to load the generated G-code straight into the Main screen and cut.

### 2.2 Vertical 5 V Crosshair Alignment Laser & `[LASER_OFFSET]` (Recommended)
Your always-on 5 V crosshair laser (powered from the 5 V Logic PSU via a `0.5–1 A` inline fuse) is mounted **dead-vertical, parallel to the torch**, beside the torch head and tucked higher up inside a **short protective sleeve/tube**. QtPlasmaC's built-in **`[LASER_OFFSET]`** `X / Y` offset shifts the machine so the torch ends up exactly where the laser crosshair was.

**Why the vertical mount works well with `[LASER_OFFSET]`:**
- **Height-independent accuracy:** A vertical beam lands on the same `X/Y` spot on thin sheet and thick plate alike, so there is **no required calibration height** and no need to move Z to a fixed height before aiming.
- **Less spatter on the lens:** Mounting the laser higher, inside a short sleeve, keeps pierce spatter and smoke away from the lens.

**Example offset:** `X = 0.0 mm`, `Y = -50.0 mm` — the laser sits `50 mm` in `+Y` from the torch, centered on X. QtPlasmaC stores `[LASER_OFFSET]` as the machine move that brings the **laser** over the spot where the **torch** is, so the stored sign is opposite the direction from the torch to the laser. A laser mounted `50 mm` in `+Y` from the torch is therefore stored as `Y = -50.0`. Because the laser sits toward `+Y` from the torch, putting the **laser dot** on a point near the front edge (low `Y`, e.g. `(0, 0)`) requires the torch to move `50 mm` further toward `-Y`, which can be outside the soft limits. That leaves a **`50 mm` margin along the front edge** where the laser dot cannot be placed on the sheet. If you tap **`SHEET ALIGN`** there, LinuxCNC's soft limits catch it cleanly and show a boundary warning **without moving the motors**. In practice, keep the sheet (or the alignment point) at least `50 mm` in from that edge. *(The simulator setup pack ships a sample `X 0.0 / Y -50.0` so the `SHEET ALIGN` button appears; replace it with your calibrated values.)*

**One-Pierce Offset Calibration (`SETTINGS → SET OFFSETS`):**
1. Place flat scrap steel on the slats and jog so the **torch** is over a clear spot.
2. Fire a brief **Torch Pulse** to pierce a tiny dot, then press **`X0Y0`** (work zero = torch center at the dot).
3. Jog X/Y until the **laser crosshair** is centered on the pierced dot.
4. Open **`SETTINGS → SET OFFSETS`** and capture/save the laser offset. QtPlasmaC stores the `X / Y` distance from the torch to the laser in `<machine>.prefs` under `[LASER_OFFSET]`. With the example mounting this reads about `X 0.0`, `Y -50.0` (mm).
5. As soon as non-zero `[LASER_OFFSET]` values are saved, the **`SHEET ALIGN`** button appears in the `DRO` panel on `MAIN`.

**Daily use:** Once the offset is saved, use the laser to line up each sheet with **`SHEET ALIGN`** (Section 2.3). In both `TORCH MODE` and `LASER MODE`, the preview shows a green crosshair where the laser is and a red circle where the torch is (Section 4.1.2).

### 2.3 2-Point Plate Alignment (Auto-Rotate for Crooked Sheets)
Never waste time squaring a heavy `4' × 4'` sheet by hand on the water table. The **`SHEET ALIGN`** button in the `DRO` panel does the alignment. You pick two points on one straight edge of the sheet, in the order that feels natural: the 1st point first, then the 2nd point further along the same edge. The 1st point becomes work `X0 Y0`.

| Button shows | Style | What to do |
|---|---|---|
| **`SHEET ALIGN`** | Normal | No rotation is active. Tap it to start. Nothing moves. |
| **`SET 1ST POINT`** | Green (armed) | Jog the laser crosshair onto a spot on one sheet edge — the front edge or a side edge — and tap. |
| **`SET 2ND POINT`** | Green (armed) | Jog along the **same** edge to a second spot, at least `50 mm` (`2 in`) from the 1st point, and tap. |
| **`RESET ALIGN`** | Green (highlight) | A sheet rotation is active. Tap it to clear the rotation before aligning a new sheet. |

1. Tap **`SHEET ALIGN`**. The button turns green and changes to **`SET 1ST POINT`**. Arming does nothing else, and nothing moves.
2. Jog the **5 V crosshair laser** onto a spot on one straight edge of the sheet, for example near the front-left corner, and tap **`SET 1ST POINT`**. ArcRunner records that spot as the 1st point, and the button changes to **`SET 2ND POINT`**.
3. Jog along the same edge, for example toward the right side (`500–1000 mm` / `20–40 in` away), put the laser crosshair on the same edge, and tap **`SET 2ND POINT`**.
4. ArcRunner measures the angle of the line from the 1st point to the 2nd point and turns the coordinate system by the smallest amount (never more than `45°`) that makes that edge parallel to the X or the Y axis. It sets work `X0 Y0` on the **1st point**. The loaded job rotates on the preview to match the sheet, with its origin on the 1st point. **The machine does not move by itself.** The status line shows, for example, `Sheet aligned: rotation 1.23°, origin at 1st point`, and the button turns amber and reads **`RESET ALIGN`**.

**Either direction, either edge:** You can go left to right or right to left along the front edge, or front to back or back to front along a side edge. The correction is always the small angle that straightens the edge, so the job is never turned around.

**Points too close:** If the two points are less than `50 mm` (`2 in`) apart, ArcRunner shows a message and stays on **`SET 2ND POINT`**. Jog further along the edge and tap again. Points further apart give a more accurate angle.

**Cancel:** While the button shows **`SET 1ST POINT`** or **`SET 2ND POINT`**, hold it down for about a second to cancel. It goes back to **`SHEET ALIGN`**. The tooltip says `Hold to cancel`.

**Out of boundary:** If the laser position is past a soft limit when you set a point (typically because the laser dot is within `50 mm` of the front edge with the offset at `Y = -50`), ArcRunner shows a boundary warning, records nothing and stays on the same step. Nothing moves. Move the point at least `50 mm` in from that edge (or slide the sheet in), and make sure the machine is homed.

**Z height does not matter** for either point, because the laser beam is vertical.

**Clearing an alignment:** While the button is highlighted green and reads **`RESET ALIGN`**, a sheet rotation is active. Tap **`RESET ALIGN`** to set the rotation back to `0`. The `X/Y` origin stays where it is, nothing moves, the preview straightens, and the status line shows `Sheet alignment reset`. The button goes back to **`SHEET ALIGN`**. To align a new sheet, tap **`RESET ALIGN`**, then tap **`SHEET ALIGN`** and set the two points.

**The rotation stays until you reset it.** It is not cleared by `HOME ALL`, by loading another program, or by restarting LinuxCNC, because LinuxCNC saves the work offsets, rotation included, when it exits. After a restart with a saved rotation, the button comes up amber as **`RESET ALIGN`**, so a leftover rotation is easy to see. The button tooltip shows the current angle, for example `Sheet rotation 1.23° is active`.

**Paused cuts:** While a cut is paused, this button keeps its QtPlasmaC job of starting laser cut recovery, as before.

### 2.4 Optional Future Upgrade — High-Mounted Overhead Full-Bed PoE Camera
- **Mounting:** Mount a PoE IP camera **high above the 4'×4' bed**, looking straight down, fitted with a **low-distortion 4–6 mm non-fisheye lens**. Height reduces parallax across the sheet, and keeps the camera clear of sparks, spatter, and steam.
- **LightBurn overlay:** The camera feeds **LightBurn's camera overlay** over the LAN on your workstation, so parts can be placed visually on a photo of the actual sheet.
- **Clear view with `SAFE PARK`:** Before snapping the bed photo, press **`SAFE PARK`** to move the gantry completely out of frame so it does not block the sheet.

---

## 3. LightBurn → QtPlasmaC Workflow & Tailscale File Sharing

> **Plain-Geometry G-Code Export + Automatic ArcRunner Filter:** LightBurn is used for **drawing, nesting, and layer assignment**—export plain geometry with **no kerf offset, no lead-in, and no lead-out**. LightBurn's speed and power settings are ignored. When you open the file in QtPlasmaC, ArcRunner's `custom_filter.py` / `kerf_core.py` filter detects LightBurn exports automatically from the LightBurn header comment (for example `;LightBurn 1.7.08` in the first 20 lines) and applies kerf offset, cut direction, lead-in/lead-out, inside-first ordering, marking/dimpling phases, and QtPlasmaC's active material feed rate.

### 3.1 LightBurn Custom GCode Device Setup
1. In LightBurn, open **Devices → Create Manually → Custom GCode**.
2. **Work Area:** `1220 × 1220 mm` (`48.0 × 48.0 in`), **Origin:** Front-Left.
3. Open **Device Settings → Custom GCode** tab:
   - **Start GCode:**
```gcode
G21 G90 G40 G64 P0.05
```
     *(ArcRunner's filter rebuilds the filtered program from scratch and always outputs `G21` (mm) and `G54`, so any custom `M190` placed in LightBurn's Start GCode is discarded—choose the material in QtPlasmaC or inside the `CUT SETUP` review window instead. You also do not need a manual `M0` reminder: ArcRunner's `CYCLE START` dialog automatically shows the required consumable set, mode, amps, and—for manual-regulator cutters such as the PrimeWeld CUT60—the air pressure reminder before the torch fires.)*
   - **Tool On (Plasma Start):** `M3 $0 S1`
   - **Tool Off (Plasma Stop):** `M5 $0`
   - **End GCode:** `M2`
4. **Cut Settings (Plain Geometry Only):**
   - **Kerf Offset:** Leave at **`0`** in LightBurn. Never enable kerf in LightBurn—ArcRunner's filter offsets every closed contour using the active QtPlasmaC material's `KERF_WIDTH`.
   - **Lead-In / Lead-Out:** Leave **Off** in LightBurn. ArcRunner generates and checks lead-ins and lead-outs automatically in `CUT SETUP`.
   - **Speed & Power:** Ignored by ArcRunner's filter. QtPlasmaC's selected material supplies cut speed (`F#<_hal[plasmac.cut-feed-rate]>`), pierce height/delay, cut height, amps, and volts.
   - **Nesting:** Arrange and nest parts on the sheet in LightBurn before exporting.
   - **Small Holes:** QtPlasmaC's built-in **Hole Sensing** automatically slows to `60%` feed rate and locks THC off on holes smaller than `32 mm` (`1.25 in`)—no special LightBurn rules required.
5. Click **Save GCode** and save as `*.ngc` (or `*.gc`) into the **`G-Code`** folder of the Tailscale/Samba drop folder.

### 3.2 LightBurn Layers: `DIMPLE`, `MARKAIR`, `MARKARGON` & `CUT`
ArcRunner's filter reads LightBurn's `;Layer <NAME>` comments (the editable layer name in LightBurn's `#` column, matched case-insensitively) to run multi-process jobs from one LightBurn file:

| LightBurn Layer Name | Process | What ArcRunner Generates |
|---|---|---|
| **`DIMPLE`** | Center-punch spotting | Spots the bounding-box center of each shape on the layer using QtPlasmaC's spotting block (e.g., drill-center marks). Uses Air by default; Argon dimpling is only used if `dimple.gas` in `powermax45xp.json` is set to `"argon"` (no on-screen switch). |
| **`MARKAIR`** | Air plasma marking | Traces open or closed paths with no kerf offset and no lead-in, THC off, using the active machine's Air marking chart (`Light` or `Heavy`). |
| **`MARKARGON`** | Argon plasma marking | Same as `MARKAIR` using the active machine's Argon marking chart (crisper, narrower scribe lines on Powermax 45XP). |
| **`STOCK`** | Display-only sheet & remnant outline | Stripped of all machine motion and carried as `;ArcRunner:stock` header comments. Outermost closed shapes draw as dim-grey (`#8A9A90`) sheet borders; nested shapes inside a border draw as hatched used/cut-out areas in both `CUT SETUP` and the main preview (following `SHEET ALIGN`). |
| **Any other layer name** | Normal plasma cut (`CUT`) | Full kerf-compensated plasma cutting with lead-ins, inside-first order, and active material speed. |

- **Automatic Phase Order:** Regardless of layer order in LightBurn, ArcRunner always runs phases in the order **`DIMPLE` → `MARKAIR` → `MARKARGON` → `CUT`** so spotting and marking happen on the intact sheet before parts drop out.
- **Automatic Phase-Transition Pauses:** Whenever two consecutive phases differ in consumable set, cutter mode, gas, or amperage, the filter inserts an `M0` pause and `tip_change.py` opens a modal setup prompt with **zero automatic motion** (Section 6.2).
- **Cutters Without Marking/Dimpling:** If the active plasma machine profile does not support marking or dimpling (for example, the **PrimeWeld CUT60**), `DIMPLE`, `MARKAIR`, and `MARKARGON` layers are skipped cleanly and noted in the filtered G-code header.

### 3.3 Kerf/Speed Filter & `CUT SETUP` Review (`kerf_core.py`, `kerf_review.py`)
When you open a LightBurn export in QtPlasmaC, `custom_filter.py` filters it automatically and **`CUT SETUP`** opens **full screen** so you can inspect the cut plan before running. The preview fills the extra space; the control column stays a fixed width on the right, with `CANCEL` and `APPLY` side by side at the bottom of that column (`CANCEL` left, `APPLY` right) so a right-handed operator can rest a hand on the right edge of the screen. Only the colour legend sits under the preview. You can reopen it any time while the machine is idle by tapping **`CUT SETUP`** (slot 18) in the DRO top bar.

![CUT SETUP Review Window — Outside (Orange), Inside (Cyan), No-Kerf Open Paths (Magenta), Dimple Crosshairs (White), MARKAIR (Yellow-Gold), MARKARGON (Violet), Dashed Offset Paths, Direction Arrows, STOCK Sheet Outline (Dim Grey) with Hatched Used Areas, and Lead-In / Marking Controls](marking/screenshots/cut_setup_stock.png)

- **Preview Colors & Geometry:**
  - **Orange solid / pale-orange dashed:** **Outside** perimeter cuts — offset outward by half the kerf width and forced **clockwise (`CW`)** so the plasma swirl keeps the squarest edge on the finished part.
  - **Cyan solid / pale-cyan dashed:** **Inside** holes and cutouts — offset inward by half the kerf width and forced **counter-clockwise (`CCW`)** so the scrap stays on the left of travel.
  - **Magenta solid:** **No-kerf cuts** (open paths such as single-line text or scribe lines) — cut right on the line with no kerf offset and no lead-in.
  - **White lines & red dots:** **Lead-in** moves and **pierce points** (always placed on the scrap side). Every lead-in ends, and every lead-out starts, exactly on the **dashed torch path** (half a kerf off the part outline), not on the solid outline. The dashed path is drawn slightly farther out than true scale so it stays visible, and the leads are drawn to meet it.
  - **White crosshairs / yellow-gold solid line / violet solid line:** **`DIMPLE`**, **`MARKAIR`**, and **`MARKARGON`** features.
  - **Dim grey outline / hatched grey fill (`Stock` / `Used`):** **`STOCK`** layer sheet borders and nested previously cut-out remnant areas. Never selectable, flippable, or counted as cuts. If any cut or mark path extends outside the stock border or crosses into a used area, `CUT SETUP` shows a non-blocking warning in the banner and info line.
  - **Direction arrows & cut numbers:** Show travel direction and execution sequence—**inside shapes always cut before their enclosing outside shape** so holes cut while the part is still held by the sheet.
- **Operator Controls:**
  - **Material:** Pick any material from the active machine's table; kerf width and speed update live.
  - **`KERF` Width & `OVERRIDE`:** Shows the selected material's kerf width (greyed out). Tap **`OVERRIDE`** to unlock **`−` / `+`**, which step **`0.05 mm`** (`0.002 in`) between `0` and `6 mm`; the dashed path, leads, and G-code update live. Use it to dial in a material whose published kerf is not accurate—measure a test cut and adjust. The override is for **this job only**: it is never saved to the material file, turning `OVERRIDE` off returns to the material value, and changing material or opening another file clears it. When active, the info line shows **(override)** and the G-code carries a comment such as `;ArcRunner:kerf-override=2.00 (material 1.35)`. Inch (`G20`) files display kerf in inches.
  - **Lead-In Length & Style (`Arc` / `Line`):** Defaults to the **greater of `5.0 mm` (`0.20 in`) and the material thickness** (parsed from the material name, e.g., `6 mm` plate defaults to a `6.0 mm` lead-in; `3 mm` sheet defaults to `5.0 mm`).
  - **Lead-Out Length & Style (`Arc` / `Line`):** Defaults to **`0.0 mm`** (off).
  - **Marking Depth (`Light` / `Heavy`):** Appears when the job has `MARKAIR` or `MARKARGON` layers; switches between the machine profile's Light and Heavy marking charts (Aluminum uses a single style) and previews the amps, speed, and cut height.
  - **`PLACE LEAD`** *(default, left button)*: Tap any closed contour at the spot where you want its entry placed—one touch places **both the lead-in and lead-out** at that point (overriding automatic lead placement for that shape). `CUT SETUP` opens in this mode.
  - **`FLIP SHAPE`** *(right button)*: Tap this button, then tap any closed contour in the preview to override its **outside / inside** classification.
  - **Zoom and pan:** The strip on the right edge of the preview has **`+`** / **`−`** (about 1.5× per step, up to 40×), arrows that pan by about a quarter of the view, and **`FIT`** to show the whole job again. The mouse wheel zooms at the cursor, and a two-finger pinch zooms where supported. You can also **press and drag** on the preview with one finger (or hold the left mouse button and drag) to move the view, the same way as on the `MAIN` preview; drag only moves the view after you have zoomed in. A quick tap that does not move still places a lead or flips a shape, and a drag never does. The view returns to `FIT` when `CUT SETUP` opens; changing kerf, leads, or material keeps the current zoom.
  - **`APPLY` / `CANCEL`:** `APPLY` saves your overrides for that file and reloads the filtered G-code into QtPlasmaC. Changing the material in QtPlasmaC while idle also re-filters the loaded LightBurn file automatically. Non-LightBurn files (such as QtPlasmaC Conversational shapes or hand-written `.ngc` files) bypass the filter completely untouched.

### 3.4 Tailscale + Samba Shared Drop Folder on the M720q
Run these commands once on the Debian 13 M720q so you can drop `.ngc` files from any computer on your Tailnet straight into QtPlasmaC's `~/linuxcnc/nc_files` folder:

```bash
# 1. Install and connect Tailscale
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --hostname=plasma-table

# 2. Install Samba and create a share for ~/linuxcnc/nc_files
sudo apt update && sudo apt install -y samba
mkdir -p ~/linuxcnc/nc_files

sudo tee -a /etc/samba/smb.conf > /dev/null <<'EOF'

[nc_files]
   path = /home/torban/linuxcnc/nc_files
   browseable = yes
   writable = yes
   valid users = torban
   create mask = 0664
   directory mask = 0775
EOF

# 3. Set Samba password and restart service
sudo smbpasswd -a torban
sudo systemctl restart smbd
```
*(Replace `torban` above with your actual Debian username if different.)*

- **From Windows / Linux / macOS on Tailscale:** Map `\\plasma-table\nc_files` (Windows) or `smb://plasma-table/nc_files` (Linux/macOS), or use **SFTP** (`sftp://torban@plasma-table/home/torban/linuxcnc/nc_files`) with zero Samba config needed.
- Keep your G-code in the **`G-Code`** folder inside the share (`~/linuxcnc/nc_files/G-Code`). On the touchscreen, tap the **file name / `OPEN`** bar at the top right of the `MAIN` screen, open the `G-Code` folder, and your dropped `.ngc` files appear there.

---

## 4. QtPlasmaC Touchscreen Interface & Operator Walkthrough

QtPlasmaC is a **complete, turnkey plasma-cutting interface** shipped right inside LinuxCNC 2.9.10—you do not build the screen from scratch. During `pncconf` setup, select the **`16:9` widescreen layout** tailored for your **ASUS VT229H 21.5" 1080p capacitive touchscreen** *(built-in `4:3` and `9:16` portrait layouts are also available)*. The only UI elements you customize are live screen colors (`SETTINGS → GUI COLORS`), fonts (`qtplasmac_custom.qss`), and up to **20 custom User Button slots**. The screenshots in this section are **your own dot-matrix phosphor-green ArcRunner theme** captured from the QtPlasmaC simulator, shown full-screen, with the paired User Button layout installed by `setup-pack/install-pack.sh`.

### 4.1 `MAIN` Tab — Daily Operating Screen

The **`MAIN`** tab is the screen you use to run the table. The preview and material bar are on the left. The middle holds **`MACHINE`**, **`BUTTONS`**, **`ARC`**, **`CONTROL`**, **`SENSOR`**, **`THC`** and **`JOGGING`**. The wide column on the right holds the G-code listing and the **`DRO`**. The sections below describe every control, in the order you meet them from the top left.

**Button colours: amber means the machine moves, red means stop.** A button with a solid amber (`#FFB000`) background and black text physically moves the machine, either straight away or once you confirm it. This covers the jog buttons, `HOME ALL`, `CYCLE START` / `CYCLE RESUME`, `PROBE TEST`, `BOX FRAME`, `BAND FRAME`, `CHANGE TIP`, `SAFE PARK`, `GOTO HOME`, the `GO` pad's `GO`, the preview's `MOVE LASER HERE` / `MOVE TORCH HERE`, the `CUT RECOVERY` arrows, `REV` and `FWD`, and the tip-change windows' `START ANYWAY`, `CHANGE TIP`, `RETURN TORCH` and `CONTINUE` buttons. A button that only opens a window, such as an axis `GO` button, the preview tap-to-go button or `CUT SETUP`, stays green; the button inside that window that actually moves the machine is the amber one. **`CYCLE STOP`** and **`ESTOP`** are solid red (`#FF3B3B`) with black text, and turn darker red (`#C62828`) with white text while pressed, so the stop buttons are easy to find at a glance. When E-stop is tripped, `ESTOP` turns dark red (`#6E0F0F`) with white text and a bright red outline. Red is used only for these two stop buttons. Amber is also used for a few warning readouts that are not buttons, such as the worn-tip `TIP` readout and the duty-cycle warning; those are status indicators, not motion buttons.

![MAIN Tab in TORCH MODE — ArcRunner Dot-Matrix Green Theme, Full-Screen 1920×1080 Layout, with arcrunner_frame_test.ngc Loaded](v25-work/crops/main_torch_v25.png)

![MAIN Tab in LASER MODE — LASER MODE Button Lit, BOX FRAME and BAND FRAME Show LASER on the Third Line](v25-work/crops/main_laser_v25.png)

#### 4.1.1 Material Bar, VEL and Material Details

![MATERIAL Bar and VEL Readout, with the Material Details (FR, PH, PD, CH, KW) Shown in the Top-Left of the Preview](qtplasmac-ui/v22/panel_material_v22.png)

| Control | What it does |
|---|---|
| **`MATERIAL =`** | Drop-down list of the Powermax 45XP material table. Tap it and pick the material you are cutting. The chosen entry's pierce height, pierce delay, cut height, cut feed rate, cut volts and kerf width are loaded straight away. A program can also pick a material itself with `M190` (see `arcrunner_frame_test.ngc` in Section 4.1.8). With the Powermax 45XP profile, material `8` (`45A-STD | 6.4mm (1/4") Mild Steel`) is selected by default at LinuxCNC startup, after `CLEAR`, and when a program asks for the default material (`M190 P-1`), instead of material `0`. The LightBurn filter removes `M190` from LightBurn files, so a LightBurn job uses the material selected on screen unless you pick one in `CUT SETUP`. Picking another material in the `MATERIAL` drop-down or in `CUT SETUP` works as before and is not overridden during a job. The default comes from `default_material` in the plasma machine profile (Section 5.7). |
| **`VEL:`** | The actual feed rate the table is moving at right now, in the current units. It reads `0` when the machine is standing still. |
| **`FR` / `PH` / `PD` / `CH` / `KW`** | Details of the selected material, shown in the top-left corner of the preview: **FR** cut feed rate, **PH** pierce height, **PD** pierce delay (seconds), **CH** cut height, **KW** kerf width. Heights and kerf are in `mm` (`in` when the DRO is in inches). |

![MATERIAL Drop-Down Open, with the Wider 38 px Touch Scrollbar on the Right](qtplasmac-ui/v22/material_scrollbar_v22.png)

The material list has a **38 px wide scrollbar**, so it is easy to drag with a finger. Aluminum entries start with **`[DRAIN WATER!]`**: drain the water table below the slats before cutting aluminum.

#### 4.1.2 Preview Window and Preview Controls

The preview draws the loaded program: cut paths, rapid moves, the table outline, and the torch and laser markers. The plasma torch is a **red (`#FF3B3B`) circle** with a tiny center dot and no cross lines. The alignment laser is a **green (`#00FF66`) crosshair**, matching the green laser. Both markers are always shown, in **`TORCH MODE`** and **`LASER MODE`**, and keep the same on-screen size at any zoom. The green laser crosshair appears when a `[LASER_OFFSET]` is configured. The crosshair is drawn at the torch position minus the saved `[LASER_OFFSET]`, so with the sample offset `X 0.0`, `Y -50.0 mm` (`Y -1.969 in`) it appears `50 mm` (`1.969 in`) toward `+Y` from the torch. The tap-to-go target is a separate amber crosshair. These markers are only display aids; they do not move anything or change the offsets.

![Green Laser Crosshair, 50 mm Toward +Y from the Red Torch Circle, in the Preview](cp51-markers/main_preview_markers.png)

The preview controls are the small column of buttons between the preview and the `BUTTONS` panel:

:::side-layout preview
![Preview Controls: T, P and Z Views, the Tap-to-Go Target Button, Pan Arrows, Zoom + / −, and C (Clear Live Plot)](v25-work/crops/panel_preview_controls_v25.png)

| Button | What it does |
|---|---|
| **`T`** | Top-down view of the **whole table**. |
| **`P`** | Isometric (angled 3D) view. |
| **`Z`** | Top-down view of the program. `Z` is highlighted when it is the selected view. |
| **Target** (crosshair icon) | Arms the one-shot preview tap-to-go mode (Section 4.1.7). It lights up green while armed. |
| **`→` `←` `↑` `↓`** | Pan the view right, left, up or down. |
| **`+` / `-`** | Zoom in / zoom out. |
| **`C`** | Clears the live plot (the line that traces where the torch has actually been). |
:::

When no program is loaded, the preview shows the whole table whatever view is selected.

#### 4.1.3 MACHINE Panel

![MACHINE Panel (ESTOP, POWER, CYCLE START / PAUSE / STOP, FEED / RAPID / JOG Sliders)](cp58/panel_machine_only_v25.png)

| Control | What it does |
|---|---|
| **`ESTOP`** | Red button (dark red with white text and a bright red outline while E-stop is tripped). Shows the E-stop state. On this setup (`[GUI_OPTIONS] Estop type = 0` in the prefs file) it is an **indicator only** and keyboard `F1` does nothing. Pressing the physical mushroom E-stop button breaks `K_ESTOP`, which independently cuts ClearPath `Enable−` and Torch Start Relay `K1` in hardware and drops `TB6-5` (`IN4`) to `0 V`. To clear E-stop, twist/pull the physical mushroom E-stop button back out so `K_ESTOP` re-energizes and `TB6-5` returns `HIGH`, then press **`POWER`** (or `F2`). |
| **`POWER`** | Turns machine power on (`F2`) so LinuxCNC can control the drives, and off again. Turning power off (or any E-stop or motor fault) automatically unhomes all axes (`VOLATILE_HOME = 1`). Pressing and holding `POWER` for more than two seconds brings up the shutdown prompt. |
| **`CYCLE START`** | Starts the loaded program. On a live cut from idle, ArcRunner asks **“Was the tip changed before this job?”** (`YES` resets consumable totals and starts, `NO` [default] starts without resetting, `CANCEL` does not start; skipped on dry runs, run-from-line, and `CYCLE RESUME` — see Section 6.2). |
| **`CYCLE PAUSE`** | Pauses the running program. While paused it changes to **`CYCLE RESUME`** and flashes; press it again to carry on. |
| **`CYCLE STOP`** | Red button. Stops a running or paused program, and also stops a probe test, framing, a single cut, or a torch pulse started while paused. |
| **`FEED` slider** | Feed-rate override for cutting moves, shown as a percentage (`100%` = programmed feed). The label flashes when it is not 100%; tap the **`FEED`** label to return to 100%. |
| **`RAPID` slider** | Override for rapid (`G0`) moves, as a percentage. Tap the **`RAPID`** label to return to 100%. |
| **`JOG` slider** | Jog speed used by the on-screen jog buttons. Tap the **`JOG`** label to return to the default jog speed. |

#### 4.1.4 ARC and OVERRIDE, CONTROL, SENSOR and THC

![ARC Panel (Arc Voltage, OK LED, OVERRIDE − / +) and CONTROL Panel (TORCH ON, VELOCITY ANTI DIVE, VOID ANTI DIVE, MESH MODE, AUTO VOLTS, IGNORE OK), with the SENSOR Panel (FLOAT, OHMIC and BREAK LEDs) and THC Panel (ENABLE, UP / DOWN, ENABLED and ACTIVE)](cp58/panel_arc_control_sensor_thc_v25.png)

| Control | What it does |
|---|---|
| **Arc voltage** (large number under `ARC`) | The arc voltage measured by the Mesa THCAD-10. |
| **`OK` LED** | Lights when the plasma cutter's Arc OK signal is present. |
| **`OVERRIDE` `-` / `+`** | Lowers / raises the THC target voltage by one THC threshold step, which moves the torch a little lower / higher during the cut. The value shows the total override. Tap the **`OVERRIDE`** label to reset it to `0.00`. |
| **`TORCH ON` LED / `ENABLE`** | The LED shows the torch-on output. The `ENABLE` box allows the torch to fire. It starts **off** each time ArcRunner starts; if it is off, a program runs as a dry run without firing the torch. `TORCH PULSE` is only available when it is on. |
| **`VELOCITY ANTI DIVE` LED / `ENABLE`** | The LED lights when THC is locked because the cut speed dropped below the Velocity Anti Dive threshold (set on `PARAMETERS`). The box turns this lock on or off. ArcRunner turns it **on every time LinuxCNC starts**, whatever was saved last time. You can switch it off by hand for one session; the next start turns it back on. |
| **`VOID ANTI DIVE` LED / `ENABLE`** | The LED lights when THC is locked because a void (a gap or cut-out) was detected. The box turns void detection on or off. ArcRunner turns it **on every time LinuxCNC starts**, whatever was saved last time. You can switch it off by hand for one session; the next start turns it back on. |
| **`MESH MODE`** | For expanded metal: needs Arc OK to start moving, turns THC off, and keeps moving if Arc OK is lost. Can be switched during a cut. When you turn `MESH MODE` on, a reminder asks you to set the plasma cutter to its continuous pilot arc mode, for example **“MESH MODE ON. Set the Powermax 45XP to CONTINUOUS PILOT ARC mode (the expanded-metal mode button on the front panel), then press OK.”** When you turn it off, a matching reminder asks you to set the cutter back to its normal (non-continuous) mode. The cutter name and mode wording come from the active plasma machine profile. The reminder does not appear at startup and does not stop the checkbox from changing. |
| **`AUTO VOLTS`** | When on, THC uses the arc voltage sampled during the cut as its target instead of the material's Cut Volts. |
| **`IGNORE OK`** | When on, motion starts without waiting for Arc OK, THC is off, and losing Arc OK does not stop the cut. Can be switched during a cut. |
| **`SENSOR`: `FLOAT` / `OHMIC` / `BREAK`** | LEDs for the float switch, the ohmic probe, and the torch breakaway switch. |
| **`THC` `ENABLE`** | Turns torch height control on or off for cutting. |
| **`THC` `ENABLED` / `ACTIVE` / `UP` / `DOWN`** | LEDs: THC is enabled; THC is controlling Z right now; THC is moving Z up; THC is moving Z down. |

The unused **`OHMIC PROBE`** checkbox is hidden by the ArcRunner theme, because this table probes with the mechanical float switch. The **Override Jog** checkbox is not on `MAIN`; it is on the `SETTINGS` tab.

#### 4.1.5 BUTTONS Panel: EDIT G-CODE, MDI and the User Buttons

:::side-layout buttons
![BUTTONS Panel in TORCH MODE: EDIT G-CODE, MDI, and All 18 Panel User Buttons from FULL SCREEN / EXIT Through G-CODE REF / CALC](v25-work/btn_live_crop.png)

**`EDIT G-CODE`** (shown on two lines, `EDIT` / `G-CODE`) opens the G-code editor for the loaded program. While the editor is open the button reads **`EDIT CLOSE`**. **`MDI`** opens Manual Data Input: an entry box and the MDI history appear over the G-code listing so you can type a command. While MDI is open the button reads **`MDI CLOSE`**.

Below them are **18 user buttons in 9 rows of 2** (slots 1–16 and 19–20), plus **2 user buttons in the DRO top bar** (slots 17–18)—filling all **20 `[BUTTONS]` slots** installed by `setup-pack/install-pack.sh`. QtPlasmaC stores them in **`<machine>.prefs`** (for example `qtplasmac-metric.prefs`) under **`[BUTTONS]`** as `n Name` / `n Code` pairs. Close ArcRunner before editing that file by hand, because QtPlasmaC rewrites it on exit. With tool tips on, hovering over a button shows a short description.

| Row / Area | Left button | Right button |
|---|---|---|
| Row 1 | **`FULL SCREEN`** (slot 1) — switches between full screen and a maximized window, so the title bar and desktop panel come back. | **`EXIT`** (slot 2) — asks ArcRunner to close. The shutdown prompt **“Do you want to shutdown ArcRunner?”** appears first (Section 4.1.10). |
| Row 2 | **`PROBE TEST`** (slot 3) — `probe-test 10`: probes the sheet and holds the torch at pierce height for 10 s without firing. The button counts down; press it again to stop early. | **`TORCH PULSE`** (slot 4) — `torch-pulse 0.5`: pulses the torch on for 0.5 s. If you release the button before the countdown completes, the torch turns off when the countdown completes. Holding the button past the countdown keeps the torch on until you release it. Pressing the button again during the countdown turns the torch off. Needs `TORCH ON` `ENABLE` on. |
| Row 3 | **`SINGLE CUT`** (slot 5) — opens the Single Cut dialog for one straight cut without a G-code file. | **`NORMAL CUT`** (slot 6) — switches between normal cutting and **`PIERCE ONLY`** (pierce, no cutting move). The label reads `PIERCE ONLY` while that mode is on. |
| Row 4 | **`BOX FRAME`** (slot 7) — `framing` (fresh installs get `framing f7500`): lifts the torch to safe Z (top of Z travel less the THC offset), then traces the rectangle around the loaded program with the torch off. It always lifts to safe Z first, even if `usecurrentzheight` is in the code. The tracing speed comes from the **`FRAME SPEED`** setting on the `SETTINGS` tab (default `7500 mm/min`, `295.3 in/min`), not from the `f` value in this code (Section 4.5). | **`BAND FRAME`** (slot 8) — traces a rubber-band outline (the tightest outline) around the cut paths of the loaded program, with the same framing feed and Z behaviour. If the outline cannot be built, it traces the box instead and shows a message. |
| Row 5 | **`CHANGE TIP`** (slot 9, amber motion button) — `change-consumables X100 Y100 F3000`: usable whenever the machine is on, homed and stationary (either **idle** or **paused**; disabled while running or moving). **When idle:** lifts Z to safe Z (`zMax` minus THC `max-offset`) and rapids to machine `X 100`, `Y 100 mm` (`3.94 in`) with soft-limit and unit checking, and **no automatic return**. When the torch arrives, a tip-picker panel appears over the preview: swap the tip, pick the tip you installed, then press `NEW TIP (RESET TOTALS)` or `SAME TIP (KEEP TOTALS)`, or `KEEP PREVIOUS TIP RECORD` to leave the record as it was (Section 6.2). **When paused mid-job:** moves to `X 100`, `Y 100 mm`; to return, press `CHANGE TIP` again (stays paused), `CYCLE RESUME`, or `CYCLE STOP` (aborts). While the torch is parked, an instruction panel over the preview says what to do next (Section 6.2). **Speed:** every `CHANGE TIP` move, to the tip-change position and back, runs at the **current jog speed** (the `JOG` slider), limited to the machine's maximum velocity. If the jog speed cannot be read, the `F` value in the button code is used (`3000 mm/min`, `118.1 in/min`). When idle, the lift to safe Z is still a rapid move; only the X/Y move uses the jog speed. Once the torch returns from a paused tip change, the per-set **TIP CHANGE** dialog lets you select the installed consumable set and choose `SAME TIP (KEEP TOTALS)`, `NEW TIP (RESET TOTALS)`, or `CANCEL` (Section 6.2). | **`SAFE PARK`** (slot 10) — raises Z to machine `Z 95 mm` (`3.74 in`), then moves to machine `X 0`, `Y 1195 mm` (`47.05 in`) at the back of the table, out of the way for loading sheets. |
| Row 6 | **`WATER UP`** (slot 11) — toggles `qtplasmac.ext_out_0`, the water-table fill valve output. | **`WATER DOWN`** (slot 12) — toggles `qtplasmac.ext_out_1`, the drain/vent valve output. |
| Row 7 | **`AUTO DRAIN`** (slot 13) — toggles `qtplasmac.ext_out_2`, automatic water-table drain at the end of a job (Appendix D). | **`TORCH MODE`** ↔ **`LASER MODE`** (slot 14) — toggles the shared Torch/Laser mode latch in `arcrunner_postgui.hal`. The label follows the latch, and the button lights up in Laser Mode. The gamepad uses the same latch (Appendix A). |
| Row 8 | **`ARC MANUAL`** (slot 15) — opens this manual (`ArcRunner_Manual.pdf`) in a viewer on top of ArcRunner. | **`QT MANUAL`** (slot 16) — opens the built-in LinuxCNC QtPlasmaC documentation. |
| Row 9 | **`G-CODE REF`** (slot 19) — `%./gcode_reference.py`: opens a searchable G-code cheat sheet in an on-top window. It never talks to LinuxCNC, so it can stay open during a job. | **`CALC`** (slot 20) — `shop_calc.py`: opens LinuxCNC's built-in calculator, with mm/inch conversion and `X POS`, `Y POS` and `Z POS` buttons that read in the current work position once homed. **`EXIT`** sits below **`=`**. It never moves the machine, so it stays green and works during a job. |
:::

Slots 17 (**`GOTO HOME`**) and 18 (**`CUT SETUP`**) sit in the DRO top bar (Section 4.1.7).

The **`UNITS MM`** / **`UNITS INCH`** button is in the DRO top bar (Section 4.1.7).

The coordinates in `SAFE PARK` and `GOTO HOME` are multiplied by `[[#<_metric>*24.4+1]/25.4]`, which is `1.0` in `G21` mm mode and `1/25.4` in `G20` inch mode, so each button lands in the same physical spot in either mode. `CHANGE TIP` treats its `X100 Y100` values as machine units (`mm` on a metric config) and converts them automatically when idle in `G20` inch mode.

**BOX FRAME and BAND FRAME follow the mode.** The third line of each button shows which head will trace: **`TORCH`** or **`LASER`**.
- In **`TORCH MODE`**, both buttons trace with the torch, with no laser offset.
- In **`LASER MODE`**, both buttons trace with the alignment laser, shifted by the saved `[LASER_OFFSET]`, so the laser follows the outline.
- Both buttons work only when a program is loaded and the machine is on, idle and homed.
- **Framing speed:** both buttons trace at the **`FRAME SPEED`** set on the `SETTINGS` tab (bottom of the `GUI SETTINGS` column, Section 4.5). The default is `7500 mm/min` (`295.3 in/min`).

![Laser Framing Out-of-Bounds Dialog (Left) and the ArcRunner Shutdown Prompt (Right)](qtplasmac-ui/v22/panel_dialogs_v22.png)

**Laser framing out of bounds.** If the laser path would go past an axis limit, ArcRunner does not move. It shows which axis and limit would be exceeded and by how much, and which way and how far to move the part so laser framing fits, for example *“Move the part up (+Y) by at least 30.00 mm”* (`1.18 in`).
- **`USE TORCH`** frames with the torch **for this run only**. ArcRunner stays in **`LASER MODE`**.
- **`CANCEL`** does nothing.
- If the laser path is longer than the axis travel, the dialog says that moving the part cannot make laser framing fit.

#### 4.1.6 JOGGING Panel

:::side-layout jog
![JOGGING Panel: CONTINUOUS / Step Drop-Down, FAST / SLOW, and the X, Y and Z Jog Buttons](qtplasmac-ui/v22/panel_jogging_v22.png)

| Control | What it does |
|---|---|
| **`CONTINUOUS`** | Drop-down for the jog step. **`CONTINUOUS`** jogs while the button is held. The step sizes come from the `.ini` (`INCREMENTS = 10, 1, .1, .01, .001`): `10`, `1`, `0.1`, `0.01`, `0.001 mm` (`0.394`, `0.0394`, `0.00394`, `0.000394`, `0.0000394 in`). With a step selected, each tap moves that distance. |
| **`FAST` / `SLOW`** | Shows the jog speed range in use. Tap to switch: `SLOW` is one tenth of the `FAST` range. |
| **`Y+` / `Y-`** | Jog Y toward the back (`+Y`) / toward the front (`-Y`). |
| **`X-` / `X+`** | Jog X left (`-X`) / right (`+X`). |
| **`Z+` / `Z-`** | Jog Z up (`+Z`) / down (`-Z`). |
:::

The six jog buttons are 64×64 px touch buttons with an arrow and the axis name. **When a cut is paused, the `CUT RECOVERY` panel replaces `JOGGING`** (Section 4.6).

#### 4.1.7 G-code Bar and DRO

![G-code Bar (CLEAR, File Name / OPEN, RELOAD)](qtplasmac-ui/v22/panel_gcode_bar_v22.png)

| Control | What it does |
|---|---|
| **`CLEAR`** | Unloads the program. If a program was loaded, the default material is selected again: material `8` (`45A-STD | 6.4mm (1/4") Mild Steel`) with the Powermax 45XP profile. If no program is loaded, it resets the preview to the full-table view. |
| **File name / `OPEN`** | The middle of the bar shows the loaded file name. Tap it to open the file browser over the preview, starting in `~/linuxcnc/nc_files`. Tap it again to close the browser. |
| **`RELOAD`** | Reloads the current program from disk, for example after editing it. |
| **G-code listing** | The loaded program with line numbers. The current line is highlighted while it runs. |

![DRO Panel — Top Bar with GOTO HOME & CUT SETUP, and Per-Axis GO Buttons Beside Each Readout](v25-work/dro_live_crop.png)

| Control | What it does |
|---|---|
| **`HOME ALL`** | Homes all axes in `HOME_SEQUENCE` order (Z up to its top stop first, then X left, then tandem Y1+Y2 front together). The label always reads `HOME ALL`. If every axis is already homed, the first press unhomes all axes and a second press rehomes them. |
| **`GOTO HOME`** (slot 17) | Rapids to the joint home positions: machine `X 0`, `Y 0`, `Z 95 mm` (`3.74 in`) on the simulator. It sits in the DRO top bar next to `HOME ALL`. It is enabled only when the machine is on, idle and homed. |
| **`CUT SETUP`** (slot 18) | `%./cut_setup.py`: reopens the ArcRunner **`CUT SETUP`** review dialog (`kerf_review.py`) for the loaded LightBurn file while idle (Section 3.3). |
| **`WCS G54`** | Shows the active work coordinate system. Tap to choose another (`G54`–`G59.3`). |
| **`UNITS MM` / `UNITS INCH`** | Switches the DRO and jog units between millimetres (`G21`) and inches (`G20`). The label shows the units in use and lights up in inches. The switch happens while the machine is on and idle (Section 11.2). |
| **`CAMERA`** | Opens the camera view over the preview, for setting an origin with or without rotation. Shown only when a camera offset is saved. The simulator has one saved (`[CAMERA_OFFSET]` `X 25.0`), so `CAMERA` is visible in the screenshots. |
| **`SHEET ALIGN`** | ArcRunner sheet alignment: tap, then set **`SET 1ST POINT`** and **`SET 2ND POINT`** on one sheet edge. Work `X0 Y0` goes on the 1st point and the job rotates to match the edge, with no automatic motion. While a rotation is active the button is amber and reads **`RESET ALIGN`**; tap it to clear the rotation (Section 2.3). Shown only when a non-zero `[LASER_OFFSET]` is saved. |
| **`X0Y0`** | Sets the current torch position as work `X0 Y0`. |

Each axis row (`X`, `Y`, `Z`) has these controls:

| Control | What it does |
|---|---|
| **`HOME`** (per axis) | Homes that axis on demand (`HOME Y` rehomes tandem Y1+Y2 together). **Rehoming an already-homed axis takes two presses:** the first press unhomes it, and the second press homes it. Solo `HOME X` or `HOME Y` is blocked with a warning if Z is unhomed or below `-5.0 mm` (`-0.20 in`). |
| **Axis letter** (`X`, `Y`, `Z`) | Names the axis. It is dimmed until that axis is homed. |
| **Readout** | The axis position in the current work coordinate system, in mm or inches. |
| **`GO`** (per axis, `axis_goto.py`) | Immediately left of each axis's `0` button. Opens a touch **number pad** (`GO TO X (mm)` or `(in)`, matching the DRO units) with `0–9`, `.`, `+/-`, backspace, `CLEAR`, `GO`, and `CANCEL`. The number pad's **`GO`** button is amber (`#FFB000`, black text) because it starts a machine move. Tapping **`GO`** rapids **only that axis** to the entered work coordinate (`G90 G0 <axis><value>`), automatically converting units if the DRO and interpreter differ, checking soft limits in machine coordinates before moving, and restoring the prior task mode and `G91` if active. Enabled only while the machine is on, all axes are homed, and the interpreter is idle. |
| **`0`** (per axis) | Drop-down: **Zero** (set this axis to zero), **Set** (type a value), **Divide By 2** (halve the displayed value), **Set To Last** (return to the previous value). |

The six buttons `GOTO HOME`, `CUT SETUP`, `WCS`, `UNITS`, `CAMERA`, and `SHEET ALIGN` sit edge to edge across the DRO top bar above the coordinate boxes.

**Homing safety rules on the real machine:** Turning `POWER` (`F2`) on energizes all four ClearPath-SD motors stationary—nothing moves until you tap **`HOME ALL`** or a per-axis **`HOME`** button. Before an axis is homed, its ClearPath motor holds at the reduced **Homing Torque Limit** (`15–20%`), so always home before jogging or cutting. Any power loss, E-stop, `POWER` off, or motor fault automatically unhomes all axes (`VOLATILE_HOME = 1`). See Section 11.3 for full details.

**Live Torch & Laser Markers and Saved Table Fixtures (`preview_overlay.py`):** The main preview draws an always-on **red (`#FF3B3B`) circle with a tiny center dot and no cross lines** at the live torch position (fixed 26 px diameter and 2 px line at any zoom) and, when a laser offset is configured, a thinner **green (`#00FF66`) crosshair with no ring** at the live laser position (fixed 20 px arms). Both are always shown, in **`TORCH MODE`** and **`LASER MODE`**, and both follow jogs live. Any LightBurn **`STOCK`** border and hatched used areas travel in work coordinates with your `G54` offset and `SHEET ALIGN` rotation. **Saved fixtures** (such as clamps or the water-table edge) are loaded from `~/linuxcnc/nc_files/G-Code/arcrunner_fixtures.gc` (export plain `G0`/`G1`/`G2`/`G3` XY outlines from LightBurn with machine origin at `G54 X0 Y0`, using `;name <label>` comments to name each clamp) and drawn in **muted steel blue (`#5A7FA8`, 2 px solid)** in **machine coordinates** so they stay fixed when you rotate a sheet. The file reloads automatically within ~2 seconds when edited, and is silently skipped if absent. On program load and at `CYCLE START`, if any torch-on cut move comes within `10 mm` of a fixture outline, ArcRunner shows a non-blocking warning naming the fixture.

**Preview Tap-to-Go Target (`preview_goto.py`):** A small checkable crosshair-target button sits in the preview's right-edge button strip directly under **`Z`**. Unlike LightBurn's map mode, it is strictly one-shot and never moves the machine on a preview tap alone:

1. **Arm:** Tap the target button while the machine is on, homed, and idle. The button lights up green, the preview switches to top view (keeping your current zoom and pan if already in top view), and the status bar reads `Tap the preview where you want to go`.
2. **Pick:** Tap anywhere on the preview. Stock line-selection is suppressed, no motion occurs, an amber crosshair marks the spot (tracking pan and zoom), and a small floating bar appears at the bottom of the preview showing the work `X`/`Y` coordinates (in mm or inches, accounting for `G54` offset and `SHEET ALIGN` rotation) with amber **`MOVE LASER HERE`** (shown when a `[LASER_OFFSET]` is saved), amber **`MOVE TORCH HERE`**, and **`CANCEL`**. Tapping the preview again re-picks the spot.
3. **Move:** Only an explicit press on an amber **`MOVE`** button moves the machine. ArcRunner checks machine soft limits first, raises `Z` to safe height (`G53 G0 Z`, `5 mm` / `0.20 in` below `AXIS_Z MAX_LIMIT`), then rapids `X`/`Y` so the chosen head lands on the picked spot, and immediately disarms.
4. **Auto-disarm:** The mode disarms automatically after a move, on **`CANCEL`**, on tapping the target button again, after `30 s` without a pick or move, on a tab change, on program load or run, or on `ESTOP` / machine off / losing homed state.

#### 4.1.8 Frame Test Program: `arcrunner_frame_test.ngc`

`setup-pack/install-pack.sh` copies `arcrunner_frame_test.ngc` into `~/linuxcnc/nc_files`. It draws an L shape with a hole, a separate triangle, and a parabola made of short segments, with rapid moves that go outside the outline. Use it to try **`BOX FRAME`** and **`BAND FRAME`** in both modes. Near the top it has:

```gcode
M190 P0
M66 P3 L3 Q1
F#<_hal[plasmac.cut-feed-rate]>
```

`M190 P0` selects material 0, `M66 P3 L3 Q1` waits up to 1 second for QtPlasmaC to confirm the material change, and `F#<_hal[plasmac.cut-feed-rate]>` sets the feed to that material's cut feed rate, so no feed-rate warning appears.

#### 4.1.9 Tabs and Status Bar

![Bottom Status Bar — JOB Estimate, DUTY Readout, TOOL, Active G/M-Codes, and TIP Readout Naming the Installed Consumable Set with Its Wear](cp68-tip-name/status_bar_tip_name_crop.png)

The tabs **`MAIN`**, **`CONVERSATIONAL`**, **`PARAMETERS`**, **`SETTINGS`**, and **`STATISTICS`** switch screens. The status bar under them displays system messages on the left (including **“ERROR SENT TO MACHINE LOG”** when an error is logged—viewable on the `STATISTICS` tab), followed from left to right by:

- **`JOB <elapsed>/<est>` + progress bar (`job_estimate.py`):** Always visible in the status bar—reads `JOB 0:00/0:00` with an empty bar when no program is loaded or after `CLEAR`. Once a file is loaded, it parses LinuxCNC's filtered G-code once to estimate total job time, then updates live as `elapsed / (elapsed + remaining)` so the estimate follows reality (learned probing time, feed override, duty-cycle cooldowns, and pauses). The estimate follows the feed override: while the override is not `100%`, an amber **`@NNN%`** tag beside the estimate shows the override in use. When the job finishes, it displays the actual time with a full bar.
- **`DUTY <amps> <pct>% <used>/<allow>` + progress bar (`duty_cycle.py`):** Rolling 10-minute plasma duty-cycle indicator for the active machine profile (Section 4.1.11).
- **`TOOL: TORCH`**, **`G-CODES`**, and **`M-CODES`:** Active tool and modal interpreter codes.
- **`TIP: <set> <used>/<limit>` (`tip_change.py`):** Names the consumable set currently installed in the torch and shows its wear, for example `TIP: Marking / Dimpling 0:12/3:00`. It reads `TIP: not set` until a set is recorded. It updates as soon as the installed set changes (idle CHANGE TIP picker, `TIP CHANGE` dialog, or `CYCLE START`) and after a wear reset. Green under the limit; turns amber when the torch-hours or pierce-count wear limit is exceeded—Section 6.2.

#### 4.1.10 Shutdown Prompt and Simulator Messages

Closing ArcRunner with **`EXIT`**, the window close button, or a long press on **`POWER`** shows **“Do you want to shutdown ArcRunner?”** with **`YES`** and **`NO`** (picture in Section 4.1.5). **`YES`** closes ArcRunner; **`NO`** keeps it open.

On a virtual machine only, the **“Unexpected realtime delay”** warning is hidden, because such delays are normal in a simulator. On the real M720q the warning is still shown.

#### 4.1.11 Plasma Duty-Cycle Limiter (`duty_cycle.py`)

ArcRunner automatically protects the active plasma cutter from overheating by tracking **actual arc-on time over a rolling 10-minute (`600 s`) window**. Duty-cycle ratings are loaded automatically from the active machine profile in `plasma_machines/*.json` (Powermax 45XP table below; PrimeWeld CUT60 is `100% @ 46 A` and `60% @ 60 A`—Section 5.7). History is saved in `arcrunner_duty_history.json` inside the LinuxCNC config directory, so recent cutting still counts across LinuxCNC restarts.

![Bottom Status Bar Showing JOB Estimate, DUTY 45A Rolling Allowance Indicator Left of TOOL: TORCH, and TIP Wear Indicator](v24-work/crops/duty_status_bar_v24.png)

| Powermax 45XP Cut Current (200–240 V 1-ph, 40 °C / 104 °F) | Rated Duty Cycle | Max Arc-On Time in Any Rolling 10:00 Window |
|---|---|---|
| **`≤ 32 A`** | `100%` | `10:00` (continuous) |
| **`33 – 41 A`** *(uses 41 A rating)* | `60%` | `6:00` |
| **`42 – 45 A`** *(uses 45 A rating; also default if `CUT_AMPS` is missing)* | `50%` | `5:00` |

Between rated points, `duty_cycle.py` conservatively uses the **next higher rated point's lower duty cycle**. If a material entry has no valid amperage, it defaults to **`45 A` (`50%`)**.

- **Status Bar Readout (left of `TOOL:`):** Displays selected amps, percentage of allowance used, `used/allowance` (`M:SS/M:SS`), and a compact progress bar. The bar is phosphor green below `80%`, turns amber as a warning at `80%` and above, and switches to a bright amber **`DUTY COOLDOWN M:SS`** countdown banner while holding between cuts. Hovering shows a tooltip with the cutter rating, remaining allowance, and next cut estimate.
- **Automatic Pre-Pierce Hold (Never Mid-Cut):** Before each pierce, `duty_cycle.py` estimates the next cut's arc-on time from the loaded G-code, material pierce/puddle/end delays, and current feed override. If starting that cut would exceed the 10-minute allowance, the HAL pre-pierce gate in `arcrunner_postgui.hal` (`qtplasmac.duty_hold`) holds motion at the next pierce point **with the torch off**. Once enough earlier arc-on time ages out of the rolling 10-minute window, the hold clears and cutting resumes automatically. A cut already in progress is never interrupted.
- **Operator Controls During Cooldown:**
  - **`CYCLE STOP`** cancels the job and clears the cooldown hold immediately.
  - **`CYCLE PAUSE`** pressed manually during a cooldown switches the readout to `[PAUSED]` and keeps the job paused after cooldown finishes until you press `CYCLE RESUME`.
  - **Dry runs** (`TORCH ON ENABLE` off) neither consume duty cycle nor trigger cooldown holds.
- **Single Cut Longer Than the Whole Allowance:** If one continuous cut is longer than the entire rolling allowance (for example, a 6-minute cut at `45 A` where the allowance is `5:00`), ArcRunner waits for **full recovery** (rolling window drained), logs a warning in the machine log, and then runs the cut through without mid-cut interruption.
- **Switching or Adding Plasma Cutters:** Switching machines in **`SETTINGS → UTILITIES → PLASMA MACHINE`** reloads `duty_cycle.py` automatically with the new cutter's `duty_cycle` ratings from `plasma_machines/<id>.json` (Section 5.7)—no Python edits required.


### 4.2 How QtPlasmaC Controls Torch Height (IHS Touch-Off & Cut Cycle)

![QtPlasmaC Torch Heights Diagram](qtplasmac-ui/qtplasmac_heights_diagram.png)

Every time a LightBurn or Conversational G-code file executes **`M3 $0 S1`**, QtPlasmaC automatically runs the full **Initial Height Sensing (IHS)** and **Torch Height Control (THC)** sequence using your mechanical Z float switch (`IN1`) and THCAD-10:
1. **`Z Max` → `Probe Height`:** Torch rapids down from `Z Max` (or `Safe Height`) to `Probe Height` above the slats, then slows to `Probe Speed` until the **Z Float Switch (`IN1`)** trips.
2. **Float Travel Offset → `Pierce Height`:** QtPlasmaC automatically subtracts your calibrated **Float Switch Travel** to find exact plate top (`Z = 0`), lifts to **`Pierce Height`** (`3.8 mm` / `0.15 in` standard, `4.6 mm` / `0.18 in` for `12 mm` / `1/2 in` stainless), and fires `K1` (`OUT0`).
3. **`Arc OK` & `Pierce Delay`:** Once Powermax 45XP closes **`Arc OK` (`IN0`)**, QtPlasmaC waits for the material's **`Pierce Delay`** so the arc blows cleanly through the plate.
4. **`Cut Height` & Active THC:** Torch plunges to **`Cut Height`** (`1.5 mm` / `0.06 in` standard), begins X/Y motion, and engages **THCAD-10 THC** (automatically locking THC off in corners via **VAD** and inside small holes via **Hole Sensing**).
5. **`M5 $0` → `Safe Height`:** At the end of the cut, QtPlasmaC shuts off `K1` and retracts to **`Safe Height`** (e.g., `25 mm` / `1.0 in`) before rapid-moving to the next pierce.

---

### 4.3 `CONVERSATIONAL` Tab — On-Screen Shape Generator

![CONVERSATIONAL Tab — Line Shape (Point → Point) in the ArcRunner Dot-Matrix Green Theme](qtplasmac-ui/v18/qtplasmac_conversational_v18.png)

Use the **`CONVERSATIONAL`** tab to knock out simple shop parts right at the 21.5" touchscreen without opening LightBurn:
- **Built-In Shapes:** Line, Circle, Triangle, Rectangle, Polygon, Bolt-Circle, Slot, Star, Gusset, and Sector.
- **Workflow:** Tap a shape icon → choose **Exterior** (outside cut) or **Interior** (hole) → enter dimensions (`mm` or `in`) and lead-in length (`3–5 mm` / `0.12–0.20 in`) → tap **`PREVIEW`** → tap **`ADD`** to stack multiple features (or **`ARRAY`** to nest copies) → tap **`SEND`** to load straight onto the `MAIN` screen.
- **Origin matters:** Each shape has an **Origin** choice — **`BOTTOM LEFT`** (default) or **`CENTER`**. If you want shapes to share a center (e.g., a flange bore, bolt circle, and outer ring all at `X = 100, Y = 100`), select **`CENTER`** on every shape; with **`BOTTOM LEFT`**, the typed `X/Y` is the corner of each shape's bounding box, so different-sized shapes end up with different centers.
- **Undo:** **`UNDO`** removes the last shape added and **`NEW`** clears everything. Added shapes cannot be edited in place — undo and re-add them.
- **Array:** The **Array** panel can repeat a shape in a grid, for example **2 Columns × 2 Rows** at **`115 mm`** offsets — four `100 mm` flanges with a `15 mm` web. The built-in Array makes straight rectangular grids only; for tighter staggered (hex) nesting of round parts, use LightBurn's **Grid Array → Shift Half** before exporting.

---

### 4.4 `PARAMETERS` Tab — Materials, Probing (IHS), THC & Safety

![PARAMETERS Tab — Powermax 45XP Material Table (00000: 45A-STD, 1.5 mm / 16 GA Mild Steel)](qtplasmac-ui/v18/qtplasmac_parameters_v18.png)

- **Cut Parameters & Material Library:** Create, edit, and save every Powermax 45XP material entry (Section 5) — Pierce Height, Pierce Delay, Puddle Jump, Cut Height, Cut Speed, Cut Volts, Kerf Width, and Cut Amps display.
- **Probing (IHS):** Set **Float Switch Travel**, **Probe Speed**, **Probe Height**, and **Safe Height**.
- **THC Tuning:** Configure **THC Speed / P-Gain**, **Voltage Tolerance**, **VAD (Velocity Anti-Dive)** threshold (`85–90%`), **Void Sense**, and **Auto Volts** (samples real post-pierce voltage automatically).

---

### 4.5 `SETTINGS` Tab — Live Color Theming, User Buttons & Laser Offsets

![SETTINGS Tab — GUI SETTINGS Column, All 20 USER BUTTON ENTRIES (Including CUT SETUP, G-CODE REF, CALC), and UTILITIES Column with PLASMA MACHINE Above SET OFFSETS](v25-work/crops/settings_full_v25.png)

- **Live `GUI COLORS` Customization:** Tap any color swatch under **`GUI COLORS`** (Foreground/Text, Highlight, LEDs, Background, Background Alt, Frames, E-Stop, Disabled, Preview Background) to re-theme the touchscreen live—no code editing required. *(Advanced button/font tweaks can also be made via Qt `.qss` stylesheets.)*
- **User Buttons & Peripherals:** The **`USER BUTTON ENTRIES`** list shows all 20 slots with their Name and Code (slots 1–16 and 19–20 hold the 9 paired rows in the `BUTTONS` panel, and slots 17–18 are `GOTO HOME` and `CUT SETUP` in the DRO top bar—Section 4.1.5). You can rename or edit buttons here; they are saved to `<machine>.prefs` `[BUTTONS]`.
- **`PLASMA MACHINE`** (`UTILITIES` column, above `SET OFFSETS`): Opens the **Plasma Machine** selector (`machine_selector.py`), listing every valid machine profile in `plasma_machines/*.json` (Section 5.7). Switching machines is idle-only and automatically: (1) flushes live consumable wear totals to the outgoing machine, (2) saves any material table edits back to the outgoing machine's `.cfg` file, (3) loads the incoming machine's material table live, (4) persists the selected machine ID in `<machine>.prefs`, and (5) reloads `duty_cycle`, `tip_change`, and `kerf_review` (re-filtering any loaded LightBurn job with the new profile).
- **`FRAME SPEED`** (bottom of the `GUI SETTINGS` column, left side): Sets how fast **`BOX FRAME`** and **`BAND FRAME`** trace the outline. Tap **`−`** or **`+`** to change it in steps of `500 mm/min`. The range is `500 mm/min` up to the machine maximum from `MAX_LINEAR_VELOCITY` × 60 (`21000 mm/min` on the simulator, `15000 mm/min` with the table safe-start limits), and the default is `7500 mm/min` (`295.3 in/min`). The value is shown in `in/min` while the DRO is in inches. It is saved right away in `<machine>.prefs` as `[ARCRUNNER]` `FRAME_SPEED` (always in mm/min), so it is kept after a restart. This setting overrides any `f` value in the `BOX FRAME` button code, including after **`SAVE`** or **`RELOAD`** in `USER BUTTON ENTRIES`, so there is no need to edit that code to change the framing speed. Both frames always lift the torch to safe Z before moving, and `usecurrentzheight` in the button code is ignored. The `TORCH` / `LASER` framing modes are not affected.
- **`SET OFFSETS`** (bottom right, below `PLASMA MACHINE`): Opens the laser/camera offset dialog where the calibrated **`[LASER_OFFSET]`** `X / Y` values are entered or captured (Section 2.2).

![SETTINGS → UTILITIES → PLASMA MACHINE Selector Dialog (Hypertherm Powermax 45XP Active; PrimeWeld CUT60 Available)](v24-work/crops/plasma_machine_selector.png)

---

### 4.6 `STATISTICS` Tab & Mid-Cut `CUT RECOVERY`

![STATISTICS Tab — Job & Total Counters and Machine Log (Dot-Matrix Green Theme)](qtplasmac-ui/v18/qtplasmac_statistics_v18.png)

- **`STATISTICS` Tab:** Tracks **Pierce Count**, **Cut Length**, **Torch-On Time**, **Probe Time**, and **Program Run Time** for both the current job and a persistent running total (stored in `qtplasmac.prefs`), with individual **`RESET`** buttons and **`Change Consumables`** park/resume support (see Section 6.2).

:::cut-recovery-card
![CUT RECOVERY Panel (Shown in Place of JOGGING While a Cut Is Paused)](v25-work/cut_recovery_live.png)

**Recovering from a Mid-Cut Lost Arc (`CUT RECOVERY`):**
If a slag bridge, worn nozzle, or sudden arc loss interrupts a cut mid-path, you do **not** have to scrap the sheet or restart from line 1:
1. QtPlasmaC automatically pauses motion (or tap **`CYCLE PAUSE`** manually if you spot a bad cut).
2. The **`CUT RECOVERY`** pad shown at left **replaces the `JOGGING` panel automatically** whenever a cut is paused mid-cut—there is no separate button to tap to open it.
3. Use the **`REV` / `FWD`** buttons to jog the torch **backward along the exact programmed kerf path** to just before where the arc dropped (and use the directional arrows if you need a tiny kerf offset nudge).
4. *(Optional)* Tap **`CHANGE TIP`** if the nozzle/electrode is blown—the torch parks at machine `X 100`, `Y 100 mm` (`3.94 in`) so you can swap parts. It does **not** return automatically: follow the instruction panel that appears over the preview—swap the tip, then tap the amber **`CHANGE TIP`** again (stays paused), **`CYCLE RESUME`**, or **`CYCLE STOP`** to bring the torch back—then answer the per-set `TIP CHANGE` prompt (Section 4.1.5 and Section 6.2).
5. Tap **`RESUME`**—QtPlasmaC re-probes, re-pierces cleanly in the existing kerf, and finishes the rest of the part!
:::

---

## 5. Plasma Cut Charts, Marking Settings & Machine Profiles (Metric + Imperial)

All values below are extracted verbatim from the official **Hypertherm Powermax 45XP Operator Manual (809240, Section 10)**. Both **Metric** and **Imperial** units are shown side by side for quick reference.

### 5.1 Reliable Mechanized Pierce Limits (45 A Air Shielded)

| Material | Max Reliable Mechanized Pierce | Edge-Start Required Above | Notes |
|---|---|---|---|
| **Mild Steel** | **`12 mm` (`1/2 in`)** | `16 mm` (`5/8 in`) & thicker | Pierce height `3.8 mm` (`0.15 in`, 250%), delay `1.0 s` at `12 mm` (`1/2 in`) |
| **Stainless Steel** | **`12 mm` (`1/2 in`)** | `16 mm` (`5/8 in`) & thicker | At `12 mm` (`1/2 in`), raise pierce height to **`4.6 mm` (`0.18 in`, 300%)** & delay **`1.2 s`** |
| **Aluminum** ⚠ | **`10 mm` (`3/8 in`)** | `12 mm` (`1/2 in`) & thicker | **Drain water table below slats** before cutting aluminum (hydrogen hazard!) |
| **FineCut (Mild & SS)** | **`4 mm` (`10 GA`)** | Switch to 45 A Shielded above `4 mm` | Narrow kerf (`0.6–1.5 mm` / `0.017–0.055 in`), 40–45 A |

> **Recommended QtPlasmaC Material Naming Convention (Manual 45XP Amp & Water Reminder):**
> Because the Powermax 45XP front-panel amperage knob is set manually (no serial control), put the exact **amp setting, consumable type, thickness (metric + imperial), and water warning** right in each QtPlasmaC Material name so it stares you in the face before every cut:
> - `45A-STD | 6mm (1/4") Mild Steel`
> - `40A-FINECUT | 1.5mm (16GA) Mild Steel`
> - `45A-STD | 6mm (1/4") Aluminum [DRAIN WATER!]`

---

### 5.2 Mild Steel — 45 A Air — Shielded Mechanized
**Consumables:** Shield `220817` • Retaining Cap `220854` (`220953` ohmic) • Nozzle `220941` • Electrode `220842` • Swirl Ring `220857`
**Air Flow:** Hot (cutflow) `151 slpm` (`320 scfh`) • Cold (postflow) `184 slpm` (`390 scfh`)
**Cut Height:** `1.5 mm` (`0.06 in`) • **Pierce Height:** `3.8 mm` (`0.15 in` / `250%`)

#### Official Metric Stock Sizes (with Imperial Equivalents)

| Thickness (mm / in) | Pierce Delay | Best Quality Speed (mm/min / IPM) | Best Qual. Volts | Production Speed (mm/min / IPM) | Prod. Volts | Kerf Width (mm / in) |
|---|---|---|---|---|---|---|
| `2 mm` (`0.079 in`) | `0.2 s` | `5560 mm/min` (`219 IPM`) | `128 V` | `7910 mm/min` (`311 IPM`) | `125 V` | `1.4 mm` (`0.055 in`) |
| `3 mm` (`0.118 in`) | `0.2 s` | `3960 mm/min` (`156 IPM`) | `128 V` | `5590 mm/min` (`220 IPM`) | `128 V` | `1.4 mm` (`0.055 in`) |
| `4 mm` (`0.157 in`) | `0.4 s` | `2800 mm/min` (`110 IPM`) | `128 V` | `3960 mm/min` (`156 IPM`) | `128 V` | `1.5 mm` (`0.059 in`) |
| `6 mm` (`0.236 in`) | `0.6 s` | `1430 mm/min` (`56 IPM`) | `130 V` | `2110 mm/min` (`83 IPM`) | `127 V` | `1.5 mm` (`0.059 in`) |
| `8 mm` (`0.315 in`) | `0.6 s` | `1020 mm/min` (`40 IPM`) | `133 V` | `1385 mm/min` (`55 IPM`) | `130 V` | `1.7 mm` (`0.067 in`) |
| `10 mm` (`0.394 in`) | `0.8 s` | `780 mm/min` (`31 IPM`) | `136 V` | `920 mm/min` (`36 IPM`) | `134 V` | `1.8 mm` (`0.071 in`) |
| **`12 mm` (`0.472 in`)** ★ | `1.0 s` | `540 mm/min` (`21 IPM`) | `140 V` | `690 mm/min` (`27 IPM`) | `138 V` | `1.9 mm` (`0.075 in`) |
| *`16 mm` (`0.630 in`)* | *Edge Start* | `310 mm/min` (`12 IPM`) | `146 V` | `400 mm/min` (`16 IPM`) | `141 V` | `2.1 mm` (`0.083 in`) |

#### Official North American Gauge / Fractional Inch Sizes (with Metric Equivalents)

| Thickness (in / mm) | Pierce Delay | Best Quality Speed (IPM / mm/min) | Best Qual. Volts | Production Speed (IPM / mm/min) | Prod. Volts | Kerf Width (in / mm) |
|---|---|---|---|---|---|---|
| `16 GA` (`1.5 mm`) | `0.1 s` | `249 IPM` (`6325 mm/min`) | `128 V` | `320 IPM` (`8128 mm/min`) | `125 V` | `0.053 in` (`1.35 mm`) |
| `14 GA` (`1.9 mm`) | `0.2 s` | `225 IPM` (`5715 mm/min`) | `128 V` | `320 IPM` (`8128 mm/min`) | `125 V` | `0.054 in` (`1.37 mm`) |
| `10 GA` (`3.4 mm`) | `0.4 s` | `129 IPM` (`3277 mm/min`) | `128 V` | `181 IPM` (`4597 mm/min`) | `128 V` | `0.057 in` (`1.45 mm`) |
| `3/16 in` (`4.8 mm`) | `0.5 s` | `85 IPM` (`2159 mm/min`) | `129 V` | `122 IPM` (`3099 mm/min`) | `127 V` | `0.059 in` (`1.50 mm`) |
| `1/4 in` (`6.4 mm`) | `0.6 s` | `48 IPM` (`1219 mm/min`) | `130 V` | `72 IPM` (`1829 mm/min`) | `127 V` | `0.061 in` (`1.55 mm`) |
| `3/8 in` (`9.5 mm`) | `0.8 s` | `33 IPM` (`838 mm/min`) | `136 V` | `38 IPM` (`965 mm/min`) | `133 V` | `0.069 in` (`1.75 mm`) |
| **`1/2 in` (`12.7 mm`)** ★ | `1.0 s` | `18 IPM` (`457 mm/min`) | `141 V` | `24 IPM` (`610 mm/min`) | `139 V` | `0.077 in` (`1.96 mm`) |
| *`5/8 in` (`15.9 mm`)* | *Edge Start* | `13 IPM` (`330 mm/min`) | `146 V` | `16 IPM` (`406 mm/min`) | `141 V` | `0.082 in` (`2.08 mm`) |

*(★ = Maximum reliable mechanized pierce thickness.)*

---

### 5.3 Stainless Steel — 45 A Air — Shielded Mechanized
**Consumables & Air Flow:** Same 45 A Shielded stack as Mild Steel.
**Cut Height:** `1.5 mm` (`0.06 in`) • **Pierce Height:** `3.8 mm` (`0.15 in` / `250%`), **EXCEPT `12 mm` (`1/2 in`): `4.6 mm` (`0.18 in` / `300%`)**.

#### Official Metric Stock Sizes (with Imperial Equivalents)

| Thickness (mm / in) | Pierce Height | Pierce Delay | Best Quality Speed (mm/min / IPM) | Best Qual. Volts | Production Speed (mm/min / IPM) | Prod. Volts | Kerf Width (mm / in) |
|---|---|---|---|---|---|---|---|
| `2 mm` (`0.079 in`) | `3.8 mm` (`0.15"`) | `0.1 s` | `5620 mm/min` (`221 IPM`) | `126 V` | `7830 mm/min` (`308 IPM`) | `129 V` | `0.6 mm` (`0.024 in`) |
| `3 mm` (`0.118 in`) | `3.8 mm` (`0.15"`) | `0.2 s` | `3285 mm/min` (`129 IPM`) | `129 V` | `4725 mm/min` (`186 IPM`) | `128 V` | `0.9 mm` (`0.035 in`) |
| `4 mm` (`0.157 in`) | `3.8 mm` (`0.15"`) | `0.4 s` | `1995 mm/min` (`79 IPM`) | `130 V` | `2960 mm/min` (`117 IPM`) | `129 V` | `1.1 mm` (`0.043 in`) |
| `6 mm` (`0.236 in`) | `3.8 mm` (`0.15"`) | `0.6 s` | `1145 mm/min` (`45 IPM`) | `131 V` | `1695 mm/min` (`67 IPM`) | `131 V` | `1.2 mm` (`0.047 in`) |
| `8 mm` (`0.315 in`) | `3.8 mm` (`0.15"`) | `0.6 s` | `830 mm/min` (`33 IPM`) | `134 V` | `1100 mm/min` (`43 IPM`) | `134 V` | `1.4 mm` (`0.055 in`) |
| `10 mm` (`0.394 in`) | `3.8 mm` (`0.15"`) | `0.8 s` | `605 mm/min` (`24 IPM`) | `137 V` | `870 mm/min` (`34 IPM`) | `137 V` | `1.6 mm` (`0.063 in`) |
| **`12 mm` (`0.472 in`)** ★ | **`4.6 mm` (`0.18"`)** | **`1.2 s`** | `380 mm/min` (`15 IPM`) | `141 V` | `540 mm/min` (`21 IPM`) | `139 V` | `1.8 mm` (`0.071 in`) |
| *`16 mm` (`0.630 in`)* | *Edge Start* | *Edge Start* | `240 mm/min` (`9.4 IPM`) | `145 V` | `320 mm/min` (`13 IPM`) | `142 V` | `2.4 mm` (`0.094 in`) |

#### Official North American Gauge / Fractional Inch Sizes (with Metric Equivalents)

| Thickness (in / mm) | Pierce Height | Pierce Delay | Best Quality Speed (IPM / mm/min) | Best Qual. Volts | Production Speed (IPM / mm/min) | Prod. Volts | Kerf Width (in / mm) |
|---|---|---|---|---|---|---|---|
| `16 GA` (`1.5 mm`) | `0.15"` (`3.8 mm`) | `0.1 s` | `237 IPM` (`6020 mm/min`) | `125 V` | `320 IPM` (`8128 mm/min`) | `128 V` | `0.017 in` (`0.43 mm`) |
| `14 GA` (`1.9 mm`) | `0.15"` (`3.8 mm`) | `0.2 s` | `230 IPM` (`5842 mm/min`) | `126 V` | `320 IPM` (`8128 mm/min`) | `129 V` | `0.022 in` (`0.56 mm`) |
| `10 GA` (`3.4 mm`) | `0.15"` (`3.8 mm`) | `0.4 s` | `90 IPM` (`2286 mm/min`) | `130 V` | `134 IPM` (`3404 mm/min`) | `128 V` | `0.041 in` (`1.04 mm`) |
| `3/16 in` (`4.8 mm`) | `0.15"` (`3.8 mm`) | `0.5 s` | `63 IPM` (`1600 mm/min`) | `131 V` | `93 IPM` (`2362 mm/min`) | `130 V` | `0.044 in` (`1.12 mm`) |
| `1/4 in` (`6.4 mm`) | `0.15"` (`3.8 mm`) | `0.6 s` | `40 IPM` (`1016 mm/min`) | `131 V` | `59 IPM` (`1499 mm/min`) | `131 V` | `0.047 in` (`1.19 mm`) |
| `3/8 in` (`9.5 mm`) | `0.15"` (`3.8 mm`) | `0.8 s` | `26 IPM` (`660 mm/min`) | `137 V` | `29 IPM` (`737 mm/min`) | `136 V` | `0.061 in` (`1.55 mm`) |
| **`1/2 in` (`12.7 mm`)** ★ | **`0.18"` (`4.6 mm`)** | **`1.2 s`** | `12 IPM` (`305 mm/min`) | `142 V` | `19 IPM` (`483 mm/min`) | `140 V` | `0.075 in` (`1.91 mm`) |
| *`5/8 in` (`15.9 mm`)* | *Edge Start* | *Edge Start* | `10 IPM` (`254 mm/min`) | `145 V` | `13 IPM` (`330 mm/min`) | `142 V` | `0.096 in` (`2.44 mm`) |

---

### 5.4 Aluminum — 45 A Air — Shielded Mechanized
> **REMINDER:** Drain water table below slats and ventilate before cutting aluminum (hydrogen explosion hazard).

**Consumables & Air Flow:** Same 45 A Shielded stack. **Cut Height:** `1.5 mm` (`0.06 in`) • **Pierce Height:** `3.8 mm` (`0.15 in` / `250%`). **Max Mechanized Pierce: `10 mm` (`3/8 in`).**

#### Official Metric Stock Sizes (with Imperial Equivalents)

| Thickness (mm / in) | Pierce Delay | Best Quality Speed (mm/min / IPM) | Best Qual. Volts | Production Speed (mm/min / IPM) | Prod. Volts | Kerf Width (mm / in) |
|---|---|---|---|---|---|---|
| `2 mm` (`0.079 in`) | `0.1 s` | `7890 mm/min` (`311 IPM`) | `121 V` | `9585 mm/min` (`377 IPM`) | `134 V` | `1.3 mm` (`0.051 in`) |
| `3 mm` (`0.118 in`) | `0.2 s` | `4850 mm/min` (`191 IPM`) | `130 V` | `7120 mm/min` (`280 IPM`) | `129 V` | `1.5 mm` (`0.059 in`) |
| `4 mm` (`0.157 in`) | `0.4 s` | `3670 mm/min` (`144 IPM`) | `133 V` | `5650 mm/min` (`222 IPM`) | `129 V` | `1.5 mm` (`0.059 in`) |
| `6 mm` (`0.236 in`) | `0.5 s` | `2060 mm/min` (`81 IPM`) | `139 V` | `3095 mm/min` (`122 IPM`) | `132 V` | `1.6 mm` (`0.063 in`) |
| `8 mm` (`0.315 in`) | `0.6 s` | `1330 mm/min` (`52 IPM`) | `139 V` | `1830 mm/min` (`72 IPM`) | `136 V` | `1.7 mm` (`0.067 in`) |
| **`10 mm` (`0.394 in`)** ★ | `0.7 s` | `860 mm/min` (`34 IPM`) | `142 V` | `1015 mm/min` (`40 IPM`) | `140 V` | `1.9 mm` (`0.075 in`) |
| *`12 mm` (`0.472 in`)* | *Edge Start* | `620 mm/min` (`24 IPM`) | `144 V` | `745 mm/min` (`29 IPM`) | `142 V` | `2.0 mm` (`0.079 in`) |

#### Official North American Fractional Inch Sizes (with Metric Equivalents)

| Thickness (in / mm) | Pierce Delay | Best Quality Speed (IPM / mm/min) | Best Qual. Volts | Production Speed (IPM / mm/min) | Prod. Volts | Kerf Width (in / mm) |
|---|---|---|---|---|---|---|
| `1/10 in` (`2.5 mm`) | `0.2 s` | `240 IPM` (`6096 mm/min`) | `126 V` | `320 IPM` (`8128 mm/min`) | `131 V` | `0.056 in` (`1.42 mm`) |
| `1/8 in` (`3.2 mm`) | `0.4 s` | `170 IPM` (`4318 mm/min`) | `131 V` | `263 IPM` (`6680 mm/min`) | `128 V` | `0.060 in` (`1.52 mm`) |
| `3/16 in` (`4.8 mm`) | `0.4 s` | `120 IPM` (`3048 mm/min`) | `134 V` | `184 IPM` (`4674 mm/min`) | `130 V` | `0.061 in` (`1.55 mm`) |
| `1/4 in` (`6.4 mm`) | `0.5 s` | `70 IPM` (`1778 mm/min`) | `137 V` | `104 IPM` (`2642 mm/min`) | `132 V` | `0.063 in` (`1.60 mm`) |
| **`3/8 in` (`9.5 mm`)** ★ | `0.7 s` | `36 IPM` (`914 mm/min`) | `141 V` | `42 IPM` (`1067 mm/min`) | `139 V` | `0.073 in` (`1.85 mm`) |
| *`1/2 in` (`12.7 mm`)* | *Edge Start* | `21 IPM` (`533 mm/min`) | `145 V` | `26 IPM` (`660 mm/min`) | `143 V` | `0.082 in` (`2.08 mm`) |

---

### 5.5 FineCut Mechanized — Air (Thin Sheet up to `4 mm` / `10 GA`)
**Consumables:** Deflector `220955` or Shield `220948` • Retaining Cap `220854` (`220953` ohmic) • Nozzle `220930` • Electrode `220842` • Swirl Ring `220947`
**Air Flow:** Hot `155 slpm` (`330 scfh`) • Cold `215 slpm` (`460 scfh`)

| Material & Thickness (mm / GA) | Current | Cut Height (mm / in) | Pierce Height (mm / in) | Pierce Delay | Rec. Speed (mm/min / IPM) | Arc Volts | Kerf Width (mm / in) |
|---|---|---|---|---|---|---|---|
| **Mild Steel** `0.8 mm` (`22 GA`) | `40 A` | `1.5 mm` (`0.06"`) | `3.8 mm` (`0.15"`) | `0.1 s` | `8250 mm/min` (`325 IPM`) | `78 V` | `0.6 mm` (`0.024 in`) |
| **Mild Steel** `1.0 mm` (`20 GA`) | `40 A` | `1.5 mm` (`0.06"`) | `3.8 mm` (`0.15"`) | `0.2 s` | `8250 mm/min` (`325 IPM`) | `78 V` | `0.7 mm` (`0.020–0.028"`) |
| **Mild Steel** `1.5 mm` (`16 GA`) | `45 A` | `1.5 mm` (`0.06"`) | `3.8 mm` (`0.15"`) | `0.4 s` | `6400 mm/min` (`250 IPM`) | `78 V` | `1.2 mm` (`0.046 in`) |
| **Mild Steel** `2.0 mm` (`14 GA`) | `45 A` | `1.5 mm` (`0.06"`) | `3.8 mm` (`0.15"`) | `0.4 s` | `4800 mm/min` (`200 IPM`) | `78 V` | `1.2 mm` (`0.049 in`) |
| **Mild Steel** `3.0 mm` (`12 GA`) | `45 A` | `1.5 mm` (`0.06"`) | `3.8 mm` (`0.15"`) | `0.5 s` | `2500 mm/min` (`120 IPM`) | `78 V` | `1.3 mm` (`0.052 in`) |
| **Mild Steel** `4.0 mm` (`10 GA`) | `45 A` | `1.5 mm` (`0.06"`) | `3.8 mm` (`0.15"`) | `0.6 s` | `1900 mm/min` (`95 IPM`) | `78 V` | `1.3 mm` (`0.051 in`) |
| **Stainless** `1.0 mm` (`20 GA`) | `40 A` | `0.5 mm` (`0.02"`) | `2.0 mm` (`0.08"`) | `0.2 s` | `8250 mm/min` (`325 IPM`) | `68 V` | `0.6 mm` (`0.017–0.024"`) |
| **Stainless** `1.5 mm` (`16 GA`) | `45 A` | `0.5 mm` (`0.02"`) | `2.0 mm` (`0.08"`) | `0.4 s` | `6150 mm/min` (`240 IPM`) | `70 V` | `1.0 mm` (`0.039 in`) |
| **Stainless** `2.0 mm` (`14 GA`) | `45 A` | `0.5 mm` (`0.02"`) | `2.0 mm` (`0.08"`) | `0.4 s` | `4800 mm/min` (`200 IPM`) | `71 V` | `1.0 mm` (`0.040 in`) |
| **Stainless** `3.0 mm` (`12 GA`) | `45 A` | `0.5 mm` (`0.02"`) | `2.0 mm` (`0.08"`) | `0.5 s` | `2550 mm/min` (`120 IPM`) | `80 V` | `1.4 mm` (`0.049 in`) |
| **Stainless** `4.0 mm` (`10 GA`) | `45 A` | `0.5 mm` (`0.02"`) | `2.0 mm` (`0.08"`) | `0.6 s` | `1050 mm/min` (`75 IPM`) | `84 V` | `1.5 mm` (`0.055 in`) |

---

### 5.6 Hypertherm Powermax 45XP Marking & Dimpling Settings (`powermax45xp.json`)

All marking and dimpling operations on the Powermax 45XP use the **Marking / Dimpling** consumable set (**`Nozzle 420415`**, **`Shield 420542`**, `Cap 220854`, `Electrode 220842`, `Swirl 220857`) with the front-panel mode switch set to **`Gouge / Marking`** (max `25 A`, **THC off**, `0 s` pierce delay). ArcRunner selects these values automatically from `plasma_machines/powermax45xp.json` when filtering `DIMPLE`, `MARKAIR`, and `MARKARGON` LightBurn layers (Section 3.2).

#### Dimpling / Center-Punch Spotting (`DIMPLE` Layer)
*ArcRunner defaults to **Air** dimpling (`"gas": "air"` in `powermax45xp.json`). Argon dimpling is only used if `dimple.gas` in `plasma_machines/powermax45xp.json` is edited to `"argon"`; there is no on-screen switch for dimple gas.*

| Gas | Metal | Pierce Height (mm / in) | Spotting Time | Current |
|---|---|---|---|---|
| **Air** *(default)* | Mild Steel | `6.4 mm` / `0.25 in` | `50 ms` | `10 A` |
| **Air** *(default)* | Stainless Steel | `6.4 mm` / `0.25 in` | `50 ms` | `10 A` |
| **Air** *(default)* | Aluminum | `3.2 mm` / `0.13 in` | `150 ms` | `10 A` |
| **Argon** | Mild Steel | `3.2 mm` / `0.13 in` | `250 ms` | `20 A` |
| **Argon** | Stainless Steel | `3.2 mm` / `0.13 in` | `250 ms` | `10 A` |
| **Argon** | Aluminum | `0.5 mm` / `0.02 in` | `400 ms` | `20 A` |

#### Plasma Marking (`MARKAIR` & `MARKARGON` Layers — Light / Heavy Style)

| Gas | Metal | Style | Current | Cut Height (mm / in) | Pierce Height (mm / in) | Speed (mm/min / IPM) | Arc Volts |
|---|---|---|---|---|---|---|---|
| **Air** | Mild Steel | **Light** *(default)* | `10 A` | `6.4 mm` / `0.25 in` | `6.4 mm` / `0.25 in` | `2540 mm/min` / `100 IPM` | `134 V` |
| **Air** | Mild Steel | **Heavy** | `10 A` | `4.6 mm` / `0.18 in` | `4.6 mm` / `0.18 in` | `2540 mm/min` / `100 IPM` | `111 V` |
| **Air** | Stainless | **Light** *(default)* | `10 A` | `5.1 mm` / `0.20 in` | `5.1 mm` / `0.20 in` | `5080 mm/min` / `200 IPM` | `123 V` |
| **Air** | Stainless | **Heavy** | `10 A` | `6.4 mm` / `0.25 in` | `6.4 mm` / `0.25 in` | `3175 mm/min` / `125 IPM` | `133 V` |
| **Air** | Aluminum | **Single** | `11 A` | `2.5 mm` / `0.10 in` | `5.1 mm` / `0.20 in` | `5080 mm/min` / `200 IPM` | `98 V` |
| **Argon** | Mild Steel | **Light** *(default)* | `10 A` | `2.0 mm` / `0.08 in` | `2.0 mm` / `0.08 in` | `3175 mm/min` / `125 IPM` | `44 V` |
| **Argon** | Mild Steel | **Heavy** | `15 A` | `1.5 mm` / `0.06 in` | `1.5 mm` / `0.06 in` | `3175 mm/min` / `125 IPM` | `42 V` |
| **Argon** | Stainless | **Light** *(default)* | `12 A` | `2.5 mm` / `0.10 in` | `2.5 mm` / `0.10 in` | `3175 mm/min` / `125 IPM` | `46 V` |
| **Argon** | Stainless | **Heavy** | `15 A` | `2.5 mm` / `0.10 in` | `2.5 mm` / `0.10 in` | `2540 mm/min` / `100 IPM` | `46 V` |
| **Argon** | Aluminum | **Single** | `16 A` | `0.5 mm` / `0.02 in` | `0.5 mm` / `0.02 in` | `4445 mm/min` / `175 IPM` | `42 V` |

---

### 5.7 Plasma Machine Profiles, Adding a Machine & PrimeWeld CUT60

ArcRunner stores one JSON config file and one QtPlasmaC material table per plasma cutter inside **`plasma_machines/`** inside the LinuxCNC config directory. Open **`SETTINGS → UTILITIES → PLASMA MACHINE`** (Section 4.5) while idle to switch cutters—material table, consumable sets, per-set wear history, duty-cycle ratings, marking/dimpling support, and setup prompts all switch together. Reinstalling `setup-pack` never overwrites existing files in `plasma_machines/`.

**Default material (`default_material`):** Each plasma machine profile can name the material that is selected whenever QtPlasmaC would normally fall back to its default material: at LinuxCNC startup, after `CLEAR`, and for `M190 P-1`. The Powermax 45XP profile sets `"default_material": 8`, which is `45A-STD | 6.4mm (1/4") Mild Steel`. The PrimeWeld CUT60 profile sets `0`, the stock default. If the field is missing or the number is not in that machine's material table, QtPlasmaC's own default is used. See `plasma_machines/README.md` for the full profile reference.

#### Adding Another Plasma Machine (`plasma_machines/README.md`)
1. Copy an existing profile in `plasma_machines/`: copy `powermax45xp.json` if the new cutter supports marking/dimpling, or `primeweld_cut60.json` if it is cutting-only with a manual air regulator.
2. Rename the copy using lowercase letters, numbers, and underscores (for example `my_cutter_65.json`).
3. Copy a matching material table (such as `primeweld_cut60_material.cfg`) to `my_cutter_65_material.cfg` and enter your cutter's thicknesses, kerf, pierce height/delay, cut height, speed, amps, and volts.
4. Edit the new `.json` file so `id` matches the filename (without `.json`) and `material_file` matches your `.cfg` filename, then set `amperage`, `modes`, `duty_cycle`, `wear_limits`, `consumable_sets`, `cutting_set_rules`, and optional `air_pressure`, `dimple`, and `marking` blocks (set unsupported optional blocks to `null`).
5. Tap **`SETTINGS → UTILITIES → PLASMA MACHINE`** while idle—the dialog rescans `plasma_machines/` every time it opens. Invalid JSON files are logged and skipped safely without crashing QtPlasmaC.

#### PrimeWeld CUT60 Profile (`primeweld_cut60.json`)
- **Output & Input Power:** `20–30 A` on `120 V`, `20–60 A` on `240 V` (rows above `30 A` require `240 V`; blowback, non-HF start; `IPT60` / `PTM-60` CNC torch).
- **Recommended CNC Mode:** **`Expanded Metal`** (continuous pilot that restrikes automatically; recommended by the PrimeWeld GEN4 manual for CNC).
- **Duty Cycle (10-minute rolling window, 240 V):** **`100%` at `46 A`** (`10:00` continuous) and **`60%` at `60 A`** (`6:00` in any 10-minute window).
- **No Marking or Dimpling:** PrimeWeld publishes no marking or dimpling process for the CUT60 (`dimple: null`, `marking: null`, minimum `20 A`). Any `DIMPLE`, `MARKAIR`, or `MARKARGON` LightBurn layers are skipped cleanly when CUT60 is active.
- **Manual Air Regulator:** Operating range `55–75 psi` (supply must not exceed `90 psi`). ArcRunner's `CYCLE START` prompt automatically reminds you which pressure to dial in on the rear regulator and verify on the `SET AIR` display.

#### PrimeWeld CUT60 Tips & Air Pressures (`IPT60` / `PTM-60`)

| Amperage | Tip Orifice | PrimeWeld Store SKU / Kit | Air Pressure (Manual Rear Regulator) |
|---|---|---|---|
| **`20 A`** | `0.6 mm` | `CUT60 0.6 TIPS ONLY 10PACK` | `55 psi` (`3.8 bar`) |
| **`30 A`** | `0.8 mm` | `CUT60 0.8 TIPS ONLY 10PACK-2` | `55 psi` (`3.8 bar`) |
| **`40 A`** | `0.9 mm` | `CUT60 0.9 TIPS ONLY 10PACK-3` / `15PC-SHIELDED 40 AMP 0.9` | `55 psi` (`3.8 bar`) |
| **`45 A`** | `1.0 mm` | `CUT60 1.0 TIPS ONLY 10PACK-4` / `15PC-SHIELDED 50 AMP 1.0` | `60 psi` (`4.1 bar`) |
| **`50 A`** | `1.0 mm` | `CUT60 1.0 TIPS ONLY 10PACK-4` / `15PC-SHIELDED 50 AMP 1.0` | `65 psi` (`4.5 bar`) |
| **`55 A`** | `1.1 mm` | `CUT60 1.1 TIPS ONLY 10PACK-5` / `15PC-SHIELDED 60 AMP 1.1` | `70 psi` (`4.8 bar`) |
| **`60 A`** | `1.1 mm` | `CUT60 1.1 TIPS ONLY 10PACK-5` / `15PC-SHIELDED 60 AMP 1.1` | `75 psi` (`5.2 bar`) |

*Shared consumables across all five CUT60 tip sets: Electrode `CUT60-10-PC-ELECTRODES`, Swirl `DIFFUSER KIT/2PC`, Gray retaining cup `cut60 Gray cups 5 pc`.*

#### PrimeWeld CUT60 Cut Chart (Metric + Imperial — GEN4 Manual p. 35)
Cut height is **`1.5 mm` (`0.06 in`)** for every row across all three metals (30 entries in `primeweld_cut60_material.cfg`; Aluminum rows carry the `[DRAIN WATER!]` prefix).

| Amps | Air (psi) | Thickness (Metric / Imperial) | Mild Steel (mm/min / IPM) | Stainless (mm/min / IPM) | Aluminum (mm/min / IPM) |
|---|---|---|---|---|---|
| `20 A` | `55` | `0.5 mm` / `26 GA` | `6000` / `236.2` | `4800` / `189.0` | `6900` / `271.7` |
| `30 A` | `55` | `1.6 mm` / `16 GA` | `2800` / `110.2` | `2240` / `88.2` | `3220` / `126.8` |
| `40 A` | `55` | `3.4 mm` / `10 GA` | `2200` / `86.6` | `1760` / `69.3` | `2530` / `99.6` |
| `45 A` | `60` | `5 mm` / `3/16"` | `1600` / `63.0` | `1280` / `50.4` | `1840` / `72.4` |
| `45 A` | `60` | `6 mm` / `1/4"` | `1200` / `47.2` | `960` / `37.8` | `1380` / `54.3` |
| `50 A` | `65` | `8 mm` / `1/3"` | `1100` / `43.3` | `880` / `34.7` | `1265` / `49.8` |
| `55 A` | `70` | `10 mm` / `2/5"` | `1000` / `39.4` | `800` / `31.5` | `1150` / `45.3` |
| `60 A` | `75` | `12 mm` / `1/2"` | `600` / `23.6` | `480` / `18.9` | `690` / `27.2` |
| `60 A` | `75` | `16 mm` / `5/8"` | `450` / `17.7` | `360` / `14.2` | `517.5` / `20.4` |
| `60 A` | `75` | `20 mm` / `3/4"` | `300` / `11.8` | `240` / `9.5` | `345` / `13.6` |

> **Estimated Fields in `primeweld_cut60_material.cfg` (Tune Before Production):** The PrimeWeld GEN4 manual publishes `CUT_SPEED`, `CUT_AMPS`, and `CUT_HEIGHT` (`1.5 mm`), but does **not** publish kerf width, pierce height, pierce delay, or arc voltage. Those four fields in `primeweld_cut60_material.cfg` are starting estimates: **`KERF_WIDTH = 1.1 mm`**, **`PIERCE_HEIGHT = 3.7 mm`**, **`PIERCE_DELAY`** (`0.3 s` up to `1.6 mm`, then `+0.1 s/mm` capped at `1.5 s`), and **`CUT_VOLTS = 100 V`**. Run test cuts (and use QtPlasmaC Auto Volts) to dial in real values for your torch and stock.

#### PrimeWeld CUT60 Hardware Caveats & 7-Pin CNC Connector (GEN4 Manual p. 34)

| Rear CNC Pin | Function | ArcRunner Wiring Note |
|---|---|---|
| **`1, 2`** | `START / STOP` (dry contact) | Close contact to fire torch — drive from existing torch-start relay **`K1`** (same role as 45XP CPC pins 3–4). |
| **`6 (+)` / `4 (-)`** | **`1/50` divided arc voltage** | Matches the `50:1` THCAD-10 setup (`100 V` arc → `2.0 V`; `339 V` OCV → `6.8 V`, safely inside THCAD-10 `0–10 V` range). |
| **`3 (+)` / `4 (-)`** | Raw undivided arc voltage (`1:1`) | **DO NOT** connect directly to the THCAD-10 (`10 V` full scale). |
| **`5 (+)` / `7 (-)`** | Raw arc voltage via `150 kΩ` each | **DO NOT** connect to the THCAD-10: `300 kΩ` series + THCAD-10's `100 kΩ` input is a **`4:1`** divider (~25 V at a `100 V` arc and ~85 V at `339 V` OCV, far above the `10 V` full-scale range). Use pins `6/4` instead. |

> **WARNING — CUT60 Hardware Caveats Before Wiring:**
> 1. **No Arc OK Output:** Unlike the Powermax 45XP, the PrimeWeld CUT60 has **no Arc OK relay/contact**. In QtPlasmaC, **Mode 0** derives Arc OK from arc voltage, while **Mode 1** requires an external Arc OK input. Before cutting with a CUT60, either **switch QtPlasmaC to Mode 0**, or **add a reed-relay Arc OK on the work lead** (3 turns of the work lead wrapped around a non-conductive tube holding a reed relay) and **keep Mode 1**.
> 2. **Verify Divided Voltage Before Relying on THC:** Earlier CUT60 units had community reports of divided-voltage EMI spikes; GEN4 units with the CNC port at the top right of the rear panel are generally clean. Measure DC voltage across pins `6 (+)` and `4 (-)` during a test cut (roughly `1.76–2.08 V` for a typical `90–110 V` arc) before enabling THC.

---

## 6. Consumable Wear Inspection, QtPlasmaC Statistics & Cut Quality Troubleshooting

### 6.1 Hypertherm Powermax 45XP Consumable Wear & Replacement Limits
Extracted directly from the **Powermax 45XP Operator Manual (809240, Section 11, pp. 165–166)**. The best real-world indicator of consumable wear is deteriorating cut-edge quality (sudden increase in bevel, heavy dross, or lost arcs); when cut quality drops, inspect the torch stack against these exact limits:

| Consumable Part | What to Inspect | Replacement Limit / Action |
|---|---|---|
| **Electrode** (`220842`) | Center hafnium insert surface & pit depth | Replace if severely worn or **pit depth exceeds `1.0 mm` (`0.04 in`)** *(Hypertherm gauge `004630`)*. **Always replace Electrode & Nozzle together.** |
| **Nozzle** (`220941` 45A / `220930` FineCut) | Center orifice roundness & interior edge | Replace immediately if the center hole is **no longer round** (oblong/keyholed or nicked). **Always replace Nozzle & Electrode together.** |
| **Shield** (`220817` / `220948`) & **Deflector** (`220955`) | Center hole roundness & nozzle-to-shield gap | Remove and clean any accumulated slag/debris from the gap. Replace if the center hole is out-of-round or edges are damaged. |
| **Swirl Ring** (`220857` 45A / `220947` FineCut) | Interior surface, gas holes, inner O-ring & overall length | Replace if interior is worn, gas holes are blocked, inner O-ring is cracked, or **overall length is less than `30.5 mm` (`1.2 in`)**. **Do NOT apply grease or lubricant to the swirl ring O-ring!** |
| **Torch O-Ring** | Cracks, wear, or dryness | If dry, apply a **thin film of silicone lubricant** to the O-ring and threads (shiny, no excess buildup). Replace if cracked or worn. |

### 6.2 Tracking Consumable Life in QtPlasmaC (`STATISTICS` Tab, Per-Set Wear & Tip-Change Prompts)
- **Built-In Running Counters:** On the **`STATISTICS`** tab, QtPlasmaC maintains persistent totals for **Pierce Count**, **Torch-On Time**, **Cut Time**, and **Cut Length**, alongside Probe Time and Program Run Time.
- **Per-Set Wear Tracking (`tip_change.py`):** ArcRunner tracks **torch-on time, pierce count, cut time, and cut length separately for the latest tip of each consumable set** defined in the active machine profile (e.g., Powermax 45XP: `Standard 45A`, `FineCut`, `Marking / Dimpling`; PrimeWeld CUT60: `0.6`, `0.8`, `0.9`, `1.0`, `1.1 mm` tips), saved per machine in `[ARCRUNNER_TIP]`. You can swap between sets (such as Marking and Standard 45A) without losing wear history on either tip. Totals for a set reset **only** when you choose **`NEW TIP (RESET TOTALS)`**, and mid-job resets keep a baseline so only usage after the reset counts toward the new tip.
- **Status-Bar `TIP` Readout & Wear Warnings:** The bottom-right status bar shows **`TIP: <set> <used>/<limit>`**, naming the currently installed consumable set and its wear (for example **`TIP: Marking / Dimpling 0:12/3:00`**; default limit `3:00` torch hours; optional pierce limit). It shows **`TIP: not set`** until a set is recorded, and updates as soon as the installed set changes or its wear is reset. To see which tip is in the machine, read this readout. It stays phosphor green under the limit and turns **amber** once exceeded, and adds a wear warning inside the `CYCLE START` and `TIP CHANGE` dialogs.

![Status Bar TIP Readout Naming the Installed Set, Turned Amber Once That Set Exceeds Its 3:00 Torch-Hour Limit](cp68-tip-name/status_bar_tip_name_amber_crop.png)

- **Three Automatic Operator Prompts (`tip_change.py`):**
  1. **`CYCLE START` Job Setup & Consumable Check:** Before starting a live job from idle, ArcRunner inspects the loaded program and active material and displays the required **Phase**, **Consumable Set with part numbers/SKUs**, **Cutter Mode**, **Amps**, **Gas**, and (for manual-regulator cutters like the PrimeWeld CUT60) **Air Pressure** reminder, together with the currently installed tip status and saved wear totals. A large line at the top, such as **`SET POWERMAX 45XP TO 45 A`**, reminds you of the **Cut Amps** to set on the active plasma cutter for the material the job's first cut uses (or **`CHECK AMPERAGE FOR THIS MATERIAL`** if that value is unknown or `0`). Choose:
     - **`NEW TIP (RESET TOTALS)`** — asks which consumable set you installed and resets that set's wear counters to zero.
     - **`SWAPPED TIP (KEEP TOTALS)`** — asks which previously used consumable set you swapped in and keeps its saved wear totals.
     - **`SAME TIP (KEEP TOTALS)`** *(default focus)* — keeps the currently installed tip and its totals.
     - **`CANCEL`** — does not start the job.
     If the installed tip does not match the job's required set, a **`WRONG TIP WARNING`** dialog pops up asking **`START ANYWAY`** or **`CANCEL`** (default **`CANCEL`**). This prompt is skipped on **dry runs** (`TORCH ON ENABLE` off), **run-from-line**, and **`CYCLE RESUME`**.
  2. **After `CHANGE TIP` Returns:** **`CHANGE TIP`** (amber motion button) works whenever the machine is on, homed and stationary, and moves at the current jog speed.
     - **Idle:** lifts to safe Z and moves to machine `X 100`, `Y 100 mm` (`3.94 in`) with no automatic return. When the torch arrives, a **`TORCH PARKED FOR TIP CHANGE`** panel appears over the preview (see the idle figure below). It shows the next phase, the consumable set to install, part numbers and the amperage, and says: **`Swap the tip, then pick the tip you installed and press NEW TIP or SAME TIP.`** The torch stays there; you can jog it if needed. The panel does not block jogging.
       1. Swap the tip.
       2. Check which consumable set button is selected. The set recommended for the loaded job is already selected; if no recommendation can be worked out, the set installed now is selected. Tap a different set if you installed another one.
       3. Press **`NEW TIP (RESET TOTALS)`** if you fitted a brand-new tip, or **`SAME TIP (KEEP TOTALS)`** if you refitted the same tip. **`KEEP PREVIOUS TIP RECORD`** (on the left) closes the panel and leaves the tip record as it was.
       4. The panel closes and the status bar says, for example, **`Tip recorded: Standard 45A (new tip, totals reset). Move the torch back with the jog controls or GOTO HOME.`** Move the torch back yourself.
       5. At the next **`CYCLE START`**, if the tip was recorded here and it matches the job's required set, the **“Was the tip changed or swapped before this job?”** question is skipped and the job starts. If the recorded tip does not match the job, or you pressed `KEEP PREVIOUS TIP RECORD`, `CYCLE START` asks as usual.
     - **Paused mid-job (main-screen `CHANGE TIP`):** the torch parks at `X 100`, `Y 100 mm`, and an instruction panel appears over the preview (see the figure below). It shows the next phase and the consumable set to install, with part numbers and the amperage to set, and lists the steps: swap the tip, press the amber `CHANGE TIP` button to return the torch, pick the installed tip, then press `CYCLE RESUME` to carry on. The panel closes by itself when the torch is back. The same message is repeated in the status bar.
     - **When the torch returns**—via `CHANGE TIP` again, `CYCLE RESUME`, or `CYCLE STOP`—the per-set **`TIP CHANGE`** dialog opens. Its header says which phase is next and which set to install (for example **`NEXT: CUTTING. INSTALL: Standard 45A`**), with part numbers and the amperage. The recommended set is already selected and marked with an amber border, so you only need to check the tip and press **`NEW TIP (RESET TOTALS)`** if you fitted a brand-new tip, or **`SAME TIP (KEEP TOTALS)`** if you refitted the same tip. **`CANCEL`** leaves the tip record unchanged. If you returned with `CYCLE RESUME`, the job stays paused until you answer so the torch cannot fire first.
  3. **Phase-Transition Pause (`DIMPLE` / `MARKAIR` / `MARKARGON` / `CUT`):** When a multi-phase job pauses at `M0` between phases that differ in consumable set, cutter mode, gas, or amperage, ArcRunner opens an on-top, centered modal setup dialog with **zero automatic motion**, showing the upcoming phase's plasma amperage banner (for example **`SET POWERMAX 45XP TO 10 A`** or **`SET POWERMAX 45XP TO 45 A`**), consumable set, mode and gas. **Every button that moves the machine is amber and explicitly says so:**
     - **`CHANGE TIP (MOVES TORCH TO X100 Y100)`** *(amber; shown only when the consumable set changes, omitted when only gas or amps change)* — parks the torch for a tip swap.
     - **`TIP ALREADY CHANGED`** *(green; shown when consumable set changes)* — records the new/swapped tip without moving the torch.
     - **`CONTINUE TO <PHASE> (MOVES MACHINE / RESUMES)`** *(amber)* — resumes the program into the next phase.
     - **`STAY PAUSED`** *(green, safe default)* — closes the dialog and leaves the machine paused.

     **Tip change at a phase pause — step by step (the same window stays open the whole time):**
     1. In the phase-transition window, press the amber **`CHANGE TIP (MOVES TORCH TO X100 Y100)`**. The torch moves to the tip-change position at the current jog speed.
     2. The window stays open, moves to the left over the preview so the jog buttons and the main-screen `CHANGE TIP` button stay reachable, and stops blocking the rest of the screen. An amber status line says **`TORCH PARKED: swap tip, then press RETURN TORCH`**, and the `CHANGE TIP` button becomes the amber **`RETURN TORCH (MOVES TORCH BACK)`**. `CONTINUE` is disabled while the torch is away.
     3. Swap the tip. You can jog the torch if needed.
     4. Press **`RETURN TORCH`** in the window, or the amber **`CHANGE TIP`** button on the main screen. Either one brings the torch back, and the window follows along whichever you use.
     5. When the torch is back, the same window asks you to confirm the installed tip. It keeps showing **`NEXT: <PHASE>. INSTALL: <set>`** with part numbers and the amperage. The recommended set is already selected (green border). Press **`NEW TIP (RESET TOTALS)`** for a brand-new tip or **`SAME TIP (KEEP TOTALS)`** for the same tip. **`KEEP PREVIOUS TIP RECORD`** leaves the record as it was.
     6. The window returns to the phase setup view and says **`Tip recorded … press CONTINUE TO <PHASE>`**. Check the setup, then press the amber **`CONTINUE TO <PHASE> (MOVES MACHINE / RESUMES)`**, or **`STAY PAUSED`** to keep the machine paused.

     If you close the phase-transition window with **`STAY PAUSED`** while the torch is still parked, the instruction panel described in item 2 appears instead, so the next step is still shown.


![CYCLE START Job Setup Prompt (PrimeWeld CUT60) Showing Recommended Tip SKU, Mode, Amps, Air Pressure Reminder, Saved Totals, and NEW / SWAPPED / SAME TIP Choices](v24-work/crops/cut60_cycle_start_dialog.png)

![Per-Set TIP CHANGE Prompt After Returning from CHANGE TIP — NEXT / INSTALL Header, Recommended Set Preselected with a Green Border, Saved Wear Totals per Consumable Set](cp63-parked-panel/tip_change_dialog_recommended.png)

![Phase-Transition Pause Dialog (Argon Marking to Cutting) — Zero Automatic Motion; Amber Buttons Are the Ones That Move the Machine](marking/screenshots/prompt_switch_to_cutting.png)

![Idle CHANGE TIP Tip Picker — TORCH PARKED FOR TIP CHANGE, Recommended Set Preselected, KEEP PREVIOUS TIP RECORD on the Left, NEW TIP / SAME TIP on the Right; Shown over the Preview so the Jog Buttons Stay Reachable](cp67-idle-tip-picker/idle_tip_picker_on_main.png)

![Parked Tip-Change Instruction Panel (Paused CHANGE TIP from the Main Screen) — Next Phase, Consumable Set to Install, Part Numbers, Amperage, and the Steps to Follow; Shown over the Preview so the Jog Buttons and CHANGE TIP Stay Reachable](cp63-parked-panel/parked_panel_paused_on_main.png)

![Phase-Transition Window While the Torch Is Parked — Amber Status Line, RETURN TORCH Button, CONTINUE Disabled; Window Moved Left so the Jog Buttons Stay Reachable](cp63-parked-panel/transition_2_parked_on_main.png)

![Phase-Transition Window After the Torch Returns — NEXT / INSTALL Information, Recommended Set Preselected, NEW TIP / SAME TIP](cp63-parked-panel/transition_4_record_tip.png)

### 6.3 Cut Quality Troubleshooting & Quick Reference

| Symptom | Likely Cause | Fix |
|---|---|---|
| **Hard, thin bottom dross** (hard to chip off) | Cutting **too fast** or torch **too high** | Reduce feed rate by `10–15%`, or lower THC Target Voltage by `2–4 V` |
| **Heavy, bubbly bottom dross** (easy to knock off) | Cutting **too slow** | Increase feed rate by `10–15%` |
| **Top spatter / rounded top edge** | Torch **too high** or worn nozzle | Lower THC Target Voltage by `3–5 V`, verify Float Switch Travel, inspect nozzle |
| **Torch dives into plate on corners or small holes** | Velocity Anti-Dive (VAD) threshold too low | Keep QtPlasmaC **VAD** at `85–90%` and **Hole Sensing** enabled |
| **Excessive bevel on one side of part** | Torch not perpendicular, wrong cut direction, or worn nozzle | Square torch to slats in X & Y; cut **CW** for outside contours, **CCW** for holes; replace nozzle |
| **Arc fires, then immediately stops ("Lost Arc OK")** | Pierce height too high, work clamp poor, or `TB6-1` wiring | Clamp work lead directly to plate; verify `3.8 mm` (`0.15"`) pierce height; check CPC Pins 12 & 14 |
| **THC oscillates up and down** | THC `P` gain too high or `Void Sense` too sensitive | Lower QtPlasmaC **THC Speed / P-Gain** slightly; confirm THCAD `W3=IN` (`F/32`) |

**THC Voltage Rule of Thumb:** Every **`1 V`** change in target arc voltage shifts torch height by roughly **`0.1–0.2 mm` (`0.004–0.008 in`)**. If you enable **Auto Volts** in QtPlasmaC, the THC samples the actual arc voltage right after pierce and locks onto it—great for compensating for consumable wear!

---

## Part II — Build, Wiring & Installation


## 7. Hardware Architecture, Jumper Audit & I/O Pin Map

Hold your physical boards next to **Appendix F (Sheets 1–3)** while auditing every jumper and screw terminal before applying power.

> **Board Orientation Rule:** On the Mesa 7I76E Rev B (held with the RJ-45 Ethernet jack at top-left, `P3` 5 V power at bottom-left, and `TB6` on the far-right edge), **Pin 1 (black square) is at the BOTTOM** of `TB1`, `TB2`, `TB3`, `TB4`, `TB5`, and `TB6`, counting `1 → 24` **UPWARD**. On `P3`, Pin 1 (`+5 V`) is at the **TOP**.

### 7.1 Mesa 7I76E Rev B Jumper Audit (`W1`–`W13`)

| Jumper | Location | Required Position | Function / Verification Note |
|---|---|---|---|
| **`W1`** | Above `TB1` (Horizontal) | **LEFT** | Connects `VIN` to `VFIELD` (single 24 V Field PSU feeds `TB1`) |
| **`W2`** | Next to RJ-45 (Vertical) | **DOWN** | IP Address Select Bit 0 (with `W3 UP` → EEPROM IP `10.10.10.10`) |
| **`W3`** ★ | Next to RJ-45 (Vertical) | **UP** ★ | **MUST MOVE:** Factory default is `DOWN` (`192.168.1.121`); `UP` selects `10.10.10.10` |
| **`W4`** | Top-Left (Vertical) | **UP** | Internal pull-ups enabled (default) |
| **`W5`** | Top-Left (Vertical) | **UP** | 5 V I/O tolerance enabled on `P1`/`P2` (default) |
| **`W6`** | Top-Left (Vertical) | **UP** | Pull-up resistor common = 5 V (default) |
| **`W7`** | Left of `P1` (Vertical) | **DOWN** | `P1` breakout power disabled (default) |
| **`W8`** | Below `TB1` (Horizontal) | **LEFT** | Normal Operate mode (not serial setup) |
| **`W9`** | Above `P3` (Vertical) | **UP (P)** | Primary EEPROM flash memory (normal operation) |
| **`W10`** | Between `TB2` & `TB3` | **RIGHT** | Encoder Index differential mode |
| **`W11`** | Between `TB2` & `TB3` | **RIGHT** | Encoder B differential mode |
| **`W12`** | Left of `P2` (Vertical) | **DOWN** | `P2` breakout power disabled (default) |
| **`W13`** ★ | Between `TB2` & `TB3` | **RIGHT** ★ | **MUST VERIFY:** Differential Encoder A for THCAD-10 `FOUT+` / `FOUT−` |

### 7.2 Mesa THCAD-10 & Powermax 45XP Voltage Divider Audit

Hold the THCAD-10 with the **"MESA THC A-D"** silkscreen right-side up at the bottom. **Before mounting, photograph or transcribe the `0 V` and `FS` calibration frequencies printed on the back sticker** (needed in Section 11.4).

| Board / Switch | Setting | Function |
|---|---|---|
| **THCAD-10 `W1`** | **UP** | Unipolar `0–10 V` input range (required for plasma arc voltage) |
| **THCAD-10 `W2`** | **OUT (Open)** | `F/1` disabled |
| **THCAD-10 `W3`** ★ | **IN (Shunt Installed)** | **`F/32` output frequency divider** (matches QtPlasmaC & 7I76E encoder) |
| **THCAD-10 `W4`, `W5`** | **OUT (Open)** | `F/64` and `F/128` disabled |
| **Powermax 45XP Divider PCB** | **`50:1`** (Switch 4 UP, 1–3 DOWN) | Factory default inside fan-side cover (`ALL DOWN = 20:1`). Scales 150 V arc → `3.0 V` into THCAD-10 (`0–10 V` range) |

### 7.3 Hypertherm Powermax 45XP 14-Pin CPC Interface Pinout

| CPC Socket | Signal | Internal / Spade Color | Electrical Spec | Connects To |
|---|---|---|---|---|
| **3 & 4** | **Torch Start** (Input) | Grn / Blk (spade) | `15 VDC` open-circuit; **dry contact closure only** | `K1` Relay NO dry contacts (`COM 11` → Pin 3, `NO 14` → Pin 4) |
| **12 & 14** | **Arc OK / Transfer** (Output) | Red / Blk (spade) | Dry contact closure on arc transfer (`120 VAC / 1 A` max) | Pin 12 → `+24 V` Busbar; Pin 14 → `7I76E TB6-1` (`IN0`) |
| **5 (−) & 6 (+)** | **Divided Arc Voltage** (Output) | Blk (−) / Wht (+) | `50:1` resistive divider (`16 V` max, non-isolated) | THCAD-10 `P2` Analog In (`5` → `−`, `6` → `+`) |
| **13** | **Chassis Ground** | Grn/Yel | Power supply chassis ground | **Leave disconnected** at THCAD `P2` (prevents ground loops) |

*(Sockets 1 and 2 are wired internally on the 45XP receptacle and are not used.)*

### 7.4 Complete Mesa 7I76E Terminal Pin Map (`P3`, `TB1`, `TB2`, `TB3`, `TB4`, `TB5`, `TB6`)

Every screw of every Mesa 7I76E terminal block is listed below, one row per screw. Rows marked <span class="spare">Spare</span> are not wired on this build — the light gray text leaves room to write in a future use with a pen on the printed manual, and the details column gives that pin's electrical rating from the Mesa 7I76E manual.

> **Wiring Diagram Cross-Reference (Appendix F):**
> - **Sheet 1** — Mesa 7I76E & THCAD-10 jumper audit and power wiring (`P3` 5 V logic, `TB1` 24 V field).
> - **Sheet 2** — `TB2` step/dir to the 4× ClearPath-SD motors and `TB3` encoder wiring to the THCAD-10.
> - **Sheet 3** — `TB6` 24 V field I/O, 24 V DIN busbars, `K_ESTOP` and `K1` relays, and the always-on 5 V crosshair laser (`TB4` and `TB5` are shown as 100% empty).

#### Power Terminals (`P3` & `TB1`) — *see Appendix F, Sheet 1*
- **`P3-1` (+5 V) & `P3-2` (GND):** Regulated **5 V Logic PSU** (also feeds THCAD-10 via `TB3-12` and the always-on **5 V Crosshair Alignment Laser** via a `0.5–1 A` inline fuse at the cabinet busbar). **Never apply 24 V to `P3` or the 5 V laser.**
- **`TB1-1..4` (`VFIELD` / `+24 V`):** Regulated **24 V Field PSU** `+24 V` busbar (jumpered across `TB1-1..4`).
- **`TB1-5..8` (`FIELD GND` / `0 V`):** 24 V Field PSU `0 V` busbar.
- **ClearPath 75 V Motor PSU:** Wired directly to each ClearPath-SD 4-pin power plug (14–16 AWG); keep 75 V 0 V completely separate from 5 V and 24 V grounds.

#### Motion Step/Dir — `TB2` (All 4 Axes; Leave `GND` & `+5VP` Screws Empty) — *see Appendix F, Sheet 2*

| 7I76E Channel | Axis | `TB2` Screws (`S−`, `S+`, `D−`, `D+`) | ClearPath 8-Pin Molex (Step = Input B, Dir = Input A) |
|---|---|---|---|
| **CH 0 (`STEP0/DIR0`)** | **X** (Gantry Carriage) | `TB2-2, 3, 4, 5` | `S+` Pin 2 Blk, `S−` Pin 6 Yel, `D+` Pin 3 Wht, `D−` Pin 7 Brn |
| **CH 1 (`STEP1/DIR1`)** | **Y1** (Left Gantry Master) | `TB2-8, 9, 10, 11` | `S+` Pin 2 Blk, `S−` Pin 6 Yel, `D+` Pin 3 Wht, `D−` Pin 7 Brn |
| **CH 2 (`STEP2/DIR2`)** | **Y2** (Right Gantry Slave) | `TB2-14, 15, 16, 17` | `S+` Pin 2 Blk, `S−` Pin 6 Yel, `D+` Pin 3 Wht, `D−` Pin 7 Brn |
| **CH 3 (`STEP3/DIR3`)** | **Z** (Torch Lifter) | `TB2-20, 21, 22, 23` | `S+` Pin 2 Blk, `S−` Pin 6 Yel, `D+` Pin 3 Wht, `D−` Pin 7 Brn |

> **Shielded Cat7 Axis Cabling — Telco Standard Pair Mapping (Custom Cables):**
> If your gantry runs **shielded Cat7** instead of Teknic's factory colored control pigtails, use the standard telco pair order (`Blue / Orange / Green / Brown`) which maps 1-to-1 to the 8-pin Molex connector (`Pins 1–4 = +`, `Pins 5–8 = −`):
> - **Pair 1 (`Blue / White-Blue`):** Molex Pins **1 & 5** (`HLFB+` / `HLFB−`)
> - **Pair 2 (`Orange / White-Orange`):** Molex Pins **2 & 6** (`STEP+` / `STEP−`)
> - **Pair 3 (`Green / White-Green`):** Molex Pins **3 & 7** (`DIR+` / `DIR−`)
> - **Pair 4 (`Brown / White-Brown`):** Molex Pins **4 & 8** (`Enable+` / `Enable−`)
> - **Shield & Flex Rules:** Land the cable drain/shield on **cabinet earth ground at the cabinet end ONLY** (leave floating at the motor end). Run a 30-second continuity beep at one motor's 8-pin Molex plug before landing wires on `TB2`/`TB6`, and confirm **stranded** Cat7 is used in moving drag chains (solid-core Cat7 work-hardens and fractures under flex).

**`TB2` Screw-by-Screw Pin List** (spare `GND` / `+5VP` screws are write-in rows) — *see Appendix F, Sheet 2*:

| `TB2` Screw | 7I76E Signal | Signal / Function | Wiring / Electrical Details |
|---|---|---|---|
| `TB2-1` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground.</span> |
| **`TB2-2`** | `STEP0−` | **X Step −** | X (Gantry Carriage) ClearPath `S−` Pin 6 Yellow — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-3`** | `STEP0+` | **X Step +** | X (Gantry Carriage) ClearPath `S+` Pin 2 Black — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-4`** | `DIR0−` | **X Dir −** | X (Gantry Carriage) ClearPath `D−` Pin 7 Brown — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-5`** | `DIR0+` | **X Dir +** | X (Gantry Carriage) ClearPath `D+` Pin 3 White — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB2-6` | `+5VP` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. PTC-protected `+5 V` output for field wiring.</span> |
| `TB2-7` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground.</span> |
| **`TB2-8`** | `STEP1−` | **Y1 Step −** | Y1 (Left Gantry Master) ClearPath `S−` Pin 6 Yellow — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-9`** | `STEP1+` | **Y1 Step +** | Y1 (Left Gantry Master) ClearPath `S+` Pin 2 Black — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-10`** | `DIR1−` | **Y1 Dir −** | Y1 (Left Gantry Master) ClearPath `D−` Pin 7 Brown — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-11`** | `DIR1+` | **Y1 Dir +** | Y1 (Left Gantry Master) ClearPath `D+` Pin 3 White — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB2-12` | `+5VP` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. PTC-protected `+5 V` output for field wiring.</span> |
| `TB2-13` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground.</span> |
| **`TB2-14`** | `STEP2−` | **Y2 Step −** | Y2 (Right Gantry Slave) ClearPath `S−` Pin 6 Yellow — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-15`** | `STEP2+` | **Y2 Step +** | Y2 (Right Gantry Slave) ClearPath `S+` Pin 2 Black — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-16`** | `DIR2−` | **Y2 Dir −** | Y2 (Right Gantry Slave) ClearPath `D−` Pin 7 Brown — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-17`** | `DIR2+` | **Y2 Dir +** | Y2 (Right Gantry Slave) ClearPath `D+` Pin 3 White — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB2-18` | `+5VP` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. PTC-protected `+5 V` output for field wiring.</span> |
| `TB2-19` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground.</span> |
| **`TB2-20`** | `STEP3−` | **Z Step −** | Z (Torch Lifter) ClearPath `S−` Pin 6 Yellow — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-21`** | `STEP3+` | **Z Step +** | Z (Torch Lifter) ClearPath `S+` Pin 2 Black — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-22`** | `DIR3−` | **Z Dir −** | Z (Torch Lifter) ClearPath `D−` Pin 7 Brown — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| **`TB2-23`** | `DIR3+` | **Z Dir +** | Z (Torch Lifter) ClearPath `D+` Pin 3 White — 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB2-24` | `+5VP` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. PTC-protected `+5 V` output for field wiring.</span> |

#### Encoder / THC — `TB3` (Only 4 Screws Used; Leave All Other 20 Screws Empty) — *see Appendix F, Sheet 2*

| `TB3` Screw | 7I76E Signal | Signal / Function | Wiring / Electrical Details |
|---|---|---|---|
| `TB3-1` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground.</span> |
| `TB3-2` | `STEP4−` | **Optional / Reserved (Future A-Axis Rotary Pipe Cutter)** | *Optional / Reserved (Appendix B):* future 5th motor — rotary A-axis pipe cutter (`STEPGEN4`). Unused spare until the rotary attachment is added. 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB3-3` | `STEP4+` | **Optional / Reserved (Future A-Axis Rotary Pipe Cutter)** | *Optional / Reserved (Appendix B):* future 5th motor — rotary A-axis pipe cutter (`STEPGEN4`). Unused spare until the rotary attachment is added. 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB3-4` | `DIR4−` | **Optional / Reserved (Future A-Axis Rotary Pipe Cutter)** | *Optional / Reserved (Appendix B):* future 5th motor — rotary A-axis pipe cutter (`STEPGEN4`). Unused spare until the rotary attachment is added. 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB3-5` | `DIR4+` | **Optional / Reserved (Future A-Axis Rotary Pipe Cutter)** | *Optional / Reserved (Appendix B):* future 5th motor — rotary A-axis pipe cutter (`STEPGEN4`). Unused spare until the rotary attachment is added. 5 V differential step/dir output (RS-422-compatible, `24 mA` drive). |
| `TB3-6` | `+5VP` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. PTC-protected `+5 V` output for field wiring.</span> |
| **`TB3-7`** | `ENCA+` | **THCAD-10 Frequency +** | THCAD-10 `P1-2` (`FOUT+`) — encoder A input (`W13` RIGHT = differential) |
| **`TB3-8`** | `ENCA−` | **THCAD-10 Frequency −** | THCAD-10 `P1-3` (`FOUT−`) — encoder A input |
| **`TB3-9`** | `GND` | **THCAD-10 GND** | THCAD-10 `P1-1` (`GND`) |
| `TB3-10` | `ENCB+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Encoder B input (TTL or differential; differential common-mode `−7` to `+12 V`).</span> |
| `TB3-11` | `ENCB−` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Encoder B input (TTL or differential; differential common-mode `−7` to `+12 V`).</span> |
| **`TB3-12`** | `+5VP` | **THCAD-10 +5 V** | THCAD-10 `P1-6` (`+5V`) — PTC-protected `+5 V` output for field wiring. |
| `TB3-13` | `IDX+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Encoder index input (TTL or differential; differential common-mode `−7` to `+12 V`).</span> |
| `TB3-14` | `IDX−` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Encoder index input (TTL or differential; differential common-mode `−7` to `+12 V`).</span> |
| `TB3-15` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground.</span> |
| `TB3-16` | `RS-422 RX+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. RS-422 serial expansion port for Mesa sserial daughtercards (`RX+`, up to `10 Mbit/s`).</span> |
| `TB3-17` | `RS-422 RX−` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. RS-422 serial expansion port for Mesa sserial daughtercards (`RX−`, up to `10 Mbit/s`).</span> |
| `TB3-18` | `RS-422 TX+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. RS-422 serial expansion port for Mesa sserial daughtercards (`TX+`, up to `10 Mbit/s`).</span> |
| `TB3-19` | `RS-422 TX−` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. RS-422 serial expansion port for Mesa sserial daughtercards (`TX−`, up to `10 Mbit/s`).</span> |
| `TB3-20` | `+5VP` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. PTC-protected `+5 V` output for field wiring.</span> |
| `TB3-21` | `UNREG+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Alternate unregulated logic power input, `+8` to `+36 VDC` (not used — 5 V logic is fed at `P3`).</span> |
| `TB3-22` | `UNREG+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Alternate unregulated logic power input, `+8` to `+36 VDC` (not used — 5 V logic is fed at `P3`).</span> |
| `TB3-23` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground. Logic power input common.</span> |
| `TB3-24` | `GND` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 5 V logic ground. Logic power input common.</span> |

#### Spindle Interface — `TB4` (8 Screws; 100% Empty on This Build) — *see Appendix F, Sheet 3*

| `TB4` Screw | 7I76E Signal | Signal / Function | Electrical Details |
|---|---|---|---|
| `TB4-1` | `SPINDLE−` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Isolated analog spindle reference; supply `5–15 VDC` between `SPINDLE+` and `SPINDLE−`.</span> |
| `TB4-2` | `SPINDLE OUT` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Isolated analog spindle-speed output (wiper), swings between `SPINDLE−` and `SPINDLE+`.</span> |
| `TB4-3` | `SPINDLE+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Isolated analog spindle reference; supply `5–15 VDC` between `SPINDLE+` and `SPINDLE−`.</span> |
| `TB4-4` | `NC` | <span class="spare">Spare</span> | <span class="spare-spec">No connection (not connected internally).</span> |
| `TB4-5` | `SPINDLE ENA−` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Isolated optocoupler spindle enable output, `50 mA` max at `0–100 VDC`.</span> |
| `TB4-6` | `SPINDLE ENA+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Isolated optocoupler spindle enable output, `50 mA` max at `0–100 VDC`.</span> |
| `TB4-7` | `SPINDLE DIR−` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Isolated optocoupler spindle direction output, `50 mA` max at `0–100 VDC`.</span> |
| `TB4-8` | `SPINDLE DIR+` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. Isolated optocoupler spindle direction output, `50 mA` max at `0–100 VDC`.</span> |

#### Extra 24 V Field I/O — `TB5` (Inputs `IN16`–`IN31`, Outputs `OUT8`–`OUT15`; 100% Empty on This Build) — *see Appendix F, Sheet 3*

| `TB5` Screw | 7I76E Pin | Signal / Function | Electrical Details |
|---|---|---|---|
| `TB5-1` | `IN16` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`). In process-data mode 2, `IN16`–`IN19` can serve as 2 MPG encoder inputs (threshold fixed at `2.5 V` for 5 V encoders).</span> |
| `TB5-2` | `IN17` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`). In process-data mode 2, `IN16`–`IN19` can serve as 2 MPG encoder inputs (threshold fixed at `2.5 V` for 5 V encoders).</span> |
| `TB5-3` | `IN18` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`). In process-data mode 2, `IN16`–`IN19` can serve as 2 MPG encoder inputs (threshold fixed at `2.5 V` for 5 V encoders).</span> |
| `TB5-4` | `IN19` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`). In process-data mode 2, `IN16`–`IN19` can serve as 2 MPG encoder inputs (threshold fixed at `2.5 V` for 5 V encoders).</span> |
| `TB5-5` | `IN20` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-6` | `IN21` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-7` | `IN22` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-8` | `IN23` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-9` | `IN24` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-10` | `IN25` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-11` | `IN26` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-12` | `IN27` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-13` | `IN28` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-14` | `IN29` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-15` | `IN30` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-16` | `IN31` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB5-17` | `OUT8` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |
| `TB5-18` | `OUT9` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |
| `TB5-19` | `OUT10` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |
| `TB5-20` | `OUT11` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |
| `TB5-21` | `OUT12` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |
| `TB5-22` | `OUT13` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |
| `TB5-23` | `OUT14` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |
| `TB5-24` | `OUT15` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |

#### 24 V Field I/O — `TB6` (Inputs `IN0`–`IN15` Bottom, Outputs `OUT0`–`OUT7` Top) — *see Appendix F, Sheet 3*

| `TB6` Screw | 7I76E Pin | Signal / Function | Physical Wiring & Logic |
|---|---|---|---|
| **`TB6-1`** | `IN0` | **Arc OK (Transfer)** | CPC Pin 14 (CPC Pin 12 tied to `+24 V` Busbar) — `HIGH = Arc Transferred` |
| **`TB6-2`** | `IN1` | **Z Float Switch** | Torch breakaway/float microswitch (fed from `+24 V`) — triggers ohmic-free material probe |
| **`TB6-3`** | `IN2` | **Crash Switch #1** | 24 V PNP inductive/breakaway crash sensor (direct to `TB6-3`, no relay) |
| **`TB6-4`** | `IN3` | **Crash Switch #2** | 24 V PNP inductive/breakaway crash sensor (direct to `TB6-4`, no relay) |
| **`TB6-5`** | `IN4` | **E-Stop Status** | `K_ESTOP` Contact 3 (`31←+24V`, `34→TB6-5`) — `HIGH = Safe/Run`, `0 V = Tripped` |
| **`TB6-6`** | `IN5` | **X Axis HLFB** | X ClearPath Pin 5 Red (`HLFB−`); Pin 1 Grn (`HLFB+`) → `+24 V` Busbar |
| **`TB6-7`** | `IN6` | **Y1 Axis HLFB** | Y1 ClearPath Pin 5 Red (`HLFB−`); Pin 1 Grn (`HLFB+`) → `+24 V` Busbar |
| **`TB6-8`** | `IN7` | **Y2 Axis HLFB** | Y2 ClearPath Pin 5 Red (`HLFB−`); Pin 1 Grn (`HLFB+`) → `+24 V` Busbar |
| **`TB6-9`** | `IN8` | **Z Axis HLFB** | Z ClearPath Pin 5 Red (`HLFB−`); Pin 1 Grn (`HLFB+`) → `+24 V` Busbar |
| **`TB6-10`** | `IN9` | **Optional: Water-Table Max Float** | *Optional (Appendix D):* 24 V max-level float switch in the side sight-glass tube — hard overflow cutoff for the `OUT4` fill valve. Otherwise spare. (Diagram Sheet 3 also lists `IN9` as a possible future ohmic probe sense.) 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage). |
| **`TB6-11`** | `IN10` | **Optional: Water-Table Low Float** | *Optional (Appendix D):* low-level float switch in the same sight-glass tube to stop auto-drain just below the slats. Otherwise spare. (Diagram Sheet 3 lists `TB6-11`–`TB6-16` as possible future physical Cycle Start / Pause / MPG buttons.) 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage). |
| `TB6-12` | `IN11` | **Optional / Reserved (Future A-Axis Rotary Pipe Cutter)** | *Optional / Reserved (Appendix B):* future A-axis ClearPath `HLFB` (or rotary home sensor). Unused spare until the rotary attachment is added. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage). |
| `TB6-13` | `IN12` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB6-14` | `IN13` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB6-15` | `IN14` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| `TB6-16` | `IN15` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sinking field input (field supply `5–32 V`; reads `HIGH` at ~60% of field voltage).</span> |
| **`TB6-17`** | `OUT0` | **Torch Start (`K1`)** | `TB6-17` → `K_ESTOP` Contact 2 (`21→24`) → `K1` Coil `A1` (`A2→0 V`, `1N4004` diode) |
| **`TB6-18`** | `OUT1` | **Z ClearPath Enable** | `TB6-18` → **Z** ClearPath Pin 4 (`ENA+`); driven by `clearpath_rehome.hal` (`50 ms` low pulse re-arms Z homing on demand) |
| **`TB6-19`** | `OUT2` | **X ClearPath Enable** | `TB6-19` → **X** ClearPath Pin 4 (`ENA+`); driven by `clearpath_rehome.hal` (`50 ms` low pulse re-arms X homing on demand) |
| **`TB6-20`** | `OUT3` | **Y1+Y2 Tandem Enable** | `TB6-20` → **both Y1 & Y2** ClearPath Pin 4 (`ENA+`) tied together; driven by `clearpath_rehome.hal` (`50 ms` low pulse re-arms tandem Y homing) |
| **`TB6-21`** | `OUT4` | **Optional: Water Up** | *Optional (Appendix D):* `WATER UP` solenoid valve — pressurizes the sub-tank to raise the water. Otherwise spare. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip. |
| **`TB6-22`** | `OUT5` | **Optional: Water Down** | *Optional (Appendix D):* `WATER DOWN` vent solenoid valve — lowers/drains the water (also used by `AUTO DRAIN`). Otherwise spare. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip. |
| `TB6-23` | `OUT6` | **Optional / Reserved (Future A-Axis Rotary Pipe Cutter)** | *Optional / Reserved (Appendix B):* future A-axis ClearPath `Enable+`; its `Enable−` returns through `K_ESTOP`, matching Z/X/Y1+Y2. Unused spare until the rotary attachment is added. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip. |
| `TB6-24` | `OUT7` | <span class="spare">Spare</span> | <span class="spare-spec">Leave empty. 24 V sourcing (high-side) field output, `350 mA` max per output (`60 mA` for inductive loads without a flyback diode); `1.4 A` max per 8-output driver chip.</span> |

*Electrical notes (Mesa 7I76E manual):* `TB6-1`–`TB6-4` (`IN0`–`IN3`) can also be read as `0–36.3 V` analog inputs (8-bit) in process-data modes 1 & 2, but on this build they are used as plain 24 V digital inputs. All `TB6`/`TB5` inputs are 24 V sinking inputs, and all outputs are 24 V sourcing outputs.

*(All 4 ClearPath Pin 8 `Enable−` wires tie together and return to `24 V 0 V` through **`K_ESTOP` Contact 1 (`11←24V 0V`, `14→All 4× ENA−`)**, so pressing E-Stop instantaneously kills all four motors in hardware! The 5 V crosshair alignment laser runs always-on from the 5 V Logic PSU via a `0.5–1 A` inline fuse—NOT from `TB6`.)*

---

## 8. Teknic ClearPath-SD Firmware, Configuration & Auto-Tune

Teknic's **ClearPath MSP** software (`Teknic_ClearPath_MSP_v2.0.145.zip`, already saved in `Plasma-Board/Firmware/LinuxCNC/`) runs on **Windows x86/x64** (either a Windows laptop plugged into each motor's micro-USB port, or a Windows VM on Linux with USB passthrough for VID:PID **`2890:0201`**).

> **CRITICAL ORDER OF OPERATIONS:** Always flash motor firmware **BEFORE** configuring settings or running Auto-Tune. Updating ClearPath firmware invalidates previously saved `.mtr` configuration files.

### Step-by-Step ClearPath-SD Setup (Repeat for X, Y1, Y2, and Z)

1. **Firmware Check & Update:**
   - Power the 75 V DC motor supply (with E-Stop pressed or Enable disconnected so motors cannot move unexpectedly) and plug the USB cable into one ClearPath-SD motor.
   - Launch **ClearPath MSP**, press **`Ctrl+G`** to inspect the motor's current firmware version.
   - Go to **`File → Firmware Update`** and flash the latest bundled firmware if newer than what is on the motor.
2. **Operating Mode & Input Resolution:**
   - Select **Step and Direction** mode.
   - Set **Input Resolution** to **`1600 steps/rev`** (recommended starting balance of speed and resolution; see Section 9.1 for `800` and `6400` options).
   - Verify **RAS** (Regressive Auto-Spline) smoothing is at Teknic's default for plasma gantry work.
3. **Hardstop Homing Configuration (`User Seeks Home` + `Upon Every Enable`):**
   - Open **Homing Setup** and enable **Hard Stop Homing**.
   - Select **Manual Homing (`User Seeks Home`)** *(NOT Automatic Hard Stop Homing)*.
     - *Why:* In **`User Seeks Home`** mode, turning Machine Power (`F2`) ON energizes all four motors and **holds them completely stationary** — nothing moves unexpectedly after power-up or an E-Stop. When you press **`HOME ALL`** or an individual axis **`HOME`** button in QtPlasmaC, LinuxCNC drives the axis gently into its hardstop at `HOME_SEARCH_VEL`, ClearPath detects the hardstop at reduced torque, rolls back holding torque, and signals completion over HLFB.
   - Set **Homing Occurs:** **`Upon Every Enable`**.
     - *Why:* Because homing only moves when LinuxCNC actively sends search steps, `Upon Every Enable` lets LinuxCNC re-arm any axis on demand by briefly pulsing its split Enable output (`OUT1`–`OUT3`) low for `50 ms` whenever you press **`HOME ALL`** or a per-axis **`HOME`** button — without cycling the 75 V DC supply.
   - Set **Homing Direction** toward each axis's physical hardstop (`Z` = UP toward top stop; `X` = left/`X−` stop; `Y1` & `Y2` = front/`Y−` stops).
     - **Tandem `Y1`/`Y2` Warning:** Because `Y1` and `Y2` sit on opposite sides of the gantry, driving both toward the front stops usually requires **opposite shaft rotation directions** (`CW` vs. `CCW`). Always verify direction with pinions disengaged first!
   - Set a **conservative Homing Torque Limit** (start at **`15%`**; raise only to `20–25%` if rail friction causes false early trips) so hardstop contact is gentle and never skips pinion teeth or twists the gantry bridge.
   - Leave **Max Travel From Home** set to **`0`** (disabled) so LinuxCNC's soft limits remain the single source of truth.
   - **Precision Homing** and **Physical Home Clearance:** Teknic's manual describes both for ClearPath's own automatic homing moves, and does not state whether they affect **`User Seeks Home`** (where LinuxCNC provides the motion and LinuxCNC's `HOME_OFFSET` sets the backoff distance). Leave them at Teknic's defaults unless testing on the real machine shows otherwise. *(If Precision Homing is enabled, Teknic requires clicking **`Clear Calibration…`** in MSP if a motor is ever uncoupled, a pinion jumps a tooth, or a hardstop shifts by more than `±0.5` rev.)*
4. **HLFB Configuration (`ASG-Position with Measured Torque`, `45 Hz`):**
   - Open **`Advanced → HLFB Configuration`** and set **HLFB Mode = `ASG-Position with Measured Torque`** *(or `ASG-Position Latched with Measured Torque`)* with a **`45 Hz`** carrier frequency.
   - *Why `45 Hz` instead of `482 Hz` or `Servo On`:* LinuxCNC's `1 kHz` servo thread samples a `45 Hz` carrier (`22.2 ms` period) cleanly (~22 samples per cycle). This single wire per motor (`TB6-6`–`TB6-9`, `IN5`–`IN8`) gives **both**:
     - **Exact homing-completion feedback:** While searching toward the hardstop, HLFB outputs `45 Hz` PWM. The instant ClearPath detects the hardstop and folds back torque, HLFB goes **steady `HIGH` (100%)** — telling LinuxCNC the hardstop is found.
     - **Real-time servo fault detection (even mid-cut):** If any motor faults or shuts down (following error, over-temp, jam, power loss), HLFB drops to **steady `LOW` (0%)** and LinuxCNC trips `amp-fault` within `65 ms`, halting motion and killing the torch.
     - **Bonus:** Live smoothed HLFB duty cycle is exposed on `clearpath-rehome.0.<axis>-duty` for optional QtPlasmaC motor-load gauges (Appendix C).
5. **Loaded Auto-Tune & Backup:**
   - With the motor **coupled to the real gantry/Z mechanics** (belts tensioned, pinions engaged on racks, torch mounted on Z), run **ClearPath Auto-Tune** in MSP. *(For tandem `Y1`/`Y2`, uncouple or follow Teknic's dual-motor gantry tuning procedure so the two motors do not fight each other during the tuning sweep.)*
   - Save each motor's finished config file (`X.mtr`, `Y1.mtr`, `Y2.mtr`, `Z.mtr`) into `Plasma-Board/Firmware/LinuxCNC/` for backup.

> **Technical Note — Why Not Add External Linear Scales / Magnetic Strips for Closed-Loop PID?**
> Each ClearPath-SD already runs a high-bandwidth internal closed-loop PID on its shaft encoder. Adding an outer LinuxCNC PID loop from a magnetic strip on the gantry places belt stretch and pinion-to-rack backlash *between* the two loops, causing hunting/oscillation on fast plasma corners. A properly tensioned XL belt + spring-loaded pinion + loaded ClearPath Auto-Tune easily holds `< 0.10 mm` (`0.004 in`) repeatability—an order of magnitude tighter than a `1.3–1.9 mm` (`0.05–0.08 in`) plasma kerf. Consistent linear stretch over `1220 mm` (`48 in`) is cleanly corrected via `STEP_SCALE`.

---

## 9. Drivetrain Math, `STEP_SCALE` & Z-Axis Calibration (Metric + Imperial)

### 9.1 X, Y1, and Y2 Rack-and-Pinion Drivetrain Math

- **Belt Reduction:** `ATP16XL050` (16-tooth driver) → `ATP50XL050` (50-tooth driven) = **`50 / 16 = 3.125 : 1`**
- **Pinion:** `PSC1024` Module 1.0, 24-tooth straight spur pinion
  - Pitch Diameter: `Dp = 1.0 × 24 = 24.000 mm` (`0.9449 in`)
  - Pitch Circumference: `π × 24.000 = 75.3982 mm` (`2.9684 in`)
- **Linear Travel per ClearPath Motor Revolution:**
  - `75.3982 / 3.125` = **`24.1274 mm/rev`** (**`0.9499 in/rev`**)

| ClearPath Input Resolution | `STEP_SCALE` (Metric) | `STEP_SCALE` (Imperial) | Resolution per Step (mm / in) | Max Speed @ 1500 RPM (mm/min / IPM) | Max Speed @ 3000 RPM (mm/min / IPM) |
|---|---|---|---|---|---|
| `800 steps/rev` | `33.1573 steps/mm` | `842.1949 steps/in` | `0.0302 mm` / `0.00119 in` | `36,191 mm/min` / `1,425 IPM` | `72,382 mm/min` / `2,850 IPM` |
| **`1600 steps/rev` ★** | **`66.3146 steps/mm`** | **`1684.3898 steps/in`** | **`0.0151 mm` / `0.00059 in`** | **`36,191 mm/min` / `1,425 IPM`** | **`72,382 mm/min` / `2,850 IPM`** |
| `6400 steps/rev` | `265.2582 steps/mm` | `6737.5591 steps/in` | `0.0038 mm` / `0.00015 in` | `36,191 mm/min` / `1,425 IPM` | `72,382 mm/min` / `2,850 IPM` |

*★ Recommended starting value: **`1600 steps/rev`** (`STEP_SCALE = 66.3146` in a metric `.ini`). Gives `0.015 mm` (`0.0006 in`) step resolution while staying well within Mesa 7I76E and ClearPath step-frequency limits.*

### 9.2 Table Travel Limits (`MIN_LIMIT` / `MAX_LIMIT`) & Suggested Rapid Speeds

| Parameter | Metric Value | Imperial Equivalent | Notes / `.ini` Key |
|---|---|---|---|
| **X Cut Area (4'×4' Build)** | `0.0` to `1220.0 mm` | `0.0` to `48.03 in` (`4.0 ft`) | `[AXIS_X] MIN_LIMIT / MAX_LIMIT` |
| **Y Cut Area (4'×4' Build)** | `0.0` to `1220.0 mm` | `0.0` to `48.03 in` (`4.0 ft`) | `[AXIS_Y] MIN_LIMIT / MAX_LIMIT` (match `JOINT_1` & `JOINT_2`) |
| **Z Travel (Typical Lifter)** | `-100.0` to `0.0 mm` | `-3.94` to `0.0 in` | `Z = 0` at top hardstop; downward is negative |
| **X/Y Rapid Velocity (Safe Start)** | `15,000 mm/min` (`250 mm/s`) | `590 IPM` (`9.84 in/s`) | `MAX_VELOCITY = 250.0` (mm/s in `.ini`); raise after testing |
| **X/Y Acceleration (Safe Start)** | `1,500 mm/s²` | `59.1 in/s²` (`~0.15 G`) | `MAX_ACCELERATION = 1500.0`; plasma prefers crisp accel (`0.15–0.30 G`) |
| **Z Rapid Velocity / Accel** | `3,000 mm/min` (`50 mm/s`) / `500 mm/s²` | `118 IPM` (`1.97 in/s`) / `19.7 in/s²` | Fast touch-off & responsive THC tracking |

*Note: If your measured physical travel on this 4'×4' table is slightly larger (e.g., `1250 × 1250 mm` / `49.2 × 49.2 in`), update `MAX_LIMIT` in `[AXIS_X]`, `[AXIS_Y]`, and their matching `[JOINT_n]` sections. If you later adapt this LinuxCNC base for the separate **5'×10' (`1524 × 3048 mm` / `60 × 120 in`)** table, update travel limits AND re-verify the plasma interface, voltage divider / THCAD model (e.g., THCAD-300 vs. THCAD-10), and cut charts for that table's plasma cutter.*

### 9.3 Z-Axis Leadscrew Calibration (2-Minute Procedure)

Until the exact Z-axis screw lead is measured, use a **`5.0 mm` (`0.1969 in`) pitch placeholder**:
- At `1600 steps/rev`: `STEP_SCALE = 1600 / 5.0` = **`320.0 steps/mm`** (**`8128.0 steps/in`**)
- *(Other common leads at `1600 steps/rev`: `4 mm` = `400.0 steps/mm` [`10160 steps/in`]; `8 mm` = `200.0 steps/mm` [`5080 steps/in`]; `10 mm` = `160.0 steps/mm` [`4064 steps/in`]; `5 TPI / 0.200"` = `314.9606 steps/mm` [`8000 steps/in`].)*

**2-Minute Caliper / Dial-Indicator Verification:**
1. Clamp a digital caliper or dial indicator vertically against the Z carriage and zero it.
2. In LinuxCNC MDI, command a `25.0 mm` (`0.984 in`) move: `G91 G1 Z-25 F300` (then `G90`).
3. Read the actual physical travel (`Measured`).
4. Calculate the exact scale:
```text
New_STEP_SCALE = Current_STEP_SCALE × (Commanded / Measured)
```
   *Example:* If you commanded `25.0 mm` with `320.0` and it moved `20.0 mm` (actually a 4 mm screw), `320.0 × (25.0 / 20.0) = 400.0 steps/mm`.
5. Update `STEP_SCALE` under `[JOINT_3]` in your `.ini` file and verify `G91 G1 Z-25` moves `25.00 ± 0.05 mm` (`0.984 ± 0.002 in`).

### 9.4 X & Y Tape-Measure Check
Mark a fine cross on scrap steel or masking tape at `X0 Y0`, jog `1000.0 mm` (`39.370 in`) along X, and mark again. Measure with a calibrated tape/rule. If it reads `1000.5 mm`, refine `STEP_SCALE = 66.3146 × (1000.0 / 1000.5) = 66.2815`. Repeat for Y.

---

## 10. Debian 13 + LinuxCNC 2.9.10 Installation & M720q Setup

### 10.1 Installing the Official LinuxCNC 2.9.10 Debian 13 (Trixie) ISO
1. Download the official **Debian 13 (Trixie) LinuxCNC `PREEMPT-RT` ISO** from `linuxcnc.org/downloads/`.
2. Flash to a USB drive with BalenaEtcher, Rufus, or `dd`.
3. Boot the Lenovo ThinkCentre M720q (press `F12` at startup) with an **active internet connection** (Wi-Fi or temporary Ethernet), choose **Graphical Install**, and set hostname to `plasma-table` (convenient for Tailscale & Samba).
4. After first boot, pull **LinuxCNC 2.9.10** and verify the real-time kernel:
```bash
sudo apt update && sudo apt upgrade -y
```
*(`sudo apt update` downloads the latest list of available packages; `sudo apt upgrade -y` then installs all available updates, with `-y` answering "yes" automatically. `&&` runs the upgrade only if the update succeeded. Run the apt cleanup below first.)*
```bash
uname -a   # Should show: ... PREEMPT_RT ...
```

**Debian 13 ISO apt cleanup (do this once before `apt update`):** The LinuxCNC Debian 13 ISO can leave duplicate `debian.org` entries in `/etc/apt/sources.list` (duplicate-source warnings) and a `qtpyvcp` repository whose GPG key is missing (`NO_PUBKEY` / "not signed" errors). Comment out the duplicate ISO entries and remove the `qtpyvcp` list file:
```bash
sudo sed -i '/^[^#].*debian\.org/s/^/# /' /etc/apt/sources.list && sudo rm -f /etc/apt/sources.list.d/*qtpyvcp* && sudo apt update
```
*(If `/etc/apt/sources.list` ends up with every line commented, Debian 13 is using `/etc/apt/sources.list.d/debian.sources` instead — that is fine. Only run the `sed` once.)*

**What each part does:**
- `sudo sed -i '/^[^#].*debian\.org/s/^/# /' /etc/apt/sources.list` — Edits `/etc/apt/sources.list` in place (`-i`). It finds every line that is not already commented out (`^[^#]`) and mentions `debian.org`, and adds a `#` comment marker at the start of it (`s/^/# /`), so those duplicate ISO entries are ignored instead of deleted.
- `sudo rm -f /etc/apt/sources.list.d/*qtpyvcp*` — Deletes the `qtpyvcp` repository file whose signing key is missing; `-f` means no error if the file is not there.
- `sudo apt update` — Reloads the package lists so you can check that the duplicate-source and missing-key warnings are gone.
- `&&` — Runs the next command only if the one before it succeeded.

### 10.2 Lenovo ThinkCentre M720q (`i5-8500T`) BIOS Tuning Checklist
Press `F1` at boot to enter Lenovo BIOS Setup, then apply these real-time latency settings:
- **CPU / Power Management:** Disable **Intel C-States** (C1E, C3, C6, C7), disable **Intel SpeedStep (EIST)**, and disable **Turbo Boost**.
- **PCIe / Devices:** Disable **PCIe ASPM** (Active State Power Management), disable **Legacy USB Support** (keep USB 3.0 xHCI enabled for the touchscreen), and disable **Wake-on-LAN** / **ERP / Deep Sleep**.
- **Hyper-Threading:** Test with it enabled first; if `latency-test` shows spikes above `50,000 ns`, disable **Hyper-Threading** in BIOS and re-test.
- **GRUB Kernel Isolation (Optional if jitter > 40 µs):** Add `isolcpus=1,2,3 idle=poll intel_idle.max_cstate=0` to `GRUB_CMDLINE_LINUX_DEFAULT` in `/etc/default/grub` and run `sudo update-grub`.

### 10.3 Latency Test Verification
Open a terminal and run:
```bash
latency-test
```
While it runs for 10–15 minutes, stress the machine (drag windows, play a 1080p video, open a browser). Because the Mesa 7I76E generates all step pulses in hardware FPGA, only the **Servo Thread (1 ms / 1,000,000 ns)** matters:
- **Target Max Jitter (Servo Thread):** `< 50,000 ns` (`50 µs`) — ideally `15,000–35,000 ns`.

### 10.4 Dual-Network Setup (Dedicated Mesa Ethernet + Wi-Fi/Tailscale)
Keep the M720q's onboard Intel Gigabit Ethernet dedicated strictly to the Mesa 7I76E with **no default gateway**, while Wi-Fi provides Internet and Tailscale access.

Using `nmcli` (replace `enp0s31f6` if `ip a` shows a different Ethernet interface name):
```bash
nmcli con add type ethernet ifname enp0s31f6 con-name mesa-7i76e \
  ipv4.method manual ipv4.addresses 10.10.10.1/24 ipv4.never-default yes
nmcli con up mesa-7i76e
```
Disable Ethernet interrupt coalescing for rock-solid Mesa packet timing:
```bash
sudo ethtool -C enp0s31f6 rx-usecs 0
```
*(To persist `ethtool` across reboots, add a one-line `/etc/NetworkManager/dispatcher.d/99-mesa-ethtool` script.)*

### 10.5 Verify Mesa 7I76E Communication
Power on the 5 V Logic PSU and 24 V Field PSU, connect a Cat5e/Cat6 patch cable between the M720q Ethernet jack and the 7I76E RJ-45 jack, and run:
```bash
ping -c 4 10.10.10.10
mesaflash --device 7i76e --addr 10.10.10.10 --readhmid
```
You should see `< 0.5 ms` ping responses and a clean printout of the 7I76E firmware (`5` stepgens, `1` encoder, `sserial` field I/O).

### 10.6 ASUS VT229H 21.5" Touchscreen Setup
- Connect both **HDMI** and the **USB-B upstream cable** from the VT229H to the M720q.
- Debian 13 recognizes the 10-point capacitive panel natively via `hid-multitouch` with zero extra drivers.
- QtPlasmaC includes a built-in touch-friendly numeric keypad and keyboard; you can also install `onboard` (`sudo apt install onboard`) if you want an OS-level virtual keyboard for desktop tasks.
- **Touchscreen tip — remove XFCE's auto-hiding bottom dock:** The Debian 13 XFCE desktop has a second panel (**Panel 2**, the auto-hiding dock at the bottom of the screen) that pops up over QtPlasmaC's bottom tab bar (`MAIN` / `CONVERSATIONAL` / `PARAMETERS` / `SETTINGS` / `STATISTICS`) when your finger touches the bottom edge. Right-click the top panel → **Panel → Panel Preferences**, choose **Panel 2** in the panel selector, and click the **−** (Remove) button. The top panel stays, and the QtPlasmaC tabs are always reachable.
- **Touchscreen tip — no screensaver, screen lock, display sleep, suspend, or login password:** A screensaver or blanked/locked screen mid-cut hides the controls and is dangerous, and on this dedicated touchscreen controller a login password is unnecessary. Paste this single block into a terminal to remove the XFCE screensaver and lock screen, turn off display blanking and power saving, prevent system suspend/hibernate, and boot straight into the XFCE desktop with LightDM auto-login:
```bash
sudo apt purge -y xfce4-screensaver light-locker
xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/dpms-enabled -n -t bool -s false
xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/blank-on-ac -n -t int -s 0
xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/inactivity-on-ac -n -t uint -s 0
xset s off -dpms
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
sudo mkdir -p /etc/lightdm/lightdm.conf.d
printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\n' "$USER" \
  | sudo tee /etc/lightdm/lightdm.conf.d/50-autologin.conf
```
  *(Reboot afterwards, then confirm the screen stays on after the idle timeout and that the M720q boots straight to the desktop with no password prompt.)*

  **What each line does:**
  - `sudo apt purge -y xfce4-screensaver light-locker` — Uninstalls the XFCE screensaver and the `light-locker` screen locker completely (`-y` answers "yes" to the confirmation), so neither can ever start.
  - `xfconf-query ... dpms-enabled ... false` — Turns off display power management in XFCE Power Manager, so the monitor is never powered down when idle. `-n -t bool` creates the setting as a true/false value if it does not exist yet.
  - `xfconf-query ... blank-on-ac ... 0` — Sets the idle time before the screen goes blank on AC power to `0` (never blank).
  - `xfconf-query ... inactivity-on-ac ... 0` — Sets XFCE Power Manager's "when inactive on AC power" action to `0` (do nothing), so the computer never goes to sleep from being idle.
  - `xset s off -dpms` — Turns off the X display server's own built-in screensaver (`s off`) and monitor power saving (`-dpms`) for the current session.
  - `sudo systemctl mask sleep.target ... hybrid-sleep.target` — Blocks the system sleep, suspend, hibernate and hybrid-sleep states entirely, so nothing (a timer, a menu item, a lid event) can put the M720q to sleep.
  - `sudo mkdir -p /etc/lightdm/lightdm.conf.d` — Creates the folder where extra LightDM (login screen) settings files go; `-p` does nothing if it already exists.
  - `printf ... | sudo tee .../50-autologin.conf` — Writes a small LightDM settings file that logs in your current user account (`$USER`) automatically at boot with no password prompt. `printf` produces the three lines of text, and `tee` saves them into the file as administrator. The backslash at the end of the `printf` line just continues the command onto the next line.

---

## 11. LinuxCNC 2.9 (`pncconf`) & QtPlasmaC Configuration

### 11.1 Generating the Base Config with `pncconf`
1. From the Debian Applications menu, launch **CNC → Mesa Configuration Wizard (`pncconf`)**.
2. **Machine Name:** `plasma-4x4` • **Units:** **Metric (`mm`)** • **GUI:** **QtPlasmaC** (select the `16x9` / `1920x1080` layout for your ASUS VT229H).
3. **Mesa Board:** Select **`7i76e-Internal Data`**, IP **`10.10.10.10`**, Servo Period **`1000000 ns`** (`1 ms`), Discovery: `hm2_eth`.
4. **Axes / Tandem Gantry:**
   - `StepGen 0` → **X Axis**
   - `StepGen 1` → **Y Axis** (Tandem Joint 1)
   - `StepGen 2` → **Y2 Tandem** (Tandem Joint 2 — invert `STEP_SCALE` sign if the right motor faces the opposite direction!)
   - `StepGen 3` → **Z Axis**
5. **I/O Mapping in `pncconf`:**
   - `TB6 IN0` → `Plasma: Arc OK`
   - `TB6 IN1` → `Plasma: Float Switch`
   - `TB6 IN2` & `TB6 IN3` → `Plasma: Breakaway` (OR-ed in HAL so either crash sensor trips)
   - `TB6 IN4` → `External E-Stop`
   - `TB6 IN5..IN8` → **Leave unassigned in `pncconf`** (ClearPath HLFB `45 Hz` ASG-MT; wired by `clearpath_rehome.hal` in Section 11.3 to decode both hardstop home-switch and amp-fault signals)
   - `TB6 OUT0` → `Plasma: Torch On`
   - `TB6 OUT1` / `OUT2` / `OUT3` → **Leave unassigned in `pncconf`** (3-channel split ClearPath Enable: `OUT1` = Z, `OUT2` = X, `OUT3` = Y1+Y2; driven by `clearpath_rehome.hal` in Section 11.3, with shared `Enable−` return gated by `K_ESTOP`. Do **not** add separate `timedelay` enable blocks, because `arcrunner_postgui.hal` already loads `timedelay` for the duty-cycle limiter and LinuxCNC allows only one `loadrt timedelay` per configuration.)
   - `TB3 Encoder 0` → `Plasma: Arc Voltage (THCAD)`

### 11.2 Working in Both Metric and Imperial
Your machine runs natively in metric (`LINEAR_UNITS = mm` in `[TRAJ]`), which never prevents cutting imperial parts:
- **G-Code Files:** LinuxCNC honors `G21` (millimeters) and `G20` (inches) automatically on the fly—you can run an inch `.ngc` file right after a metric `.ngc` file without changing any machine config.
- **`UNITS MM` / `UNITS INCH` User Button:** QtPlasmaC 2.9.10 has no stock mm/inch toggle on the `MAIN` screen. The custom **`UNITS MM`** / **`UNITS INCH`** button in the top row of the `DRO` panel, between `WCS G54` and `CAMERA` (see Section 4.1.7), flips the `qtplasmac.units_toggle` pin; `dro_units.py --watch`, started by `arcrunner_postgui.hal`, sees that change and toggles the interpreter between `G21` (mm) and `G20` (inch) while the machine is idle; the DRO follows the interpreter units, so the `X / Y / Z` readout flips too. Loading or starting a program restores the units set by that G-code file.
- **No rounding drift:** LinuxCNC always stores machine coordinates internally in the native units (`[TRAJ] LINEAR_UNITS = mm`). The units button only changes how the DRO displays numbers and how new MDI commands are read, so flipping back and forth never accumulates rounding error. The button label always shows the units currently in use (`UNITS MM` or `UNITS INCH`), even after a G-code file changes units.
- **Material Table:** Keep all QtPlasmaC Material Table entries in **metric** (`mm` and `mm/min`) to match `LINEAR_UNITS = mm`; QtPlasmaC automatically converts feed rates and kerf values when a `G20` inch file runs.

### 11.3 LinuxCNC Homing Configuration for On-Demand ClearPath Hardstop Rehoming

With ClearPath-SD configured for **`User Seeks Home` (Manual Hard Stop Homing)**, **`Upon Every Enable`**, and **`ASG-Position with Measured Torque` (`45 Hz`)**, LinuxCNC uses its **built-in standard homing state machine** paired with the `clearpath_rehome.comp` realtime HAL component (included in `setup-pack/`). No custom `HOMEMOD`, no LinuxCNC system-file edits, and no `timedelay` enable sequence are needed. The ClearPath Enable outputs are driven directly by `clearpath_rehome.hal`, so there is no conflict with the `timedelay` loaded by `arcrunner_postgui.hal` for the duty-cycle limiter.

`install-pack.sh` copies `clearpath_rehome.comp`, `clearpath_rehome.hal`, `arcrunner_homing.ini`, and `clearpath_msp_settings.md` into your config folder **without enabling them**, so simulator configs (which have no `hm2_7i76e` pins) keep working untouched. Activate them on the real M720q / Mesa 7I76E machine with the steps below.

#### 1. Compile and Install `clearpath_rehome.comp` (One-Time Setup)

```bash
# Change into the real machine's LinuxCNC configuration folder containing clearpath_rehome.comp.
cd ~/linuxcnc/configs/<your-config>

# Translate clearpath_rehome.comp into C, compile it as a realtime HAL module,
# and install clearpath_rehome.so into LinuxCNC's modules directory so any config
# can load it with loadrt. "sudo" runs it with administrator rights, which writing
# to the system modules directory requires.
sudo halcompile --install clearpath_rehome.comp
```

*(Re-run the same `sudo halcompile --install` command if you ever upgrade LinuxCNC.)*

#### 2. Required `.ini` Homing Settings (Metric + Imperial Reference)

Apply the joint and axis settings from `arcrunner_homing.ini` to your real machine `.ini` file (imperial equivalents shown in comments; divide mm values by `25.4` if using an imperial `.ini`):

```ini
[TRAJ]
COORDINATES = XYYZ
LINEAR_UNITS = mm
ANGULAR_UNITS = degree
NO_FORCE_HOMING = 0

[HAL]
# Load clearpath_rehome.hal AFTER your pncconf HAL file, qtplasmac_comp.hal, and custom.hal:
HALFILE = clearpath_rehome.hal

# Z Axis (Joint 3) — Homes FIRST (Sequence 0), UP toward top hardstop
[JOINT_3]
MIN_LIMIT = -100.0         # Imperial: -3.937 in
MAX_LIMIT = 0.0
HOME = 0.0
HOME_OFFSET = 3.0          # Top hardstop is +3.0 mm (+0.118 in) above Z=0
HOME_SEARCH_VEL = 15.0     # Search UP toward top hardstop (15 mm/s / 0.59 in/s)
HOME_LATCH_VEL = -2.0      # Back off DOWN to latch exact position (-2 mm/s / -0.08 in/s)
HOME_FINAL_VEL = 15.0
HOME_USE_INDEX = NO
HOME_SEQUENCE = 0
VOLATILE_HOME = 1          # Unhome automatically whenever power/Enable drops

# X Axis (Joint 0) — Homes SECOND (Sequence 1), LEFT toward X- hardstop
[JOINT_0]
MIN_LIMIT = 0.0
MAX_LIMIT = 1220.0         # Imperial: 48.031 in
HOME = 0.0
HOME_OFFSET = -4.0         # Physical hardstop is -4.0 mm (-0.157 in) past X=0
HOME_SEARCH_VEL = -25.0    # Search toward X- hardstop (-25 mm/s / -0.98 in/s)
HOME_LATCH_VEL = 3.0       # Back off away from hardstop (3 mm/s / 0.12 in/s)
HOME_FINAL_VEL = 25.0
HOME_USE_INDEX = NO
HOME_SEQUENCE = 1
VOLATILE_HOME = 1

```

Tandem Y joints and matching axis limits (adjust one Y joint's `HOME_OFFSET` by `±0.1–1.0 mm` to fine-square the gantry):

```ini
# Tandem Y1 & Y2 (Joints 1 & 2) — Homes THIRD (Sequence -2), synchronized
# Adjust one joint's HOME_OFFSET by +/- 0.1..1.0 mm to fine-square the gantry.
[JOINT_1]
MIN_LIMIT = 0.0
MAX_LIMIT = 1220.0
HOME = 0.0
HOME_OFFSET = -4.0
HOME_SEARCH_VEL = -25.0
HOME_LATCH_VEL = 3.0
HOME_FINAL_VEL = 25.0
HOME_USE_INDEX = NO
HOME_SEQUENCE = -2
VOLATILE_HOME = 1

[JOINT_2]
MIN_LIMIT = 0.0
MAX_LIMIT = 1220.0
HOME = 0.0
HOME_OFFSET = -4.0
HOME_SEARCH_VEL = -25.0
HOME_LATCH_VEL = 3.0
HOME_FINAL_VEL = 25.0
HOME_USE_INDEX = NO
HOME_SEQUENCE = -2
VOLATILE_HOME = 1

# Keep [AXIS_X], [AXIS_Y], and [AXIS_Z] MIN_LIMIT / MAX_LIMIT equal to their joints.
[AXIS_X]
MIN_LIMIT = 0.0
MAX_LIMIT = 1220.0

[AXIS_Y]
MIN_LIMIT = 0.0
MAX_LIMIT = 1220.0

[AXIS_Z]
MIN_LIMIT = -100.0
MAX_LIMIT = 0.0
```

> **Why `VOLATILE_HOME = 1` and Automatic Unhoming Are Required:** Whenever Machine Power (`F2`) turns off, E-Stop trips, or a motor fault cuts power, the axes can drift while de-energized and ClearPath re-arms Manual Homing on the next Enable. `VOLATILE_HOME = 1`—backed by `clearpath_rehome` pulsing `halui.machine.off` if motion disables while any joint is still marked homed (such as after a motor fault)—guarantees that **any power loss or motor fault automatically unhomes all axes**, so `NO_FORCE_HOMING = 0` requires a clean rehome before cutting again.

> **Power-Up Safety — Mesa 7I76E Boots Locked OFF (Zero Glitching):**
> The Mesa 7I76E's 24 V field I/O boots in a **latched startup fault state with all 16 outputs forced OFF** until LinuxCNC connects over Ethernet and clears it, backed by a **50 ms hardware watchdog**. Because `[GUI_OPTIONS] Estop type = 0`, the on-screen `ESTOP` widget is an **indicator only** and `F1` does nothing. Nothing moves on cabinet power-up until you release the physical mushroom E-stop button (re-energizing `K_ESTOP` and bringing `TB6-5` `HIGH`), press **`POWER`** (`F2`), and explicitly tap **`HOME ALL`** (or an individual **`HOME`** button).

#### 3. How `clearpath_rehome.hal` Works

`clearpath_rehome.hal` loads `clearpath_rehome` on `servo-thread` and connects:
- **`OUT1`–`OUT3` (`TB6-18..20`):** Split ClearPath Enable outputs (`Z`, `X`, and tandem `Y1+Y2`). Turning `POWER` (`F2`) ON enables all four motors stationary; pressing `HOME ALL` or a per-axis `HOME` button pulses only that axis's Enable `LOW` for `50 ms` to re-arm ClearPath Manual Homing (shorter than LinuxCNC's `100 ms` homing delay, so Enable is back ON before the search move begins).
  - **Possible Z Drop During the `50 ms` Disable:** While Z Enable is off for `50 ms`, a non-self-locking Z leadscrew/ballscrew can drop slightly under gravity. Watch Z during the first rehome on the real machine and note any drop.
- **`IN5`–`IN8` (`TB6-6..9`):** ClearPath `45 Hz` ASG-MT HLFB inputs, decoded into:
  - **`joint.N.home-sw-in`:** Held `FALSE` while idle (so a stationary motor's steady `HIGH` HLFB never causes a false switch). Asserted only during LinuxCNC's search state (`home-state = 7`) after `250 ms` blanking once HLFB stays steady `HIGH` for `65 ms` (and either PWM motion was seen or HLFB stayed steady `HIGH` for `300 ms` while commanded toward the stop, handling an axis that starts already against its hardstop). Held `TRUE` through deceleration into the back-off state (`home-state = 14`) until the joint moves away for `30 ms` (or `150 ms` timeout), ensuring ClearPath sees a step away and exits homing mode.
  - **`joint.N.amp-fault-in`:** Trips if HLFB stays steady `LOW` for `> 65 ms` while enabled and past blanking. Dropping Enable (`F2` off, `K_ESTOP`, or the `50 ms` re-arm pulse) masks fault detection so it never causes a false amp fault.
- **Z-Safety Interlock (`z-safe-min = -5.0 mm` / `-0.20 in`):** If you tap solo **`HOME X`** or **`HOME Y`** while Z is unhomed or lower than `-5.0 mm`, `clearpath_rehome` blocks the move, holds `halui.abort` `TRUE` until homing stops (keeping `F2` power ON), and displays a warning telling you to home or raise Z first. **`HOME ALL`** always works from any Z height because `HOME_SEQUENCE = 0` lifts and homes Z first.

*(Leave `IN5`–`IN8` and `OUT1`–`OUT3` unused in `pncconf` so `clearpath_rehome.hal` can wire them; it reuses pncconf's existing `machine-is-on`, `plasmac:axis-position`, and `x/y/y2/z-home-sw` signals.)*

#### 4. Clean Startup & On-Demand Rehoming Workflow

1. **Morning Startup:** Turn on the 5 V, 24 V, and 75 V DC supplies. Twist/pull the physical mushroom E-stop button to release it (this energizes `K_ESTOP`, closes ClearPath `Enable−` and `K1` return paths, and clears the on-screen `ESTOP` indicator—`F1` does nothing in `Estop type = 0` mode). Open ArcRunner and press **`POWER`** (`F2`): all four ClearPath motors energize and hold position without moving.
   - **Home before jogging (reduced torque before homing):** After power-on and after every re-enable, each ClearPath is in Manual Homing mode until it finds its hardstop and backs off. While unhomed, it holds at the reduced **Homing Torque Limit** (`15–20%`), so an unhomed axis can be pushed out of place more easily.
2. **Home the Table:** Tap **`HOME ALL`**. LinuxCNC homes **Z** up to its top stop first (`Z = 0.0`), then **X** to its left stop (`X = 0.0`), then **Y1 + Y2** together against the front stops to square the gantry at `Y = 0.0`.
3. **Rehome Any Axis on Demand:** Tap **`HOME Z`** anytime, or tap **`HOME X`** / **`HOME Y`** whenever Z is homed and raised above `-5.0 mm` (`-0.20 in`).
   - **Two presses when already homed:** Pressing **`HOME ALL`** or a per-axis **`HOME`** button when already homed *unhomes* on the first press. To rehome an already-homed axis, press its `HOME` button **once to unhome, then a second time to home**. (`HOME Y` rehomes tandem Y1 and Y2 together via `OUT3` and `HOME_SEQUENCE = -2`.)
4. **After E-Stop, Power Loss, `F2` Off, or a Motor Fault:** All axes automatically become unhomed. Clear the fault / release the physical mushroom E-stop button, press **`POWER`** (`F2`), and tap **`HOME ALL`** before cutting.

### 11.4 THCAD-10 Calibration Sticker Math & QtPlasmaC Entry
Every Mesa THCAD-10 has a factory calibration sticker on the back listing two frequencies (recorded in `F/1` mode):
- **`FZERO`** (0 V input frequency, typically `~115–125 kHz`)
- **`FFS`** (Full-Scale 10 V input frequency, typically `~915–940 kHz`)

The THCAD converts input voltage to frequency linearly:
```text
V_in = V_FS × (F_OUT − F_ZERO) / (F_FS − F_ZERO)
```
Because **`W3 = IN` (`F/32`)** and the Powermax 45XP divider is **`50:1`**, enter these exact values in QtPlasmaC's **Settings** tab (or let `pncconf` compute `Voltage Scale` and `Voltage Offset`):
- **THCAD Full Scale:** `10` V
- **THCAD Divider:** `32` (for `W3 = IN`)
- **Plasma Voltage Divider:** `50` (for Powermax 45XP `50:1` DIP)
- **THCAD 0 V Frequency:** *(your exact sticker `0 V` kHz value)*
- **THCAD Full-Scale Frequency:** *(your exact sticker `FS` kHz value)*

*Manual HAL Verification Formula (for `plasmac.voltage-scale` and `plasmac.voltage-offset`):*
- `offset = (FZERO_Hz / 32)` (Hz at 0 V seen by 7I76E encoder)
- `scale = (10.0 × 50.0) / ((FFS_Hz − FZERO_Hz) / 32)` (Volts per Hz)

**THCAD-10 LED Sanity Check:**
- **Green LED (`CR5`):** Glowing **steady** = isolated 5 V power OK.
- **Yellow LED (`CR2`):** Blinking slowly (`~0.5 Hz`) at 0 V input, speeding up to `~3.3 Hz` at full scale.

### 11.5 Z Float Switch Travel Calibration
1. Place a flat piece of steel scrap on the slats directly under the torch.
2. Jog Z down slowly until the torch shield **just touches** the plate (slide a piece of paper under the shield to feel light drag). Zero the Z DRO (`Z = 0`).
3. Continue jogging Z down in `0.1 mm` (`0.004 in`) increments until **`Float Switch`** lights up in QtPlasmaC's HAL/Status panel.
4. Read the Z DRO distance (e.g., `-3.40 mm` / `-0.134 in`). Enter that positive value (`3.40 mm`) as **Float Switch Travel** in QtPlasmaC's **Parameters** tab.
5. Run a **Probe Test** in QtPlasmaC and verify the torch touches, retracts, and parks at the exact commanded cut height (`1.5 mm` / `0.060 in` — verify with a `1.5 mm` / `1/16 in` feeler gauge!).

### 11.6 First Dry-Run Commissioning (Plasma Cutter OFF!)
Before ever turning on the Powermax 45XP:
1. Verify E-Stop button immediately drops `K_ESTOP`, kills ClearPath Enable, and trips LinuxCNC E-Stop.
2. Jog `X+` (right), `Y+` (away/back), `Z+` (up) at slow speed—confirm every direction and that `Y1` and `Y2` move identically without racking.
3. Trip Crash Switch #1 and #2 by hand—confirm QtPlasmaC reports **Breakaway**.
4. Press **Torch Pulse** (with 45XP unplugged/OFF)—confirm `K1` relay clicks and its LED illuminates, and confirm `K1` will **not** click while E-Stop is pressed.


### 11.7 Installing the ArcRunner Setup Pack

The ArcRunner additions (user buttons, `CUT SETUP`, duty-cycle limiter, tip-change prompts, job estimate, axis `GO` buttons and the other helpers) are installed by one script, `install-pack.sh`. Run it after the base QtPlasmaC configuration exists (Section 11.1).

1. Copy the `setup-pack` folder into the **`G-Code`** drop folder (`~/linuxcnc/nc_files/G-Code`). Also put `ArcRunner_Manual.pdf` in `setup-pack/` or in the folder just above it, so the installer can copy the manual for the **`ARC MANUAL`** button.
2. Close ArcRunner.
3. Open a terminal and run:

```
bash ~/linuxcnc/nc_files/G-Code/setup-pack/install-pack.sh
```

`bash` runs the installer script. The script finds the QtPlasmaC configuration, backs up every file it is about to change, and copies the ArcRunner files into place, so nothing has to be copied by hand.

4. Start ArcRunner again from the desktop shortcut or CNC menu entry.

**What the installer changes:**
- Backs up the material file, `<machine>.prefs`, the INI files, `qtplasmac_custom.qss` and `dro_units.py`. Each backup is saved next to the original with the suffix `.bak-<timestamp>`.
- Installs the 49-entry Powermax 45XP metric material table. If another plasma machine is selected, its material table is kept.
- Writes the ArcRunner user-button layout (Section 4.1.5) and the sample laser offset `X 0.0` / `Y -50.0 mm` to the prefs file, and hides the unused **`OHMIC PROBE`** checkbox, because this table probes with the float switch.
- Installs the ArcRunner helper programs and `arcrunner_postgui.hal`, and adds `POSTGUI_HALFILE = arcrunner_postgui.hal` under `[HAL]` in the INI so they load at startup.
- Sets ArcRunner to start full screen. Tap **`FULL SCREEN`** (or press `Alt+F11`) to leave full screen.
- Copies `arcrunner_frame_test.ngc` into `~/linuxcnc/nc_files`.
- Copies the gamepad file `gamepad_postgui.hal` and the ClearPath-SD rehoming files (`clearpath_rehome.comp`, `clearpath_rehome.hal`, `arcrunner_homing.ini`, `clearpath_msp_settings.md`) into the config folder **without enabling them**, so the simulator keeps working. See Appendix A and Section 11.3 to enable them.
- Does not modify any QtPlasmaC system files.

**To undo:** close ArcRunner and copy the `.bak-<timestamp>` backups back over the changed files (material file, prefs, INI files, `qtplasmac_custom.qss`, `dro_units.py`).

**Check afterward:**
- ArcRunner starts without errors, and the `BUTTONS` panel shows the ArcRunner layout.
- The status bar shows the `JOB` estimate and `DUTY` readout.
- Opening a LightBurn file opens `CUT SETUP`, and **`ARC MANUAL`** opens this manual.

---

## Part III — Appendices


## Appendix A: Wireless Gamepad / Xbox-Style Controller Jogging

A wireless gamepad is an easy way to jog the ArcRunner from the table instead of tapping the on-screen arrows — handy when you are leaning over the water pan lining up the laser crosshair. LinuxCNC reads the controller directly through its `hal_input` helper, and the layout below is **safety-first**: the sticks do nothing unless you are holding a shoulder bumper (**dead-man**), the zeroing and shuttle buttons only work while `LB` is held, and **Cycle Start is deliberately not mapped**, so you can never fire the torch from the handheld.

> **Jogging only works in Manual mode with the machine on and idle.** LinuxCNC ignores `halui` jog and MDI requests while a program is running. Use `Back` to pause first. The gamepad is a convenience control, **not** a safety device — it has no E-Stop. Keep the cabinet E-Stop within reach.

### A.1 Recommended Hardware & Why a 2.4 GHz Dongle Beats Bluetooth

**Recommended:** a **2.4 GHz USB-dongle XInput controller with Hall-effect sticks**, such as the **EasySMX X05 Pro** (**Black** recommended over White, which shows plasma soot quickly), the **8BitDo Ultimate 2C Wireless**, or the **GameSir Nova Lite**. *Hall-effect* sticks sense position magnetically instead of with carbon wiper tracks, so metal dust in the shop does not wear them into stick drift.

**Why a 2.4 GHz USB dongle is better than Bluetooth here:**
- **Sleep/wake:** A Bluetooth controller that goes to sleep after sitting idle (often about 15 minutes) disappears from Linux, and its `/dev/input/event*` device is removed. LinuxCNC's `hal_input` does not re-attach to it when it wakes, so the gamepad stays dead until LinuxCNC is restarted. A 2.4 GHz dongle stays plugged in and stays registered as the controller even while the gamepad sleeps, so the Linux input device survives sleep/wake. If the wireless link drops while jogging, the stick values fall back to zero and motion stops.
- **Steel cabinet:** The Lenovo M720q sits inside a steel control enclosure, which blocks radio signals. Plug the dongle into a **short USB extension cable** brought out through the side of the cabinet.

**EasySMX X05 Pro trigger quirk:** reviews report an occasional spike to 100% on the analog triggers when they are in analog mode. This layout therefore uses the **digital shoulder bumpers (`LB` / `RB`)** as the dead-man buttons and never reads the analog triggers (`LT` / `RT`).

**On-screen jog buttons:** ArcRunner's six `X+ / X− / Y+ / Y− / Z+ / Z−` jog buttons are **64×64 px amber touch buttons** (amber means the button moves the machine) with bold directional arrows and axis labels (Section 4.1), sized for easy touchscreen jogging. The bottom navigation tabs `MAIN` / `CONVERSATIONAL` / `PARAMETERS` / `SETTINGS` / `STATISTICS` are also taller, with `min-height: 44px`, for easier touchscreen tapping. A handheld controller or a wired MPG pendant lets you jog from the table itself instead of the screen.

**Alternative — a wired MPG pendant:** A wired pendant with a real **normally-closed (NC) E-Stop contact** can put that contact in series with the `K_ESTOP` loop, giving a hardware E-Stop in your hand (a wireless pendant's E-Stop is only a software stop). A **24 V (5–24 V) MPG** can use the spare `TB5-1` / `TB5-2` inputs, which can act as MPG encoder inputs in process-data mode 2 (Section 7.4). **Do not** plan on the `TB3` encoder input for a 5 V handwheel: on this build the THCAD-10 already uses that encoder's A channel (`TB3-7` / `TB3-8`).

### A.2 Button Map (Safety-First Layout, with Torch / Laser Mode)

| Control | Action | What LinuxCNC Does |
|---|---|---|
| **Hold `LB`** | Dead-man **Slow / Creep Jog** — `500 mm/min` (`20 IPM`) for precise laser alignment. `LB` is also the modifier for the zeroing and mode buttons. | Sets jog speed to `500` while held |
| **Hold `RB`** | Dead-man **Fast Jog** — `5000 mm/min` (`200 IPM`) for crossing the bed. | Sets jog speed to `5000` while held |
| **Neither `LB` nor `RB` held** | Sticks disabled — bump-safe when the controller is set on the bench. | Jog speed = `0` |
| **Left Stick** (`abs-x`, `abs-y`) | Proportional **X / Y** jog (push gently to creep, fully to reach the selected speed). | `halui.axis.x.analog`, `halui.axis.y.analog` |
| **Right Stick Up/Down** (`abs-ry`) | Proportional **Z** jog. | `halui.axis.z.analog` |
| **`LB + A`** | **Torch Mode.** Lifts Z to safe height, drives the **torch nozzle** to work `(0, 0)`, and switches zeroing to the **torch**. | `o<goto_torch> call` + sets mode = Torch |
| **`LB + B`** | **Laser Mode.** Lifts Z to safe height, drives the **laser crosshair** to work `(0, 0)`, and switches zeroing to the **laser**. | `o<goto_laser> call` + sets mode = Laser |
| **`LB + X`** | **Zero X** under whichever is active: the torch nozzle in Torch Mode, the laser crosshair in Laser Mode. | `o<zero_x> call` |
| **`LB + Y`** | **Zero Y** under the active torch nozzle or laser crosshair. | `o<zero_y> call` |
| **`LB + Start`** | **Zero X & Y** together under the active torch nozzle or laser crosshair. | `o<zero_xy> call` |
| **`Start` alone** | Nothing — unmapped on purpose. | — |
| **`Back` / `Select`** (no modifier) | Instant **Pause / Feed Hold**. | `halui.program.pause` |

> **WARNING — No Cycle Start on the gamepad.** Cycle Start is intentionally left off the handheld controller so you can never accidentally fire the plasma torch while holding it. Start a job from the touchscreen `CYCLE START` button only.

**Modal Torch / Laser Mode.** The controller remembers which of `LB + A` or `LB + B` you pressed last:
- **Torch Mode** (after `LB + A`): you lined up with the **torch nozzle**, so `LB + X`, `LB + Y`, and `LB + Start` zero right where the nozzle is — no offset.
- **Laser Mode** (after `LB + B`): you lined up with the **laser crosshair**, so the same zero buttons apply the saved `[LASER_OFFSET]` and put work zero under the laser.
- Each mode button also shows an on-screen message (`MODE: TORCH` or `MODE: LASER`), and each zero shows what it zeroed under (e.g., `Zeroed X & Y under LASER`), so you always know which mode is active.
- **Shared with the touchscreen:** `arcrunner_postgui.hal` owns the shared Torch/Laser mode latch, which drives `motion.digital-in-00`. The touchscreen **`TORCH MODE`** / **`LASER MODE`** button (slot 14) toggles that same latch, and gamepad `LB + A` / `LB + B` force it to Torch or Laser Mode, so the touchscreen button, its label and the gamepad always stay in sync. `gamepad_postgui.hal` must load **after** `arcrunner_postgui.hal`.
- **At LinuxCNC startup the mode is Torch Mode** until you press `LB + B` once (or tap the touchscreen mode button). If you normally line up with the laser, press `LB + B` after starting (it also lifts Z and moves the laser to the current work origin).

**Shuttle check with `LB + A` and `LB + B`:** Alternating them shuttles the head between torch-on-`(0, 0)` and laser-on-`(0, 0)`, so you can visually confirm the alignment whenever you like. Both moves use **`G90` (absolute)** coordinates rather than `G91` (incremental): each press goes to one fixed work position, so pressing the same button twice — or ten times — always ends at the same spot and can **never** step further and run away.

**Safe Z before every shuttle move:** A plain `G0 X Y` leaves Z where it is, so a nozzle resting on the plate would drag across it. Both shuttle subroutines first move Z to **machine `Z -10 mm`** (`-0.394 in`), 10 mm below the top hardstop, and only then move X/Y. Because that height is an absolute machine position (`G53`), repeated presses always return to the same height and never climb or dig in. To eyeball a mark up close, nudge Z down with the right stick once the head is parked.

**Soft limits:** If a shuttle move would go outside the machine travel — for example `LB + A` to a work origin that was set under the laser within `50 mm` of the front edge — LinuxCNC's soft limits block the move **before** anything moves and show a limit message. Nothing crashes. With the laser `50 mm` in `+Y` from the torch (Section 2.2), putting the laser on a point near the front edge requires the torch to move `50 mm` further toward `-Y`, which is the move the soft limit can refuse. Keeping the sheet (or alignment point) at least the offset distance in from that edge avoids the message.

### A.3 How Laser-Offset Zeroing Works (and the Trust Test)

**The question:** if the laser crosshair is on the spot you want as `(0, 0)`, and you simply zero X and Y there, is zero in the wrong spot? **Yes** — a plain `X0 Y0` puts `(0, 0)` under the **torch nozzle**, and the laser is offset from the nozzle. Laser-offset zeroing fixes this by telling LinuxCNC where the **torch** is *relative to the laser spot*, instead of calling the torch position zero. In **Laser Mode** the zero buttons do this automatically; in **Torch Mode** they do the plain zero, because the nozzle itself is on the spot.

**Sign — use the saved offset as-is, not negated.** When QtPlasmaC's own laser alignment sets the origin, it runs `G10 L20 P0 X<laser offset X> Y<laser offset Y>` with the values stored in `[LASER_OFFSET]`. The Laser Mode subroutines do exactly the same thing, so they agree with the touchscreen.

**Worked example** (Section 2.2): `[LASER_OFFSET]` `X = 0.0 mm`, `Y = -50.0 mm` — the laser sits `50 mm` in `+Y` from the torch. The stored value is the move that brings the laser over the torch spot, so it is negative.
1. In Laser Mode, you jog until the **laser crosshair** is on the plate corner. The **torch nozzle** is then `50 mm` toward `-Y`, at `Y = -50.0 mm` relative to that corner.
2. `LB + Start` runs `G10 L20 P0 X0.0 Y-50.0`, which tells LinuxCNC *"the torch is currently at `(0, -50.0)`"*. That places **`(0, 0)` right under the laser crosshair**.
3. `LB + A` then lifts Z and drives the torch forward onto the corner (and switches to Torch Mode); `LB + B` lifts Z and drives the laser back over it (and switches to Laser Mode).

If your laser is mounted on the other side, your saved `Y` offset will be positive, and the same rule still holds: copy the saved signed values straight in.

**60-Second Calibration & Sharpie `+` Trust Test:**
1. **Calibrate:** Put scrap on the slats and fire one quick `TORCH PULSE` to make a tiny dimple. Do not move X or Y. Press `X0Y0` so `(0, 0)` is the torch center on the dimple.
2. Jog X and Y until the **laser crosshair** is centered on that dimple. The DRO now reads the offset; save it with `SETTINGS → SET OFFSETS` (Section 2.2). The subroutines in A.4 read that saved offset themselves, so there is nothing to copy into them.
3. **Trust test:** Draw a Sharpie `+` anywhere on the scrap.
4. Press `LB + B` to enter **Laser Mode** (message `MODE: LASER`). Jog the **laser crosshair** onto your Sharpie `+` and press `LB + Start` (message `Zeroed X & Y under LASER`).
5. Press `LB + A` and watch Z lift, then the **torch nozzle** drive over and stop dead-center on your Sharpie `+`. Press `LB + B` to bring the laser back over it. Repeat a couple of times.
6. **Torch Mode check:** With the torch on the `+`, press `LB + Start` (message `Zeroed X & Y under TORCH`). The DRO should stay at `X0 Y0` — zeroing in Torch Mode does not shift anything.
7. Because the laser is mounted **dead-vertical**, the offset stays the same on 16-gauge sheet and 1/2" plate.

### A.4 Step-by-Step Setup
**Step 1 — Let your user account read the controller (`udev` rule).** Linux only lets members of the `input` group read game controllers by default. Create a small rule file:

```bash
sudo nano /etc/udev/rules.d/99-gamepad.rules
```

*Opens (or creates) the rule file `99-gamepad.rules` in the system device-rule folder, using the `nano` editor with administrator rights.* Paste this single line, then save with `Ctrl+O`, `Enter`, and exit with `Ctrl+X`:

```text
SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_INPUT_JOYSTICK}=="1", GROUP="input", MODE="0660"
```

*This matches only joystick/gamepad event devices and gives the `input` group read/write access to them; other devices are untouched.*

```bash
sudo usermod -aG input $USER
sudo udevadm control --reload-rules && sudo udevadm trigger
```

*The first line adds your user to the `input` group (log out and back in for it to apply). The second line makes `udev` reload its rules and re-apply them to devices already plugged in, so no reboot is needed.*

**Step 2 — Find the controller's exact name and test it.** Plug in the dongle, turn the controller on, then:

```bash
grep -E '^(N|H):' /proc/bus/input/devices
ls -l /dev/input/by-id/
```

*The first command lists every input device Linux sees: `N:` lines are names and `H:` lines show which `/dev/input/event*` belongs to each. The second lists stable device links by name. Look for the controller (e.g., a name containing `X05`) and note a distinctive part of its name.*

```bash
sudo apt install evtest
sudo evtest
```

*Installs `evtest`, then lets you pick the controller by number and watch live events while you move sticks and press buttons. Confirm the names: left stick `ABS_X` / `ABS_Y`, right stick up/down `ABS_RY`, `LB` = `BTN_TL`, `RB` = `BTN_TR`, `Back` = `BTN_SELECT`. Press `Ctrl+C` to quit. Also note whether pushing a stick **up** gives a negative value (normal for gamepads).*

**Step 3 — Tell LinuxCNC where the subroutines are, and add the button commands to the `.ini` file.** Close LinuxCNC and open your machine's `.ini` (e.g., `~/linuxcnc/configs/<machine>/<machine>.ini`).

```bash
mkdir -p ~/linuxcnc/nc_files/subroutines
```

*Creates the folder that will hold the five small subroutine files (`-p` means "don't complain if it already exists").*

In the `[RS274NGC]` section, add the new folder to `SUBROUTINE_PATH` (keep what is already there, separated by colons):

```ini
[RS274NGC]
SUBROUTINE_PATH = ./:../../nc_files:~/linuxcnc/nc_files/subroutines
```

*`SUBROUTINE_PATH` is the list of folders LinuxCNC searches when a program or MDI command calls a subroutine stored in its own file, such as `o<zero_x> call`. Adding the new folder lets the gamepad buttons find the files from Step 4 no matter which configuration folder LinuxCNC starts from.*

Then add a `[HALUI]` section (or add these lines to it if it already exists). Each `MDI_COMMAND` is numbered in order, starting at `00`:

```ini
[HALUI]
# 00 = LB + X     : Zero X under the active torch / laser
MDI_COMMAND = o<zero_x> call
# 01 = LB + Y     : Zero Y under the active torch / laser
MDI_COMMAND = o<zero_y> call
# 02 = LB + Start : Zero X and Y under the active torch / laser
MDI_COMMAND = o<zero_xy> call
# 03 = LB + A     : Safe-Z, torch nozzle onto work (0, 0), Torch Mode
MDI_COMMAND = o<goto_torch> call
# 04 = LB + B     : Safe-Z, laser crosshair onto work (0, 0), Laser Mode
MDI_COMMAND = o<goto_laser> call
```

*Each line tells `halui` which G-code to run when the matching button pin turns on. `o<name> call` runs the subroutine in the file `name.ngc`. The actual moves and offsets live in those files, so the `.ini` stays short and the offsets are edited in one place.*

**Step 4 — Create the five subroutine files.** Each file goes in `~/linuxcnc/nc_files/subroutines/` and must have the same name as the subroutine it contains. Lines in parentheses are comments; `(MSG, ...)` shows a message on the QtPlasmaC screen.

```ngc
(file goto_torch.ngc - LB + A)
o<goto_torch> sub
#<u> = [[1 + #<_metric> * 24.4] / 25.4]
G53 G0 Z[[#<_ini[AXIS_Z]MAX_LIMIT> - 5.0] * #<u>]
G90 G0 X0 Y0
(MSG, MODE: TORCH - zeroing at nozzle)
o<goto_torch> endsub
M2
```

*`#<u>` is the unit-safe multiplier: `1` in mm mode, `1/25.4` in inch mode (`#<_metric>` is `1` in `G21` and `0` in `G20`). `G53 G0 Z[[#<_ini[AXIS_Z]MAX_LIMIT> - 5.0] * #<u>]` lifts Z to 5 mm below the `[AXIS_Z] MAX_LIMIT` before any X/Y motion, so the move stays inside the Z limits on the simulator and on the table, and so the nozzle never drags across the plate. `G90 G0 X0 Y0` then puts the torch nozzle on work `(0, 0)`. `M2` marks the end of the file.*

```ngc
(file goto_laser.ngc - LB + B)
o<goto_laser> sub
#<u> = [[1 + #<_metric> * 24.4] / 25.4]
G53 G0 Z[[#<_ini[AXIS_Z]MAX_LIMIT> - 5.0] * #<u>]
M66 E0 L0
#<offx> = #5399
M66 E1 L0
#<offy> = #5399
G90 G0 X[#<offx> * #<u>] Y[#<offy> * #<u>]
(MSG, MODE: LASER - zeroing at laser crosshair)
o<goto_laser> endsub
M2
```

*Same safe Z lift first. `M66 E0 L0` and `M66 E1 L0` read the saved `[LASER_OFFSET]` X and Y, in mm, from `motion.analog-in-00` and `motion.analog-in-01`. The X/Y move sends the **torch** to that saved laser offset, which puts the **laser crosshair** on work `(0, 0)`. You do not edit these files when the offset changes: save the new offset with **`SETTINGS → SET OFFSETS`**, and the subroutines use it.*

```ngc
(file zero_x.ngc - LB + X)
o<zero_x> sub
#<u> = [[1 + #<_metric> * 24.4] / 25.4]
M66 P0 L0
#<lasermode> = #5399
o100 if [#<lasermode> EQ 1]
  M66 E0 L0
  G10 L20 P0 X[#5399 * #<u>]
  (MSG, Zeroed X under LASER)
o100 else
  G10 L20 P0 X0
  (MSG, Zeroed X under TORCH)
o100 endif
o<zero_x> endsub
M2
```

```ngc
(file zero_y.ngc - LB + Y)
o<zero_y> sub
#<u> = [[1 + #<_metric> * 24.4] / 25.4]
M66 P0 L0
#<lasermode> = #5399
o100 if [#<lasermode> EQ 1]
  M66 E1 L0
  G10 L20 P0 Y[#5399 * #<u>]
  (MSG, Zeroed Y under LASER)
o100 else
  G10 L20 P0 Y0
  (MSG, Zeroed Y under TORCH)
o100 endif
o<zero_y> endsub
M2
```

```ngc
(file zero_xy.ngc - LB + Start)
o<zero_xy> sub
#<u> = [[1 + #<_metric> * 24.4] / 25.4]
M66 P0 L0
#<lasermode> = #5399
o100 if [#<lasermode> EQ 1]
  M66 E0 L0
  #<offx> = #5399
  M66 E1 L0
  #<offy> = #5399
  G10 L20 P0 X[#<offx> * #<u>] Y[#<offy> * #<u>]
  (MSG, Zeroed X & Y under LASER)
o100 else
  G10 L20 P0 X0 Y0
  (MSG, Zeroed X & Y under TORCH)
o100 endif
o<zero_xy> endsub
M2
```

*How the zero files work: `M66 P0 L0` reads digital input 0 immediately (`L0` = no waiting) and stores it in `#5399`. That input is wired in Step 5 to the mode latch, so `#5399` is `1` in Laser Mode and `0` in Torch Mode. In Laser Mode the file runs `G10 L20 P0` with the saved laser offset, putting zero under the laser; in Torch Mode it runs `G10 L20 P0` with `0`, putting zero under the nozzle. In Laser Mode the offset comes from the saved `[LASER_OFFSET]`: `M66 E0 L0` reads X from `motion.analog-in-00` and `M66 E1 L0` reads Y from `motion.analog-in-01`, both in mm. The mode is saved in `#<lasermode>` first, because each `M66` writes `#5399`. **Do not type the offset into these files.** The `o100` labels only mark the if/else block inside each file.*

**Step 5 — Enable `gamepad_postgui.hal`.** `setup-pack/install-pack.sh` already copies the ready-made `gamepad_postgui.hal` into the configuration folder, but leaves it unloaded, because `loadusr -W hal_input` stops LinuxCNC from starting if the controller dongle is not plugged in. It also installs `arcrunner_postgui.hal` and loads it with `POSTGUI_HALFILE = arcrunner_postgui.hal`. To enable the gamepad, close LinuxCNC and, in the `.ini` `[HAL]` section, add `POSTGUI_HALFILE = gamepad_postgui.hal` **after** the existing `POSTGUI_HALFILE` lines, and in particular **after** `POSTGUI_HALFILE = arcrunner_postgui.hal`, because the gamepad file uses the mode latch that `arcrunner_postgui.hal` creates. Check that the controller name in the first block matches your controller (Step 2). The blocks below are the contents of `gamepad_postgui.hal`, for reference. In HAL, a line starting with `#` is a comment.

**Shared Torch/Laser mode latch:** `arcrunner_postgui.hal` owns the shared mode latch (`arcrunner.mode`) and is the only file that drives `motion.digital-in-00`. The touchscreen slot 14 **`TORCH MODE`** / **`LASER MODE`** button toggles that latch, and gamepad `LB + A` / `LB + B` force it to Torch or Laser Mode, so the touchscreen button, its label and the gamepad stay in sync.

```hal
# --- Gamepad: read the controller -------------------------------------
loadusr -W hal_input -KRAL "X05"
```

*Starts `hal_input`, which turns controller buttons and sticks into HAL pins. `-W` makes LinuxCNC wait until it is ready; `-KRAL` asks for keys, relative axes, absolute axes, and LEDs. `"X05"` is matched against the device name — replace it with the distinctive part of your controller's name from Step 2. Because it is the first (only) `hal_input` device, its pins are named `input.0.…`. The dongle must be plugged in before LinuxCNC starts, or startup stops with an error.*

```hal
# --- Gamepad: helper components ---------------------------------------
loadrt mux4     names=joy.speed-mux
loadrt and2     names=joy.zero-x,joy.zero-y,joy.zero-xy,joy.goto-torch,joy.goto-laser
loadrt deadzone names=joy.dz-x,joy.dz-y,joy.dz-z
loadrt scale    names=joy.inv-y,joy.inv-z

addf joy.speed-mux   servo-thread
addf joy.dz-x        servo-thread
addf joy.dz-y        servo-thread
addf joy.dz-z        servo-thread
addf joy.inv-y       servo-thread
addf joy.inv-z       servo-thread
addf joy.zero-x      servo-thread
addf joy.zero-y      servo-thread
addf joy.zero-xy     servo-thread
addf joy.goto-torch  servo-thread
addf joy.goto-laser  servo-thread
```

*Loads the helper blocks: `mux4` picks one of four jog speeds, each `and2` requires two buttons at once (`LB` plus a button), each `deadzone` ignores tiny stick movements around center, and each `scale` flips a stick's direction. The mode memory is not created here: it is the shared latch in `arcrunner_postgui.hal`. `addf` tells LinuxCNC to run each block every servo cycle; without it the block does nothing.*

```hal
# --- Dead-man speed selection (LB = slow, RB = fast) ------------------
setp joy.speed-mux.in0 0
setp joy.speed-mux.in1 500
setp joy.speed-mux.in2 5000
setp joy.speed-mux.in3 500
net joy-lb    input.0.btn-tl => joy.speed-mux.sel0
net joy-rb    input.0.btn-tr => joy.speed-mux.sel1
net joy-speed joy.speed-mux.out => halui.axis.jog-speed
```

*Sets the four speeds in mm/min: `0` when no bumper is held, `500` (`20 IPM`) with `LB` only, `5000` (`200 IPM`) with `RB` only, and `500` if both are held (slow wins). The bumper signals go to the selector, and the chosen speed feeds `halui.axis.jog-speed`, the speed LinuxCNC uses for analog jogging. With speed `0`, the sticks cannot move anything.*

```hal
# --- Sticks: deadband, direction, analog jog --------------------------
setp joy.dz-x.threshold 0.08
setp joy.dz-y.threshold 0.08
setp joy.dz-z.threshold 0.08
setp joy.inv-y.gain -1
setp joy.inv-z.gain -1

net joy-x-raw input.0.abs-x-position  => joy.dz-x.in
net joy-x     joy.dz-x.out            => halui.axis.x.analog

net joy-y-raw input.0.abs-y-position  => joy.dz-y.in
net joy-y-dz  joy.dz-y.out            => joy.inv-y.in
net joy-y     joy.inv-y.out           => halui.axis.y.analog

net joy-z-raw input.0.abs-ry-position => joy.dz-z.in
net joy-z-dz  joy.dz-z.out            => joy.inv-z.in
net joy-z     joy.inv-z.out           => halui.axis.z.analog
```

*A `threshold` of `0.08` means stick movement within `±0.04` of center reads as exactly zero, so a resting stick never creeps. Gamepads normally report **up** as negative, so `gain -1` flips the left stick's Y and the right stick's up/down, making push-up jog `Y+` and `Z+`. If Step 2 showed up as positive on your controller, change that gain to `1`. The left stick drives X and Y; the right stick's vertical axis drives Z. Each `halui.axis.*.analog` input is a fraction from `−1` to `+1` of the jog speed chosen above.*

```hal
# --- LB-gated zeroing buttons -----------------------------------------
net joy-lb         => joy.zero-x.in0
net joy-btn-x      input.0.btn-x     => joy.zero-x.in1
net joy-zero-x     joy.zero-x.out    => halui.mdi-command-00

net joy-lb         => joy.zero-y.in0
net joy-btn-y      input.0.btn-y     => joy.zero-y.in1
net joy-zero-y     joy.zero-y.out    => halui.mdi-command-01

net joy-lb         => joy.zero-xy.in0
net joy-btn-start  input.0.btn-start => joy.zero-xy.in1
net joy-zero-xy    joy.zero-xy.out   => halui.mdi-command-02
```

*Each `and2` turns on only when **both** `LB` (`joy-lb`) and its button are pressed, so a bare `X`, `Y`, or `Start` press does nothing. `LB + X`, `LB + Y`, and `LB + Start` run commands `00`–`02`, which call the zeroing subroutines. Those subroutines decide for themselves whether to apply the laser offset, based on the mode.*

```hal
# --- LB + A / LB + B: shuttle moves and shared mode latch -------------
net joy-lb          => joy.goto-torch.in0
net joy-btn-a       input.0.btn-a      => joy.goto-torch.in1
net joy-goto-torch  joy.goto-torch.out => halui.mdi-command-03
net joy-goto-torch  => arcrunner-force-torch

net joy-lb          => joy.goto-laser.in0
net joy-btn-b       input.0.btn-b      => joy.goto-laser.in1
net joy-goto-laser  joy.goto-laser.out => halui.mdi-command-04
net joy-goto-laser  => arcrunner-force-laser

# --- Back / Select: pause ---------------------------------------------
net joy-pause input.0.btn-select => halui.program.pause
```

*`LB + A` turns on `joy.goto-torch`, which both runs command `03` (`goto_torch.ngc`) and forces the shared latch to Torch Mode through `arcrunner-force-torch`. `LB + B` turns on `joy.goto-laser`, which runs command `04` (`goto_laser.ngc`) and forces the latch to Laser Mode through `arcrunner-force-laser`. The latch (`arcrunner.mode`, created by `arcrunner_postgui.hal`) keeps its value after the buttons are released, and the touchscreen `TORCH MODE` / `LASER MODE` button toggles the same latch. `arcrunner_postgui.hal` connects the latch to `motion.digital-in-00`, the LinuxCNC input that `M66 P0` reads, so the zeroing subroutines can see the mode. Do not connect anything else to `motion.digital-in-00` here, because a HAL input pin can only have one writer. QtPlasmaC uses `motion.digital-in-03` for material-change confirmation, so leave that one alone; if `motion.digital-in-00` is already connected to something else in your config (check with `halcmd show pin motion.digital-in`), use a free input number and change `P0` in the three zero files to match. The mode memory starts at `0` (Torch Mode) every time LinuxCNC starts. `Back` / `Select` pauses a running program with no modifier. Nothing is connected to Cycle Start.*

**Step 6 — Check the pin names, then test safely.** Start LinuxCNC with the dongle plugged in. In a terminal:

```bash
halcmd show pin input.0
halcmd show pin arcrunner.mode
```

*The first command lists the pins `hal_input` created. Confirm `input.0.btn-tl`, `btn-tr`, `btn-a`, `btn-b`, `btn-x`, `btn-y`, `btn-start`, `btn-select`, `abs-x-position`, `abs-y-position`, and `abs-ry-position` exist; if your controller names one differently (some report the right stick's vertical axis as `abs-rz`), change that name in `gamepad_postgui.hal`. The second shows the shared mode latch: `out` should be `FALSE` at startup, `TRUE` after `LB + B`, and `FALSE` again after `LB + A`.*

For the first test, turn the **plasma cutter off**, home the machine, and check: sticks alone do nothing; `LB` + left stick creeps X/Y in the expected directions; `RB` + stick moves fast; `LB` + right stick moves Z; `LB + A` and `LB + B` lift Z before moving X/Y. Then run the Sharpie `+` trust test from A.3.

---

## Appendix B: Future Rotary Pipe Cutter (A-Axis)

The torch overhang past the water pan was built so a **removable rotary pipe chuck** can be mounted there later. This appendix reserves the wiring for it and explains how the software would switch between flat-sheet cutting and pipe cutting. Nothing here needs to be installed for normal plate cutting.

### B.1 Mechanical & Capacity Overview

- **Mounting:** a removable rotary chuck bolts into the **torch overhang zone** past the water pan, so the pipe turns under the torch while the gantry moves along the pipe (X) and the torch height (Z) follows the pipe surface.
- **Capacity:** the overhang is planned to handle **at least 6" diameter pipe**. The Hypertherm Powermax 45XP cuts 6" Schedule 40 pipe wall (`7.1 mm` / `0.280 in`) and Schedule 80 wall (`11.0 mm` / `0.432 in`) — check the cut charts in Section 5 for the matching speed and pierce settings.
- **Motor:** the Mesa 7I76E has **five** step/dir channels, and only four are used (`X`, `Y1`, `Y2`, `Z`). The fifth, `STEPGEN4`, is free for the rotary **A-axis** motor.

### B.2 Reserved 7I76E Pins

| 7I76E Screw | Signal | Reserved For |
|---|---|---|
| `TB3-2` / `TB3-3` | `STEP4−` / `STEP4+` | A-axis ClearPath step input (`S−` / `S+`) |
| `TB3-4` / `TB3-5` | `DIR4−` / `DIR4+` | A-axis ClearPath direction input (`D−` / `D+`) |
| `TB6-23` | `OUT6` | A-axis ClearPath `Enable+` (Pin 4). Its `Enable−` (Pin 8) joins the shared `Enable−` return through `K_ESTOP` Contact 1, the same as Z, X, and Y1+Y2, so E-Stop also kills the rotary motor. |
| `TB6-12` | `IN11` | A-axis ClearPath `HLFB` (or a rotary home sensor) |

These screws stay **unused spares** until the rotary attachment is added, so the Appendix F wiring diagrams remain accurate as drawn. Section 7 marks the same rows as reserved.

### B.3 Cabinet Bulkhead Pre-Wiring (Plug-and-Play Future-Proofing)

When the control cabinet is built, a single sealed **8-pin circular bulkhead connector** (for example a GX20 8-pin) or a **shielded RJ45 panel-mount jack** can be mounted on the outside of the cabinet and pre-wired to the reserved pins. Later, the rotary chuck just plugs in — no need to reopen the cabinet. Eight conductors are needed: four step/dir, two HLFB, and two Enable.

Use the same **shielded Cat7 telco-pair color mapping** as the other axis cables (Section 7.4):

| Bulkhead Pin | Cat7 Pair / Color | Signal | Cabinet End Lands On | Rotary ClearPath Pin |
|---|---|---|---|---|
| 1 | Pair 1 — `Blue` | `HLFB+` | `+24 V` field busbar | Pin 1 (`HLFB+`) |
| 2 | Pair 2 — `Orange` | `STEP+` | `TB3-3` (`STEP4+`) | Pin 2 (`S+`) |
| 3 | Pair 3 — `Green` | `DIR+` | `TB3-5` (`DIR4+`) | Pin 3 (`D+`) |
| 4 | Pair 4 — `Brown` | `Enable+` | `TB6-23` (`OUT6`) | Pin 4 (`ENA+`) |
| 5 | Pair 1 — `White-Blue` | `HLFB−` | `TB6-12` (`IN11`) | Pin 5 (`HLFB−`) |
| 6 | Pair 2 — `White-Orange` | `STEP−` | `TB3-2` (`STEP4−`) | Pin 6 (`S−`) |
| 7 | Pair 3 — `White-Green` | `DIR−` | `TB3-4` (`DIR4−`) | Pin 7 (`D−`) |
| 8 | Pair 4 — `White-Brown` | `Enable−` | Shared `Enable−` return through `K_ESTOP` Contact 1 | Pin 8 (`ENA−`) |

*The bulkhead pin numbers above follow the 8-pin Molex order used on the ClearPath control cable (`Pins 1–4 = +`, `Pins 5–8 = −`). If you choose a different connector, keep the same eight signals and colors and label the pins. Land the cable shield on cabinet earth at the cabinet end only.*

### B.4 Dual-Launcher Workflow (`ArcRunner` vs. `ArcRunner Rotary`)

**Why two desktop icons instead of a live toggle:** LinuxCNC reads the machine layout once, at startup — the kinematics (`[KINS]`), the number of motor joints (`JOINTS` = `4` or `5`), and which HLFB inputs are watched for faults. A live button cannot add a fifth motor to a running configuration. Two icons are the simple, reliable way to switch.

- **`ArcRunner`** (flat sheet, `XYYZ`): 4 motors. It ignores the unplugged rotary chuck, so a missing rotary motor never trips an HLFB fault during normal plate cutting.
- **`ArcRunner Rotary`** (pipe, `XYYZA`): adds the 5th joint (`A`, in degrees) on `STEPGEN4`, `OUT6`, and `IN11`. QtPlasmaC then shows the `A` DRO, and the `[` / `]` keys jog `A`.

Each icon starts LinuxCNC with its own `.ini` file in the **same** configuration folder (`arcrunner.ini` and `arcrunner_rotary.ini`). Both point to the same material table, `qtplasmac_custom.qss` theme, `subroutines/`, and user buttons, so a cut-chart change saved in one shows up in the other. Switching takes a few seconds: press **`EXIT`**, then tap the other icon.

**Step 1 — Copy the flat-sheet configuration.** With LinuxCNC closed, copy your working `.ini` and `.hal` to rotary versions in the same folder, then edit only the copies:

```bash
cd ~/linuxcnc/configs/<machine>
cp arcrunner.ini arcrunner_rotary.ini
cp arcrunner.hal arcrunner_rotary.hal
```

*Makes a separate rotary copy of the settings file and the HAL wiring file, so the flat-sheet setup stays untouched. Replace `<machine>` with your configuration folder name.*

**Step 2 — Tell the rotary `.ini` about the fifth axis.** In `arcrunner_rotary.ini`:

```ini
[KINS]
KINEMATICS = trivkins coordinates=XYYZA kinstype=BOTH
JOINTS = 5

[TRAJ]
COORDINATES = X Y Z A
ANGULAR_UNITS = degree
```

*`coordinates=XYYZA` lists the axes in joint order: joints 0–3 stay `X, Y1, Y2, Z`, and joint 4 becomes `A`. `kinstype=BOTH` keeps both joint and world jogging modes available, as on the flat-sheet setup. `JOINTS = 5` tells LinuxCNC to control five motors. `COORDINATES` lists the axes shown on screen, and `ANGULAR_UNITS = degree` makes `A` values degrees. Also point the rotary `.ini`'s `[HAL] HALFILE` at `arcrunner_rotary.hal`.*

**Step 3 — Add the A-axis settings.**

```ini
[AXIS_A]
TYPE = ANGULAR
MAX_VELOCITY = 60
MAX_ACCELERATION = 300

[JOINT_4]
TYPE = ANGULAR
STEP_SCALE = 44.4444
```

*`TYPE = ANGULAR` marks `A` as a rotary axis measured in degrees. The speed and acceleration values are placeholders in degrees per second — tune them to the rotary drive. `STEP_SCALE` is the number of step pulses per degree:*

**`STEP_SCALE = (motor_steps_per_rev × total_gear_ratio) / 360`**

*Worked example: a ClearPath set to `1600 steps/rev` (Section 8) through a `10:1` gearbox gives `(1600 × 10) / 360 = 44.444` steps per degree. With no gearbox (`1:1`) it would be `1600 / 360 = 4.444`. Copy the remaining `[JOINT_4]` step timing, limits, and homing lines from an existing joint and adjust them for the rotary.*

*`WRAPPED_ROTARY = 1` is optional and makes an angular axis work in `0`–`359.999` degrees. Leave it **off** for pipe cutting unless you have tested it, because wrapping changes how `A` moves between angles and could rotate the pipe the short way through a cut.*

**Step 4 — Wire the fifth motor in `arcrunner_rotary.hal`.** Copy the step/dir, Enable, and HLFB lines used for an existing axis, and change them to `stepgen.04` (the fifth step generator), `OUT6`, and `IN11`, with joint 4. Keep the flat-sheet `arcrunner.hal` unchanged so it never expects the rotary motor.

**Step 5 — Create the second desktop icon.** Save this as `~/Desktop/ArcRunner-Rotary.desktop`:

```ini
[Desktop Entry]
Type=Application
Name=ArcRunner Rotary
Comment=Pipe cutting with the rotary A-axis
Exec=linuxcnc /home/torban/linuxcnc/configs/<machine>/arcrunner_rotary.ini
Icon=/home/torban/linuxcnc/configs/<machine>/arcrunner-icon.png
Terminal=false
```

*A `.desktop` file is a desktop shortcut. `Name` is the label under the icon, `Exec` is the command it runs — LinuxCNC with the rotary `.ini` — and `Icon` reuses the ArcRunner icon. `Terminal=false` means no terminal window opens. Make it executable (`chmod +x ~/Desktop/ArcRunner-Rotary.desktop`) and allow launching if the desktop asks. Make the matching flat-sheet icon point at `arcrunner.ini`.*

### B.5 LightBurn Rotary Workflow

LightBurn has a built-in **Rotary Setup** (`Laser Tools → Rotary Setup`, `Ctrl+Shift+R`):
1. Choose the **Chuck** rotary type and turn **Enable Rotary** on.
2. Set **Rotary Axis** to **`A Axis`**, so rotation is written as `A` moves and the gantry `Y` stays free.
3. Enter the pipe's **outside diameter (OD)**. LightBurn uses it to convert the flat drawing into rotation around the pipe, so re-measure it for every different pipe size.
4. Draw the unwrapped saddle, notch, slot, or hole pattern flat in 2D, as if the pipe surface were rolled out.
5. **Filter Limitation (Rotary Not Yet Supported by `kerf_core.py`):** ArcRunner's LightBurn filter (`custom_filter.py` / `kerf_core.py`) only parses `X`, `Y`, `I`, and `J` and rewrites the file, so any `A`-axis moves in a LightBurn rotary export are **dropped**. The current filter does not support rotary exports and will need to be extended or bypassed (for example, by disabling `custom_filter.py` in the separate `ArcRunner Rotary` config) before this LightBurn rotary workflow is usable.
6. Before cutting steel, run a dry test with the torch off and confirm one full turn reads `360` degrees on the `A` DRO.

**Round pipe vs. square tube:** round pipe is straightforward — the pattern wraps around with `X`/`A` motion while Z probing and THC follow the surface. Square tube is harder: the torch must stay square to each flat face and slow down or re-orient at the corners, which needs corner-speed planning or 4-axis CAM. Treat square tube as a later project.

---

## Appendix C: Optional Upgrade — ClearPath HLFB Measured Torque (PWM) in LinuxCNC

Your Day-1 configuration (Section 8 and Section 11.3) **already sets every ClearPath-SD motor's HLFB output to `ASG-Position with Measured Torque` at `45 Hz`** on `7I76E TB6-6`–`TB6-9` (`IN5`–`IN8`), decoded in real time by `clearpath_rehome.comp`.

If you want live per-axis motor load/torque gauges inside QtPlasmaC, **no MSP changes, no rewiring, and no extra HAL components are required**:
1. **Signal Meaning (`45 Hz` carrier sampled at `1 kHz` ≈ 22 samples/cycle):**
   - **`5%–95%` duty cycle:** Proportional to real-time motor torque load while moving (`50%` = zero torque, `5%` = full negative torque, `95%` = full positive torque).
   - **Steady `100%` (`HIGH`):** Motor stationary/in-position, or hardstop detected during homing.
   - **Steady `0%` (`LOW` > 65 ms):** Motor disabled or faulted (`clearpath_rehome` trips `joint.N.amp-fault-in` automatically).
2. **Live Telemetry Pins Already Available:** `clearpath_rehome.comp` continuously publishes smoothed per-axis HLFB duty cycle on `clearpath-rehome.0.x-duty`, `clearpath-rehome.0.y1-duty`, `clearpath-rehome.0.y2-duty`, and `clearpath-rehome.0.z-duty`. Simply connect those four float pins to QtPlasmaC PyVCP or QtVCP bar gauges in your postgui HAL file if you ever want live torque meters on screen.

---

## Appendix D: Optional Pressurized Sub-Tank Water-Table Level Control

Even with 3-channel sequential ClearPath Enable wired on `TB6-18`–`TB6-20`, your Mesa 7I76E still has **23 spare 24 V inputs** and **12 spare 24 V outputs** available—plenty of room to add an air-pressurized sub-tank that raises and lowers the water level cleanly with **no sludge-clogged water pump**.


### Water Table Fill Volume Quick Reference (Metric / Imperial)

Full geometry, displacement and air-gap details are in Section 1, *Water Table Dimensions, Displacement & Fill Volume*.

| Item | 4'×4' ArcRunner (Measured) | 5'×10' (Area-Scaled Estimate) |
|---|---|---|
| **Pan** | `1359 × 1359 mm` (`53.5" × 53.5"`), `78 mm` (`3.07"`) deep, plus `25.4 mm` (`1"`) center drain drop | Same `78 mm` depth; scaled by area `2.87×`–`3.125×` |
| **Slats / holders** | `17×` 3/16" (`4.73 mm`) slats, tops `88.9 mm` (`3.5"`) above floor; `3×` slotted `3" × 3" × 7 mm` angle rails | Not yet measured |
| **Working fill** (`10–15 mm` below rim) | **`~121–130 L`** (`32.0–34.3 US gal` / `26.6–28.5 Imp gal`) | **`~350–405 L`** (`92–107 US gal` / `77–89 Imp gal`) |
| **Working-fill water weight** | **`~121–130 kg`** (`267–287 lbs`) | **`~350–405 kg`** (`770–893 lbs`) |
| **Brimful** (`78 mm`) | **`~147 L`** (`38.8 US gal` / `32.3 Imp gal`), `~147 kg` (`324 lbs`) | **`~420–460 L`** (`111–122 US gal` / `92–101 Imp gal`), `~420–460 kg` (`926–1,014 lbs`) |
| **Wet bed load** (water + slats & rails) | `~220–230 kg` (`~485–505 lbs`) at working fill; slats & rails `~99 kg` (`~218 lbs`) | — |
| **Target air gap (45XP)** | `16–21 mm` (`5/8"–13/16"`) below underside of sheet | Same air gap |
| **Recommended sub-tank** | **45–55 US gal (`~170–210 L`)** | **120–150 US gal (`~450–570 L`)**, single tank or linked drums |
| **Evaporation reserve** | `~20–30 L` (`5–8 US gal`) extra in the sub-tank (15–25% above working fill) | 15–25% above working fill |
| **Connecting hose** | `~1–2 L` — inconsequential | `~1–2 L` — inconsequential |

### Recommended Pneumatic & Electrical Architecture
- **Hold-to-Adjust Analog Level Control (2× `2/2` Normally-Closed 24 V DC Solenoid Valves):**
  - **`TB6-21` (`OUT4`) — `WATER UP` (Pressurize / Fill Valve):** Hold the touchscreen button to admit low-pressure air into the sub-tank, smoothly raising the water in the pan to any exact height you want. Release the button and both NC valves close, locking tank pressure to hold the water right at that level.
  - **`TB6-22` (`OUT5`) — `WATER DOWN` (Vent / Drain Valve):** Hold to vent air out of the sub-tank so gravity lowers the water to any height (or drains completely below the slats before cutting aluminum!). Release and it holds.
- **Pneumatic Safety (MANDATORY):**
  - Feed the `WATER UP` solenoid from a **dedicated low-pressure air regulator set to `5–10 PSI` (`0.35–0.70 bar`) maximum** — **NEVER** connect full shop air (`90–120 PSI`) to a water sub-tank!
  - Install a **`10–15 PSI` (`0.7–1.0 bar`) mechanical safety pressure-relief valve** directly on the sub-tank.
  - Add small **flow-control needle valves** on both the air-in and vent ports to feather the rise/fall rate slowly and smoothly.
- **Max-Level Float Switch (`TB6-10` / `IN9`) in an External Sight-Glass Stilling Tube:**
  - Wire a 24 V float switch to `TB6-10` (`IN9`) as a **hard max-level overflow cutoff** in HAL (and optionally wire its NC contact physically in series with the `OUT4` Fill solenoid coil so the table can never overflow even if software glitches).
  - Mount the float switch inside a **clear vertical side sight-glass / stilling tube** tee'd off the side of the water pan **outside the plasma cut envelope** (vented at the top above the pan rim so its level matches the pan). This protects the float from the torch, blocks slag, damps water ripples, and doubles as an instant external visual water-level gauge!

### Automated Water-Level Drop on Job Finish (`AUTO DRAIN`) for Submerged Cutting
If you install the pressurized sub-tank above, adding an automatic water drop at the end of a cut job requires **zero extra hardware** beyond the existing `OUT5` (`TB6-22`) vent solenoid. Always trigger auto-drain on **job finish** (never between individual pierces/cuts, which would ruin cycle time).

**Recommended Method — HAL + QtPlasmaC `AUTO DRAIN` Toggle (Works on Every Job):**
Add the following to `custom.hal` (and pair with a QtPlasmaC toggle button named `AUTO DRAIN` so you can switch it off when running several small jobs back-to-back on the same sheet):

```hal
# Auto-Drain on Job Finish: falling edge of program-running -> gated by AUTO DRAIN toggle -> 25s vent pulse
loadrt edge     names=job-end-edge
loadrt and2     names=auto-drain-gate
loadrt oneshot  names=auto-drain-timer
loadrt or2      names=water-down-or

addf job-end-edge     servo-thread
addf auto-drain-gate  servo-thread
addf auto-drain-timer servo-thread
addf water-down-or    servo-thread

setp job-end-edge.in-edge           TRUE   # TRUE = trigger on falling edge (job stops running)
setp auto-drain-timer.width         25.0   # Vent duration in seconds (tune with vent needle valve)
setp auto-drain-timer.rising        TRUE
setp auto-drain-timer.falling       FALSE
setp auto-drain-timer.retriggerable FALSE

net prog-running      <= halui.program.is-running => job-end-edge.in
net prog-end-pulse    <= job-end-edge.out         => auto-drain-gate.in0
# Connect your QtPlasmaC AUTO DRAIN toggle button pin to auto-drain-gate.in1:
# net auto-drain-en   <= qtplasmac.auto_drain_btn => auto-drain-gate.in1
net auto-drain-trig   <= auto-drain-gate.out      => auto-drain-timer.in

net auto-drain-active <= auto-drain-timer.out     => water-down-or.in0
# Connect your manual WATER DOWN button pin to water-down-or.in1:
# net water-down-man  <= qtplasmac.water_down_btn => water-down-or.in1
net water-down-valve  <= water-down-or.out        => hm2_7i76e.0.7i76.0.0.output-05  # TB6-22 (OUT5)
```

- **Stopping Right Below the Slats:** Either tune `auto-drain-timer.width` (e.g., `20–30 s`) against your vent needle valve, or add an optional **low-level float switch** on `TB6-11` (`IN10`) inside the same external sight-glass tube to stop venting right below the slats.
- **Note on LightBurn End G-Code (`M64 P0` / `M65 P0`):** This alternative does **not** work with the ArcRunner LightBurn filter (`custom_filter.py` / `kerf_core.py`), because the filter rebuilds LightBurn exports and discards custom End G-Code commands. Use the HAL `AUTO DRAIN` method above for LightBurn jobs (custom `M64 P0` / `G4 P20` / `M65 P0` End G-Code only runs in non-LightBurn files that bypass the filter).

> **Submerged Cutting Notes (Powermax 45XP):**
> - **Mild Steel & Stainless Steel ONLY:** **Never** cut aluminum submerged—hydrogen gas becomes trapped beneath the plate and can detonate. Always drain the table below the slats before cutting aluminum.
> - **Shallow Water Depth:** Keep water shallow over the top of the plate — roughly **`6–12 mm` (`1/4–1/2 in`)** maximum — so the 45XP's air stream clears the puddle cleanly at pierce. Your mechanical **Z float switch (`IN1`)** is a major advantage here because water will not false-trigger it the way ohmic sensing does.

---

## Appendix E: Commissioning & First-Cut Sign-Off Checklist

- [ ] **Jumper Audit Verified:** 7I76E `W3=UP` (`10.10.10.10`), `W13=RIGHT` (Diff Enc A), THCAD-10 `W1=UP`, `W3=IN` (`F/32`), Powermax 45XP DIP = `50:1`.
- [ ] **Power Isolation Verified:** 5 V Logic GND, 24 V Field 0 V, and 75 V Motor 0 V strictly separate; `1N4004` flyback diodes installed on `K_ESTOP` and `K1` (stripe → `A1`).
- [ ] **M720q Ready:** Debian 13 (Trixie) `PREEMPT-RT` + LinuxCNC 2.9.10 booted, BIOS C-states/SpeedStep disabled, `latency-test` Servo Thread jitter `< 50,000 ns`, `mesaflash --readhmid` passes.
- [ ] **ClearPath-SD Tuned:** All 4 motors firmware-updated via MSP v2.0.145, set to `1600 steps/rev`, **Manual Hardstop Homing (`User Seeks Home`, `Upon Every Enable`)**, **HLFB = `ASG-Position with Measured Torque` (`45 Hz`)**, loaded Auto-Tune completed, `.mtr` files backed up.
- [ ] **Calibration Complete:** Z leadscrew pitch measured & verified (`±0.05 mm` / `±0.002 in`), X/Y tape-measure verified over `1000 mm` (`39.37 in`), THCAD-10 `0V`/`FS` sticker values entered, Float Switch Travel measured with feeler gauge.
- [ ] **Dry-Run Safety & Rehoming Passed:** Physical mushroom E-Stop breaks `K_ESTOP`, all 4× ClearPath `Enable−` return, and `K1` (`ESTOP` on screen is indicator-only, `F1` does nothing); `clearpath_rehome.comp` installed and `clearpath_rehome.hal` loaded; `HOME ALL` (`Z → X → Y1+Y2`), two-press per-axis rehoming, Z-safety block (solo X/Y blocked when Z is unhomed or below `-5 mm`), and automatic unhoming on power loss/fault verified; both crash switches trip Breakaway; vertical 5 V laser `[LASER_OFFSET]` calibrated via `SETTINGS → SET OFFSETS` (example `X 0.0`, `Y -50.0 mm`); status-bar `JOB`, `DUTY`, and `TIP` readouts, `CUT SETUP` review, per-axis `GO` number pad, `PLASMA MACHINE` selector, and per-set tip-change prompts verified.
- [ ] **Workflow Ready:** Tailscale + Samba `\\plasma-table\nc_files` drop folder tested; LightBurn Custom GCode test square cut cleanly!

---

## Appendix F: Full-Page Physical Wiring Diagrams (Sheets 1–3)

The following **three full-page physical wiring diagrams** are printed **sideways on US Letter portrait pages** in this PDF (the top of each diagram faces the left binding edge — turn the binder 90° clockwise to read them; the standalone `Mesa_7I76E_Physical_Wiring_Diagram.pdf` stays 11×17 landscape for large-format printing). They (included directly in the PDF edition of this manual, and archived as `Mesa_7I76E_Physical_Wiring_Diagram.pdf` in `Plasma-Board/Firmware/LinuxCNC/`) provide exact screw-by-screw wiring, wire colors, and jumper orientations:
- **Sheet 1 of 3:** Mesa 7I76E Rev B & THCAD-10 Physical Jumper Audit & Power Wiring (`P3`, `TB1`, `W1`–`W13`, THCAD `W1`–`W5`)
- **Sheet 2 of 3:** Screw-by-Screw Motion & THC Wiring — `TB2` (4× ClearPath-SD) & `TB3` (THCAD-10 ↔ Powermax 45XP 50:1)
- **Sheet 3 of 3:** Screw-by-Screw 24 V Field I/O Wiring — `TB6`, 24 V DIN Busbars, `K_ESTOP` & `K1` Relays, and Always-On 5 V Crosshair Laser

---

## Revision History

| Version | Date | Summary of Changes |
|---|---|---|
| **v1.0** | 2026-12-26 | Initial dual metric/imperial setup, calibration & operator manual for 4'×4' table + Mesa 7I76E + THCAD-10 + ClearPath-SD + Powermax 45XP, with 3-page landscape physical wiring diagrams (Appendix D). |
| **v1.1** | 2026-12-26 | Updated OS target to Debian 13 (Trixie) PREEMPT-RT + LinuxCNC 2.9.10; split ClearPath Enable across `TB6-18`/`19`/`20` (`Z → X → Y1+Y2`) with `K_ESTOP` gating and `custom.hal` sequence; added shielded Cat7 telco-pair wiring map. |
| **v1.2** | 2026-12-26 | Added angled 5 V alignment laser calibration at `75 mm` (`3.0 in`) probe height with 1-click `LASER HEIGHT` button, pre-cut amp/water reminders (`[DRAIN WATER!]` + LightBurn `M0`), and Hypertherm 45XP consumable wear limits + `STATISTICS` tab workflow. |
| **v1.3** | 2026-12-26 | Added Appendix B: optional air-pressurized sub-tank water-table level control (`OUT4`/`OUT5` solenoids + `IN9` side sight-glass max float switch). |
| **v1.4** | 2026-12-26 | Added `AUTO DRAIN` automated job-finish water drop (`custom.hal` + LightBurn `M64`/`M65`) and Powermax 45XP submerged-cutting safety notes to Appendix B. |
| **v1.5** | 2026-12-26 | Added Section 8: Illustrated QtPlasmaC Touchscreen Interface & Operator Walkthrough (7 official screenshots), clarified 4'×4' + 45XP scope vs. separate 5'×10' build, and applied print-friendly white-background styling. |
| **v1.6** | 2026-12-26 | Replaced Section 8 screenshots with Torban's dot-matrix phosphor-green VM screens (4-flange array, paired User Buttons, Powermax 45XP material table); documented the 14-button paired layout in `<machine>.prefs` `[BUTTONS]` incl. `MM INCH`, `PARK` and unit-safe `G53` moves, hidden `OHMIC PROBE` toggle, and `setup-pack/install-pack.sh`; clarified the `LASER` button and out-of-boundary rule; made the **vertical** 5 V laser + `[LASER_OFFSET]` (`X 0.0`, `Y +50.0 mm` example) the primary alignment setup; added Debian 13 apt cleanup + XFCE dock tip, ClearPath per-axis `HOME` button note, and optional overhead PoE bed camera; added a single copy-paste block that removes the XFCE screensaver, screen lock, display sleep and system suspend, and enables LightDM auto-login. |
| **v1.7** | 2026-12-26 | Expanded every spare Mesa 7I76E screw (`TB2`, `TB3`, `TB4`, `TB5`, `TB6`) into its own full write-in row with light gray `Spare` labels and the pin's electrical rating from the Mesa 7I76E manual; marked the optional water-table pins (`TB6-10`/`IN9`, `TB6-11`/`IN10`, `TB6-21`/`OUT4`, `TB6-22`/`OUT5`); added Appendix D sheet cross-references beside each pinout table and cross-checked every pin against the wiring diagrams; rotated the three Appendix D wiring diagrams onto US Letter portrait pages (sideways, top toward the left binding edge) so the whole manual prints on one page size. |
| **v1.8** | 2026-12-26 | Replaced the five Section 8 tab screenshots (`MAIN`, `CONVERSATIONAL`, `PARAMETERS`, `SETTINGS`, `STATISTICS`) with Torban's new full-screen captures, with the floating `QtPlasmaC Sim` chip removed; documented the 17-button paired User Button layout — **`FULL SCREEN`** / **`EXIT`** on the top row, **`ARC MANUAL`** beside **`PARK`**, and **`QT MANUAL`** on its own bottom row; noted that `setup-pack/install-pack.sh` also installs the 4-second ArcRunner boot splash, the ArcRunner window/desktop icon, the `ArcRunner` window title, full-screen startup, and the `window_ctl.py` and `open_manual.py` helpers. |
| **v1.9** | 2026-12-26 | Added Appendix E: Wireless Gamepad / Xbox-Style Controller Jogging — 2.4 GHz dongle vs. Bluetooth, safety-first dead-man button map (`LB` slow / `RB` fast, left stick X/Y, right stick Z, `LB + X` / `LB + Y` / `LB + Start` laser-offset zero, `LB + A` torch on `(0, 0)`, `LB + B` laser on `(0, 0)`, `Back` pause, no Cycle Start), modal **Torch Mode** (`LB + A`) / **Laser Mode** (`LB + B`) zeroing remembered by a HAL `flipflop`, safe-Z lift (`G53 G0 Z-10 mm`) before each shuttle move, five small `.ngc` subroutines, laser-offset sign explanation with the Sharpie `+` trust test, and explained `udev`, `.ini` `[HALUI]` `MDI_COMMAND` 00–04, and `custom_postgui.hal` setup; noted that `torban_ca.qss` sets a `44px` minimum height on the bottom navigation tabs (`QTabBar::tab`) for easier touchscreen tapping, and that QtPlasmaC's directional jog arrows are fixed-size image assets (hence a handheld controller or wired MPG for frequent jogging). Appendix E is printed before Appendix D so the three wiring diagrams stay the last pages. |
| **v1.10** | 2026-12-27 | Added Appendix F: Future Rotary Pipe Cutter (A-Axis) — overhang-mounted removable chuck (6"+ pipe), reserved `STEPGEN4` (`TB3-2`–`TB3-5`), `OUT6` (`TB6-23`), and `IN11` (`TB6-12`), optional cabinet bulkhead pre-wiring with the shielded Cat7 telco-pair colors, the two-desktop-icon `ArcRunner` / `ArcRunner Rotary` launcher workflow with explained `[KINS]`, `[TRAJ]`, `[AXIS_A]`, `[JOINT_4]` and `.desktop` snippets, and the LightBurn Rotary workflow; marked those Section 2 `TB3`/`TB6` rows as Optional / Reserved (still unused spares, so the Appendix D diagrams stay accurate). Appendix F is printed before Appendix D so the wiring diagrams stay the last pages. New pagination: every numbered section and every appendix now starts at the top of a new page, and subsection headings are kept with the text that follows them. |
| **v2.0** | 2026-12-27 | Major Operator-First restructure (Daily Operation, Interface Walkthrough, Cut Charts & Troubleshooting moved to Part I; Wiring, ClearPath, OS/LinuxCNC Install & Commissioning in Part II; Appendices cleanly lettered A→F with Physical Wiring Diagrams last as Appendix F; every major section starts on a fresh page). Section and appendix numbers in the earlier rows of this table are the numbers used at the time of that revision. |
| **v2.1** | 2026-12-27 | Added water table geometry, displacement, fill-volume and water-weight tables: the measured 4'×4' pan (Section 1) plus a 5'×10' area-scaled estimate, with connecting-hose and sub-tank evaporation-reserve notes, and a quick-reference table in Appendix D. Synced Section 4, Section 11.2 and Appendix A with the current `setup-pack/`: dynamic-label **`UNITS MM`** / **`UNITS INCH`** (slot 14) and **`TORCH MODE`** / **`LASER MODE`** (slot 18) toggle buttons, the shared Torch/Laser mode latch in `arcrunner_postgui.hal`, `gamepad_postgui.hal` loading after it, and the 64×64 px phosphor-green touch jog buttons. |
| **v2.2** | 2026-12-27 | Corrected the sample `[LASER_OFFSET]` to `X 0.0`, `Y -50.0 mm`. A laser mounted `50 mm` in `+Y` from the torch is stored as `Y = -50.0`, because QtPlasmaC stores the machine move that brings the laser over the torch spot. Updated the matching examples in Section 2.2, the DRO table, Appendix A.3, Appendix A.4, and the checklist. The gamepad laser subroutines now read the saved `[LASER_OFFSET]` instead of hardcoded numbers. Also updated the `MAIN` screen documentation (Section 4.1) to the finished layout, with new TORCH MODE and LASER MODE screenshots and a control-by-control reference: `BOX FRAME` / `BAND FRAME` with the `TORCH` / `LASER` third line, `CHANGE TIP`, `SAFE PARK`, `GOTO HOME` and `UNITS MM` / `UNITS INCH` in the DRO bar, `LASER HEIGHT` removed, the `G-Code` drop folder instead of `LightBurn`, the laser crosshair in the preview, the laser framing out-of-bounds dialog (`USE TORCH` frames with the torch for that run only and leaves `LASER MODE` on), `arcrunner_frame_test.ngc` with `M190` material selection, the ArcRunner shutdown prompt, and the realtime-delay warning hidden on virtual machines only. |
| **v2.3** | 2026-12-27 | Added automatic plasma duty-cycle limiting (`duty_cycle.py` + HAL pre-pierce gate in `arcrunner_postgui.hal`, rolling 10-minute arc-on window for Powermax 45XP with status bar indicator and auto-resuming pre-pierce cooldown in Section 4.1.11). Added tip-change consumable reset prompts (`tip_change.py`) after `CHANGE TIP` returns and at `CYCLE START`, with screenshots and mid-job baseline rules (Sections 4.1.3, 4.1.5, and 6.2). Replaced the old first-enable ClearPath-SD homing and `timedelay` enable sequence with on-demand hardstop rehoming (`clearpath_rehome.comp`, `clearpath_rehome.hal`, `arcrunner_homing.ini`, `User Seeks Home` + `Upon Every Enable`, `45 Hz` ASG-Position with Measured Torque HLFB, Z-safety interlock, two-press rehome, and automatic unhoming on power loss or fault) across Sections 4.1.7, 7.4, 8, 11.1, 11.3, Appendix C, and Appendix E. Corrected E-stop wording everywhere (`[GUI_OPTIONS] Estop type = 0` indicator only; `F1` does nothing; clear E-stop by releasing the physical mushroom E-stop button to re-energize `K_ESTOP`). |
| **v2.4** | 2026-12-28 | Added LightBurn plain-geometry kerf/speed/marking filter (`kerf_core.py`, `kerf_review.py`, `custom_filter.py`, `cut_setup.py`), `CUT SETUP` review window (`FLIP SHAPE`, `PLACE LEAD`, inside-first ordering, default lead-in `max(5 mm, thickness)`, default lead-out `0`), `DIMPLE` / `MARKAIR` / `MARKARGON` layers and 45XP marking/dimpling tables (Sections 3.1–3.3, 5.6). Added multi-machine profile support and `SETTINGS → UTILITIES → PLASMA MACHINE` selector (`plasma_machine.py`, `machine_selector.py`, `plasma_machines/README.md`), plus the PrimeWeld CUT60 profile, tips, air pressures, cut chart, estimated-field warnings, and hardware caveats including no Arc OK and 7-pin CNC pinout (Sections 4.5, 5.7). Upgraded `tip_change.py` documentation to per-set wear tracking, `CYCLE START` job setup with `NEW TIP` / `SWAPPED TIP` / `SAME TIP`, wrong-tip warning, zero-auto-motion phase-transition pauses with amber motion buttons, and status-bar `TIP` wear readout (Section 6.2). Added always-visible status-bar `JOB` estimate (`job_estimate.py`), per-axis DRO `GO` touch number pad (`axis_goto.py`), and all 20 user button slots including `G-CODE REF` (`gcode_reference.py`, slot 19), `SPARE` (slot 20), and `CUT SETUP` (slot 18) (Sections 4.1.5, 4.1.7, 4.1.9). Updated `duty_cycle.py` for profile-driven ratings (Section 4.1.11). Fixed Section 4.6 `CUT RECOVERY` (replaces `JOGGING` automatically when paused mid-cut), corrected outdated kerf text in Section 3 and Appendix B.5, updated `setup-pack/README.txt`, and moved Revision History to the end of the manual after the appendices. Replaced the DRO `LASER` button flow with ArcRunner `SHEET ALIGN` (`sheet_align.py`): `SET 1ST POINT` then `SET 2ND POINT` on one sheet edge, origin on the 1st point, smallest rotation within `±45°`, no automatic motion, and an amber `RESET ALIGN` state while a rotation is active (Sections 2.2, 2.3, 4.1.7). `CUT SETUP` now opens full screen, adds a per-job `KERF` `OVERRIDE`, and draws leads meeting the dashed torch path (Section 3.3). Added safe one-shot preview tap-to-go target button under `Z` (`preview_goto.py`) with amber `MOVE LASER HERE` / `MOVE TORCH HERE` confirmation and auto-disarm (Section 4.1.7). Added always-on live torch/laser preview crosshairs, LightBurn `STOCK` sheet/remnant-void display, and machine-coordinate saved table fixtures with `10 mm` clearance warnings (`preview_overlay.py`, Sections 3.2, 3.3, 4.1.7). |
| **v2.5** | 2026-12-29 | `SHEET ALIGN` and the preview: fixed preview tap-to-go, added the `STOCK` layer and used-area hatching, saved fixtures (`arcrunner_fixtures.gc`), and always-on crosshairs (Sections 2.3, 3.3, 4.1.7). Main preview markers: the green crosshair is the laser (the physical laser is green); it sits at the laser offset, `50 mm` (`1.969 in`) toward `+Y`, and follows `SET OFFSETS` live. The red circle is the torch (Section 4.1.2). `CUT SETUP`: zoom/pan strip on the right edge of the preview (`+`, `−`, arrows, `FIT`; the mouse wheel zooms at the cursor; middle-drag pans); buttons keep their size, and `CANCEL` / `APPLY` are level with the preview bottom (Section 3.3). `BUTTONS` panel: slot 20 is `CALC`, which opens the built-in calculator. It has `X POS` / `Y POS` / `Z POS` buttons that paste the current position (enabled once homed), and an `EXIT` key under `=` (Section 4.1.5). `GO` number pad: `CANCEL` fits fully, and the `GO` key is amber because it moves the machine (Section 4.1.7). `FRAME SPEED` setting: `SETTINGS` tab, bottom of the `GUI SETTINGS` column. Default `7500 mm/min` (`295.3 in/min`), steps of `500`, capped at `MAX_LINEAR_VELOCITY` × 60 (`21000 mm/min` on the simulator, `15000 mm/min` with the table safe-start limits). `BOX FRAME` and `BAND FRAME` use it and always lift to safe Z first (Sections 4.1.5, 4.5). Job estimate: follows the feed override, with an amber `@NNN%` tag (Section 4.1.9). Refreshed the `MAIN`, preview controls, `BUTTONS`, `DRO` and `SETTINGS` screenshots. Tip changes: at a phase pause, pressing `CHANGE TIP` in the phase-transition window no longer closes it. The window stays open, moves left over the preview, shows `TORCH PARKED: swap tip, then press RETURN TORCH`, turns `CHANGE TIP` into `RETURN TORCH`, and disables `CONTINUE` until the torch is back; then the same window asks for the installed tip and says to press `CONTINUE`. `CHANGE TIP` pressed on the main screen while paused now shows an instruction panel over the preview with the next phase, the set to install, part numbers, amperage and the steps; idle `CHANGE TIP` shows a similar panel. The `TIP CHANGE` dialog shows a `NEXT` / `INSTALL` header and preselects the recommended set. `CHANGE TIP` moves now run at the current jog speed (Section 6.2, Sections 4.1.5 and 4.6). `CUT SETUP`: press and drag on the preview with one finger, or with the left mouse button, to move the view, as on the `MAIN` preview (after zooming in). A tap that moves less than about 10 px still places a lead or flips a shape; once it moves further it is a drag and never places or flips. The hint under `PLACE LEAD` / `FLIP SHAPE` says so (Section 3.3). Idle `CHANGE TIP`: when the torch arrives at `X 100`, `Y 100 mm`, the parked panel now asks which tip you installed. It shows the consumable sets with their usage, preselects the set recommended for the loaded job (or the set installed now), and offers `NEW TIP (RESET TOTALS)` and `SAME TIP (KEEP TOTALS)` on the right and `KEEP PREVIOUS TIP RECORD` on the left. After a choice the status bar says which tip was recorded and to move the torch back with the jog controls or `GOTO HOME`. If the tip was recorded there and matches the job, the next `CYCLE START` skips the tip question (Sections 4.1.5 and 6.2). Status bar: the bottom-right `TIP` readout now names the installed consumable set as well as its wear, for example `TIP: Marking / Dimpling 0:12/3:00`, or `TIP: not set` until a set is recorded. It updates as soon as the installed set changes or its wear is reset, and keeps the green / amber wear colours (Sections 4.1.9 and 6.2). Button colours: amber now means the button moves the machine and red means stop. Amber was added to `PROBE TEST`, `BOX FRAME`, `BAND FRAME`, `SAFE PARK`, `GOTO HOME`, the jog buttons, `HOME ALL`, `CYCLE START` / `CYCLE RESUME`, the `CUT RECOVERY` arrows, `REV` and `FWD`, and the wrong-tip dialog's `START ANYWAY`. `CYCLE STOP` and `ESTOP` are solid red, and `ESTOP` turns dark red with white text and a bright red outline while E-stop is tripped. `RESET ALIGN` and the recommended tip-set border changed from amber to green, because neither moves the machine (Sections 2.3, 4.1 and 6.2). Height control: `VELOCITY ANTI DIVE` and `VOID ANTI DIVE` now start on at every LinuxCNC launch, whatever was saved last time, and can still be switched off by hand for one session (Section 4.1). `MESH MODE` now shows a reminder to set the plasma cutter to continuous pilot arc mode when it is turned on, and back to normal mode when it is turned off (Section 4.1). Default material: with the Powermax 45XP profile, material `8` (`45A-STD | 6.4mm (1/4") Mild Steel`) is now selected at LinuxCNC startup, after `CLEAR`, and for `M190 P-1`, instead of material `0`. The default is set per machine by `default_material` in the plasma machine profile; the CUT60 profile keeps `0` (Sections 4.1 and 5.7). |
