"""param_overlay.py - ArcRunner plain-language cut-parameter readout on the preview.

Stock QtPlasmaC 2.9.10 draws the current material's cut parameters in the
top-left corner of the G-code preview as a column of white abbreviations:

    FR: 6325      (Feed Rate)
    PH: 3.80      (Pierce Height)
    PD: 0.1       (Pierce Delay)
    CH: 1.50      (Cut Height)
    KW: 1.35      (Kerf Width)
    CA: 45        (Cut Amps, only when Powermax RS485 communication is loaded)

Where stock draws it: qtplasmac_handler.py patches
Lcnc_3dGraphics.dro_format (qt5_graphics.py) so the preview's DRO overlay
returns get_overlay_text() instead of axis positions. rs274/glcanon.py
(around line 1440, the DRO overlay block) then draws those strings with a
bitmap font in colors['overlay_foreground'] (white), one string per line.

This module, loaded by qtplasmac_custom.py, leaves every stock file alone:
  * It replaces the handler instance's get_overlay_text() with one that
    returns [''], so the stock white column (and its background box) is not
    drawn. The SETTINGS "Show materials" checkbox still hides everything.
  * It puts a transparent QLabel child on the preview (and on the
    conversational preview) showing the same values in one green row
    (#00FF66, IBM Plex Sans) directly under the MATERIAL selector, with full
    words and units, for example:

    Feed Rate 6325 mm/min    Pierce Height 3.80 mm    Pierce Delay 0.1 s    Cut Height 1.50 mm    Kerf Width 1.35 mm

  * If the row does not fit the preview width, it wraps between items onto a
    second row instead of truncating.
  * A 250 ms QTimer re-reads the parameter fields, so the row follows material
    changes, edits on the PARAMETERS tab, MM / INCH display switching and the
    Show materials checkbox. The label ignores mouse clicks, so tap-to-go and
    the crosshair / torch / fixture overlays are unaffected.

Number formatting (decimals, decimal comma, unit conversion) follows the
stock get_overlay_text() rules.
"""

from __future__ import annotations

GREEN = "#00FF66"
FONT_FAMILY = "IBM Plex Sans"
FONT_POINT_SIZE = 11
LEFT_MARGIN_PX = 15
TOP_MARGIN_PX = 6
RIGHT_MARGIN_PX = 15
ITEM_GAP = "    "
REFRESH_MS = 250

PREVIEW_WIDGET_NAMES = ("gcodegraphics", "gcode_graphics", "conv_preview")


# ---------------------------------------------------------------------------
# Pure formatting helpers (no Qt needed)
# ---------------------------------------------------------------------------
def _num(text):
    return float(str(text).strip().replace(",", "."))


def read_stock_values(handler):
    """Return the values exactly as stock get_overlay_text() formats them.

    Returns None when the overlay is switched off (Show materials unchecked)
    or the widgets are missing.
    """
    w = getattr(handler, "w", None)
    if w is None:
        return None
    try:
        chk = getattr(w, "chk_overlay", None)
        if chk is not None and not chk.isChecked():
            return None
        units = getattr(handler, "units", "mm")
        dro_z = getattr(w, "dro_z", None)
        display_mm = bool(getattr(dro_z, "display_units_mm", units != "in"))
        scale = 1.0
        if units == "in" and display_mm:
            scale = 25.4
        elif units == "mm" and not display_mm:
            scale = 1.0 / 25.4
        if not display_mm:
            fr_dec, other_dec = 1, 3
        else:
            fr_dec, other_dec = 0, 2
        ph_text = w.pierce_height.text()
        dp = "." if "." in ph_text else ","

        feed_text = w.cut_feed_rate.text().replace(",", ".")
        if "." in feed_text and len(feed_text.split(".")[0]) > 3:
            feed = float(feed_text.split(".")[0]) * scale
        else:
            feed = _num(feed_text) * scale
        vals = {
            "feed": ("{:.{d}f}".format(feed, d=fr_dec)).replace(".", dp),
            "pierce_height": ("{:.{d}f}".format(_num(ph_text) * scale, d=other_dec)).replace(".", dp),
            "pierce_delay": str(w.pierce_delay.text()).strip(),
            "cut_height": ("{:.{d}f}".format(_num(w.cut_height.text()) * scale, d=other_dec)).replace(".", dp),
            "kerf_width": ("{:.{d}f}".format(_num(w.kerf_width.text()) * scale, d=other_dec)).replace(".", dp),
            "metric": display_mm,
        }
        if getattr(handler, "pmx485Exists", False):
            amps = getattr(w, "cut_amps", None)
            if amps is not None:
                vals["cut_amps"] = str(amps.text()).strip()
        return vals
    except Exception:
        return None


def format_items(vals):
    """Full-word 'Name value unit' items, in stock order."""
    if not vals:
        return []
    if vals.get("metric", True):
        speed_unit, len_unit = "mm/min", "mm"
    else:
        speed_unit, len_unit = "in/min", "in"
    items = [
        "Feed Rate {} {}".format(vals["feed"], speed_unit),
        "Pierce Height {} {}".format(vals["pierce_height"], len_unit),
        "Pierce Delay {} s".format(vals["pierce_delay"]),
        "Cut Height {} {}".format(vals["cut_height"], len_unit),
        "Kerf Width {} {}".format(vals["kerf_width"], len_unit),
    ]
    if "cut_amps" in vals:
        items.append("Cut Amps {} A".format(vals["cut_amps"]))
    return items


def wrap_items(items, width_of, max_width, gap=ITEM_GAP):
    """Pack items into as few rows as possible, breaking only between items.

    width_of(text) -> pixel width. An item wider than max_width gets its own
    row (never truncated).
    """
    rows = []
    cur = ""
    for it in items:
        cand = it if not cur else cur + gap + it
        if cur and width_of(cand) > max_width:
            rows.append(cur)
            cur = it
        else:
            cur = cand
    if cur:
        rows.append(cur)
    return rows


# ---------------------------------------------------------------------------
# Qt controller
# ---------------------------------------------------------------------------
class ParamOverlayController(object):
    def __init__(self, handler, status_obj=None):
        self.h = handler
        self.STATUS = status_obj
        self.labels = {}       # widget name -> QLabel
        self.targets = []      # (name, preview widget)
        self._orig_get_overlay_text = None
        self._last_key = None
        self.timer = None
        self.last_rows = []
        self.build()

    # -- setup ---------------------------------------------------------------
    def _find(self, name):
        w = getattr(self.h, "w", None)
        obj = getattr(w, name, None) if w is not None else None
        if obj is None and w is not None:
            try:
                obj = w[name]
            except Exception:
                obj = None
        return obj

    def build(self):
        from PyQt5.QtCore import Qt, QTimer, QEvent, QObject
        from PyQt5.QtWidgets import QLabel
        from PyQt5.QtGui import QFont

        seen = set()
        for name in PREVIEW_WIDGET_NAMES:
            gg = self._find(name)
            if gg is None or id(gg) in seen:
                continue
            seen.add(id(gg))
            self.targets.append((name, gg))
        if not self.targets:
            return False

        # Hide the stock white abbreviation column by returning an empty list
        # from the handler's get_overlay_text(). Stock files are not modified.
        h = self.h
        if hasattr(h, "get_overlay_text") and not getattr(h, "_arcrunnerParamOverlayHooked", False):
            self._orig_get_overlay_text = h.get_overlay_text

            def _hidden_overlay_text(*_a, **_k):
                return [""]

            try:
                h.get_overlay_text = _hidden_overlay_text
                h._arcrunnerParamOverlayHooked = True
            except Exception:
                pass

        ctl = self

        class _ResizeFilter(QObject):
            def eventFilter(self, obj, ev):
                try:
                    if ev.type() in (QEvent.Resize, QEvent.Show):
                        ctl.refresh(force=True)
                except Exception:
                    pass
                return False

        self._filter = _ResizeFilter()

        for name, gg in self.targets:
            lbl = QLabel(gg)
            lbl.setObjectName("arcrunner_param_overlay_" + name)
            lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            lbl.setAttribute(Qt.WA_TranslucentBackground, True)
            lbl.setTextFormat(Qt.PlainText)
            f = QFont(FONT_FAMILY, FONT_POINT_SIZE)
            f.setWeight(QFont.Medium)
            lbl.setFont(f)
            lbl.setStyleSheet(
                "QLabel {{ color: {g}; background: transparent; background-color: transparent;"
                " border: none; padding: 0px; font-family: \"{fam}\"; font-size: {pt}pt;"
                " font-weight: 500; }}".format(g=GREEN, fam=FONT_FAMILY, pt=FONT_POINT_SIZE)
            )
            lbl.move(LEFT_MARGIN_PX, TOP_MARGIN_PX)
            lbl.hide()
            try:
                gg.installEventFilter(self._filter)
            except Exception:
                pass
            self.labels[name] = lbl

        self.timer = QTimer()
        self.timer.timeout.connect(self._tick)
        self.timer.start(REFRESH_MS)
        self.refresh(force=True)
        return True

    # -- updates -------------------------------------------------------------
    def _tick(self):
        try:
            self.refresh()
        except Exception:
            pass

    def _width_of(self, lbl):
        fm = lbl.fontMetrics()
        adv = getattr(fm, "horizontalAdvance", None) or fm.width
        return lambda s: adv(s)

    def refresh(self, force=False):
        vals = read_stock_values(self.h)
        items = format_items(vals)
        key = [tuple(items)]
        for name, gg in self.targets:
            try:
                key.append((gg.width(), gg.height(), gg.isVisible()))
            except Exception:
                pass
        key = tuple(key)
        if key == self._last_key and not force:
            return
        self._last_key = key

        for name, gg in self.targets:
            lbl = self.labels.get(name)
            if lbl is None:
                continue
            if not items:
                lbl.hide()
                self.last_rows = []
                continue
            avail = max(50, gg.width() - LEFT_MARGIN_PX - RIGHT_MARGIN_PX)
            rows = wrap_items(items, self._width_of(lbl), avail)
            lbl.setText("\n".join(rows))
            lbl.adjustSize()
            lbl.move(LEFT_MARGIN_PX, TOP_MARGIN_PX)
            lbl.show()
            lbl.raise_()
            if name != "conv_preview":
                self.last_rows = rows
        # Repaint the previews so the stock column disappears right away.
        for _name, gg in self.targets:
            try:
                gg.update()
            except Exception:
                pass
