#!/usr/bin/env python3
"""MM / INCH helper for QtPlasmaC 2.9.10.

Without arguments (old button code "%./dro_units.py"):
    Toggles the interpreter between G21 (mm) and G20 (inch) once, then exits.

With --watch (started by arcrunner_postgui.hal as a HAL userspace component):
    Watches the GUI pin qtplasmac.units_toggle, which the slot 14
    "UNITS MM / UNITS INCH" toggle button flips. Each time that pin changes,
    the interpreter units are switched (mm <-> inch). The QtVCP DRO follows the
    interpreter units, so the X/Y/Z readout flips too.
    Switching only happens while the machine is on and idle; a press made while
    busy is remembered and applied as soon as the machine is idle again.
    The pin's value at startup is only recorded, never acted on, so starting
    LinuxCNC never changes the units.
    Loading or starting a program restores the units set by the startup code /
    the G-code file (G21 in the metric sim).
"""
import sys
import time
import signal
import linuxcnc

WATCH_PIN = "qtplasmac.units_toggle"


def machine_idle(s):
    s.poll()
    return s.task_state == linuxcnc.STATE_ON and s.interp_state == linuxcnc.INTERP_IDLE


def switch_units(s, c):
    """Switch to the opposite of the current interpreter units."""
    prev_mode = s.task_mode
    is_metric = (s.program_units == 2)  # CANON_UNITS_MM = 2, CANON_UNITS_INCHES = 1
    c.mode(linuxcnc.MODE_MDI)
    c.wait_complete()
    c.mdi("G20" if is_metric else "G21")
    c.wait_complete()
    if prev_mode in (linuxcnc.MODE_MANUAL, linuxcnc.MODE_AUTO):
        c.mode(prev_mode)
        c.wait_complete()


def run_once():
    s = linuxcnc.stat()
    c = linuxcnc.command()
    if not machine_idle(s):
        return
    switch_units(s, c)


def watch():
    import hal
    comp = hal.component("dro_units")   # name used by loadusr -Wn dro_units
    comp.ready()                        # lets loadusr -W continue startup
    running = [True]

    def stop(*_):
        running[0] = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    s = linuxcnc.stat()
    c = linuxcnc.command()
    last = None          # last seen pin value; None until the pin exists
    pending = False      # a press waiting for the machine to become idle
    warned = False
    while running[0]:
        try:
            value = bool(hal.get_value(WATCH_PIN))
        except Exception:
            if not warned:
                print("dro_units: %s not found (qtplasmac_custom.py missing?); "
                      "UNITS button will not switch units" % WATCH_PIN, file=sys.stderr)
                warned = True
            time.sleep(0.5)
            continue
        if last is None:
            last = value            # startup: record only, do not switch
        elif value != last:
            last = value
            pending = not pending   # two presses while busy cancel out
        if pending:
            try:
                if machine_idle(s):
                    switch_units(s, c)
                    pending = False
            except Exception as err:
                print("dro_units: could not switch units: %s" % err, file=sys.stderr)
                pending = False
        time.sleep(0.1)
    comp.exit()


if __name__ == "__main__":
    if "--watch" in sys.argv[1:]:
        watch()
    else:
        run_once()
