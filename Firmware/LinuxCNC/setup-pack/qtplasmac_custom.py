# qtplasmac_custom.py - ArcRunner setup pack (QtPlasmaC 2.9.10)
#
# QtPlasmaC runs this file once at startup, inside the screen, BEFORE it reads
# the user buttons. That makes it the right place to create two extra GUI HAL
# output pins that a "toggle-halpin" user button can switch:
#
#   qtplasmac.laser_touch   flipped by the slot 18 TORCH MODE / LASER MODE button
#   qtplasmac.units_toggle  flipped by the slot 14 UNITS MM / UNITS INCH button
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
