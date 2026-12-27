# Teknic ClearPath-SD MSP Settings for ArcRunner On-Demand Rehoming

Apply these settings in **ClearPath MSP** (Windows x86/x64, USB VID:PID `2890:0201`) to all four motors (`X`, `Y1`, `Y2`, `Z`) **after** updating motor firmware.

## 1. Per-Motor MSP Settings Summary

| MSP Dialog / Setting | X (`JOINT_0`) | Y1 (`JOINT_1`) | Y2 (`JOINT_2`) | Z (`JOINT_3`) |
|---|---|---|---|---|
| **Operating Mode** | Step and Direction | Step and Direction | Step and Direction | Step and Direction |
| **Input Resolution** | `1600 steps/rev` | `1600 steps/rev` | `1600 steps/rev` | `1600 steps/rev` |
| **RAS Smoothing** | Teknic default | Teknic default | Teknic default | Teknic default |
| **Homing Type** | Hard Stop Homing — **Manual (`User Seeks Home`)** | Hard Stop Homing — **Manual (`User Seeks Home`)** | Hard Stop Homing — **Manual (`User Seeks Home`)** | Hard Stop Homing — **Manual (`User Seeks Home`)** |
| **Homing Occurs** | **Upon Every Enable** | **Upon Every Enable** | **Upon Every Enable** | **Upon Every Enable** |
| **Homing Direction** | Toward `X−` (left hardstop) | Toward `Y−` (front hardstop) | Toward `Y−` (front hardstop) *(Note 1)* | Toward `Z+` (top hardstop) |
| **Homing Torque Limit** | `15–20%` *(start at 15%)* | `15–20%` *(start at 15%)* | `15–20%` *(start at 15%)* | `15–20%` *(start at 15%)* |
| **Precision Homing** | Leave at Teknic default / optional *(see note below)* | same | same | same |
| **Max Travel From Home** | `0` (off — LinuxCNC enforces soft limits) | `0` (off) | `0` (off) | `0` (off) |
| **HLFB Mode** | **`ASG-Position with Measured Torque`** *(or Latched variant)* | **`ASG-Position with Measured Torque`** *(or Latched variant)* | **`ASG-Position with Measured Torque`** *(or Latched variant)* | **`ASG-Position with Measured Torque`** *(or Latched variant)* |
| **HLFB Carrier Frequency** | **`45 Hz`** *(mandatory for 1 kHz servo thread)* | **`45 Hz`** | **`45 Hz`** | **`45 Hz`** |
| **Backup File Name** | `X.mtr` | `Y1.mtr` | `Y2.mtr` | `Z.mtr` |

> **Note 1 (Mirrored Y1/Y2 Shaft Rotation):** On a dual-driven rack-and-pinion gantry, the `Y1` and `Y2` motors face opposite sides of the bridge, so driving both sides in the **same physical linear direction** toward the front hardstops usually requires **opposite shaft directions** (`CW` on one motor, `CCW` on the other). Always test with pinions disengaged from the racks first!

## 2. Why `ASG-Position with Measured Torque` (45 Hz)?

Using `ASG-Position with Measured Torque` at `45 Hz` lets the existing single HLFB wire per motor (`7I76E IN5–IN8`) carry **both** real-time servo fault detection and exact homing-completion feedback:

- **Steady `LOW` (0% for > 65 ms while enabled):** Motor disabled or in a safety shutdown/fault → LinuxCNC trips `amp-fault-in`, halts motion, and kills the torch.
- **`45 Hz` PWM (5%–95% duty cycle, 22.2 ms period):** Motor is enabled, healthy, and moving (including while seeking the hardstop during homing). LinuxCNC's 1 kHz servo thread samples each 45 Hz period ~22 times cleanly.
- **Steady `HIGH` (100% for ≥ 65 ms):** Motor is enabled, healthy, and settled (`Move Done`) — **and**, as Teknic's special `User Seeks Home` exception, ClearPath asserts steady `HIGH` as soon as Hard Stop Detection triggers and torque folds back, even while LinuxCNC is still sending search steps.

*(Both `ASG-Position with Measured Torque` and `ASG-Position Latched with Measured Torque` work identically with `clearpath_rehome.comp`. The Latched variant avoids brief flicker if the gantry is bumped while stationary.)*

## 3. Teknic & Mechanical Warnings for Tandem Y1/Y2 Hardstop Homing

1. **Verify Direction & Speed Uncoupled First:** Disengage both Y pinions (or uncouple the bridge) and verify in MSP and LinuxCNC that `Y1` and `Y2` move in the **same physical direction** at the **exact same `STEP_SCALE`** before ever homing coupled.
2. **Keep Homing Torque Low (`15–20%`):** Start at `15%` and only raise to `20–25%` if normal rail/gearbox friction causes false early hardstop triggers mid-travel. High homing torque on a dual-motor gantry can bend stops, skip pinion teeth on the rack, or rack/twist the bridge when one side reaches its stop slightly before the other.
3. **Use Rigid, Mechanically Squared Hardstops:** Hardstops must be rigid (not soft/bouncy rubber bumpers that confuse Hard Stop Detection or compress inconsistently). Mechanically square the two front Y hardstops as closely as possible (`< 1–2 mm` skew), then do final sub-millimeter squaring by adjusting `[JOINT_1] HOME_OFFSET` vs `[JOINT_2] HOME_OFFSET` in LinuxCNC's `.ini` file.
4. **Never Jog or Home Y1 or Y2 Individually:** Setting `HOME_SEQUENCE = -2` on both `[JOINT_1]` and `[JOINT_2]` forces LinuxCNC to home `Y1` and `Y2` together on both `HOME ALL` and `HOME Y`, synchronizes their final move off the hardstops, and blocks single-joint jogging before homing. Shared `OUT3` (`TB6-20`) ensures both motors always re-arm simultaneously.
5. **Precision Homing and Physical Home Clearance:** Teknic's manual describes both features for ClearPath's own homing moves. It does not say whether either one changes anything in Manual Homing (`User Seeks Home`), where LinuxCNC supplies the motion and sets the home position with `HOME_OFFSET`. Treat both as having no confirmed effect in this setup, and rely on LinuxCNC's `HOME_OFFSET` for the distance off the hardstop. If Precision Homing is enabled, Teknic requires clearing the stored calibration in MSP (`Clear Calibration…`) any time a motor is uncoupled, a belt/pinion is removed or jumps a tooth, or a hardstop shifts by more than `±0.5` motor revolution.
6. **Auto-Tune Tandem Y1/Y2 Properly:** Follow Teknic's dual-motor gantry Auto-Tune procedure (or uncouple/disengage as required) so `Y1` and `Y2` do not fight each other during the tuning sweep.

## 4. Torque Before Homing

When a ClearPath set to Manual Homing (`User Seeks Home`, Upon Every Enable) is enabled, it enters Manual Homing mode and stays there until it has detected the hardstop and seen a step away from it. While it is in homing mode its torque limit is the **Homing Torque Limit** (15-20%), not the Main Torque Limit. So after power-on, and after every re-enable, the motors hold with reduced torque until they have been homed. Home the machine before jogging; a heavy drag or a bump could move an unhomed axis.
