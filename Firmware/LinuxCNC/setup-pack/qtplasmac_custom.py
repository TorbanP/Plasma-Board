# qtplasmac_custom.py - ArcRunner setup pack (QtPlasmaC 2.9.10)
#
# QtPlasmaC runs this file once at startup, inside the screen, BEFORE it reads
# the user buttons. That makes it the right place to create two extra GUI HAL
# output pins that a "toggle-halpin" user button can switch:
#
#   qtplasmac.laser_touch   flipped by the slot 14 TORCH MODE / LASER MODE button
#   qtplasmac.units_toggle  flipped by the UNITS MM / UNITS INCH button that
#                           user_periodic.py puts in the DRO top bar
#
# Why not qtplasmac.ext_out_0 / ext_out_1? Those are already used by the
# WATER UP (slot 11) and WATER DOWN (slot 12) buttons.
#
# QtPlasmaC 2.9.10 does not understand the ";; ALT LABEL" syntax (that arrived
# in 2.10), so the button text is changed by user_periodic.py instead.
#
# arcrunner_postgui.hal turns each flip of laser_touch into a change of the
# shared Torch/Laser mode latch, which also feeds motion.digital-in-00.

self.laserTouchPin = self.h.newpin('laser_touch', hal.HAL_BIT, hal.HAL_OUT)
self.unitsTogglePin = self.h.newpin('units_toggle', hal.HAL_BIT, hal.HAL_OUT)

# ---- ArcRunner toggle-halpin fix ----
# When a "toggle-halpin" user button is pressed, QtPlasmaC 2.9.10 runs
# invert_pin_state(). For qtplasmac.ext_out_0..2 (WATER UP / WATER DOWN /
# AUTO DRAIN) it flips the pin through the screen's own pin object, which is
# allowed for an OUT pin. For every other pin it calls hal.set_p(), and HAL
# refuses to write an OUT pin ("pin ... is not writable"). That is why
# UNITS MM and TORCH MODE showed:
#   HAL Pin Error: Invalid code for user button 14, failed to toggle HAL pin:
#   qtplasmac.units_toggle pin not writable.
# The pins must stay OUT pins: qtplasmac.laser_touch drives the signal that
# feeds the mode latch in arcrunner_postgui.hal, and an input pin cannot.
# So this wraps invert_pin_state(): our two pins are flipped through their own
# pin objects (same way QtPlasmaC flips ext_out_0..2), and every other pin is
# handed to QtPlasmaC's original invert_pin_state() unchanged.
#
# Note: QtPlasmaC runs this file with exec() inside a function, so names set
# here are not visible later inside a nested function. Everything the wrapper
# needs is therefore stored on self and looked up through default arguments.
self.arcrunnerOrigInvert = self.invert_pin_state
self.arcrunnerOwnPins = {
    'qtplasmac.laser_touch': self.laserTouchPin,
    'qtplasmac.units_toggle': self.unitsTogglePin,
}

def _arcrunner_invert_pin_state(halpin, _self=self):
    pin = _self.arcrunnerOwnPins.get(halpin)
    if pin is None:
        return _self.arcrunnerOrigInvert(halpin)
    pin.set(not pin.get())
    _self.set_button_color()

self.invert_pin_state = _arcrunner_invert_pin_state
# ---- end ArcRunner toggle-halpin fix ----
