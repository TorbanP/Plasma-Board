#!/usr/bin/env python3
# band_frame.py - ArcRunner setup pack (QtPlasmaC 2.9.10)
#
# Code of the BAND FRAME user button: %./band_frame.py
#
# QtPlasmaC 2.9.10 allows only one "framing" user button, so BAND FRAME cannot
# use the framing code. It uses this external command instead, which does
# nothing by itself. Pressing BAND FRAME is handled inside the screen by
# qtplasmac_custom.py, which runs QtPlasmaC's own frame_job() with the
# rubber-band (convex hull) outline.
#
# The button needs this file to exist: QtPlasmaC checks that the external
# command of a "%..." button is present when it starts.
