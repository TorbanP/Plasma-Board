"""param_overlay.py - ArcRunner plain-language cut-parameter readout above the preview.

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
then draws those strings with a bitmap font in white, one string per line.

This module, loaded by qtplasmac_custom.py, leaves every stock file alone:
  * It replaces the handler instance's get_overlay_text() with one that
    returns [''], so the stock white column is not drawn. The SETTINGS
    "Show materials" checkbox still hides everything.
  * It inserts a real row (a QLabel) into the layout directly above the
    preview, between the MATERIAL bar and the preview area on the MAIN tab,
    and above the preview on the CONVERSATIONAL tab. The row has a solid
    #0A0F0D background, green text (#00FF66, IBM Plex Sans Medium 11 pt) and
    no border, and shows the values in full words with units, for example:

    Feed Rate 6325 mm/min    Pierce Height 3.80 mm    Pierce Delay 0.1 s    Cut Height 1.50 mm    Kerf Width 1.35 mm

  * If the row does not fit the available width, it wraps between items onto
    a second row instead of truncating.
  * A 250 ms QTimer re-reads the parameter fields, so the row follows material
    changes, edits on the PARAMETERS tab, MM / INCH display switching and the
    Show materials checkbox (unchecked hides the row and gives its space back
    to the preview).

Why not a label on top of the preview: the first version (Dec 29) put a
transparent QLabel child on the preview. The preview is a QGLWidget, and a
translucent child of a QGLWidget is never painted properly: on the real
screen the label showed stale pixels copied from elsewhere on the screen
(ESTOP / POWER buttons, a desktop icon) or stray lines, and never the text.
A separate row in the layout is an ordinary widget on an ordinary background,
so it paints normally. The preview simply gets the remaining height, and
tap-to-go and the crosshair / torch / fixture overlays work in the preview's
own coordinates, so they stay correct.

If no suitable vertical layout is found above a preview, the row falls back
to an opaque strip pinned to the top of the preview (solid background,
autoFillBackground), never a translucent one.

Number formatting (decimals, decimal comma, unit conversion) follows the
stock get_overlay_text() rules.
"""

from __future__ import annotations

import sys
import traceback

GREEN = "#00FF66"
BACKGROUND = "#0A0F0D"
FONT_FAMILY = "IBM Plex Sans"
FONT_POINT_SIZE = 11
LEFT_MARGIN_PX = 15
TOP_MARGIN_PX = 4
BOTTOM_MARGIN_PX = 4
RIGHT_MARGIN_PX = 15
ITEM_GAP = "    "
REFRESH_MS = 250

PREVIEW_WIDGET_NAMES = ("gcodegraphics", "gcode_graphics", "conv_preview")

_LOGGED = set()


def log_once(key, message, exc=None):
    """Print a problem to the console (LinuxCNC terminal) the first time only."""
    if key in _LOGGED:
        return
    _LOGGED.add(key)
    try:
        text = "ArcRunner param_overlay: " + message
        if exc is not None:
            text += "\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip()
        print(text, file=sys.stderr, flush=True)
    except Exception:
        pass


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
    except Exception as exc:
        log_once("read", "could not read the cut parameters from the screen fields; the row is hidden", exc)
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
def _layout_index_of(layout, widget):
    """Index of the layout item that holds widget (directly or in a nested layout), or -1."""
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item is None:
            continue
        if item.widget() is widget:
            return i
        sub = item.layout()
        if sub is not None and _layout_index_of(sub, widget) >= 0:
            return i
    return -1


def find_vertical_slot(preview):
    """Find a vertical box layout that holds the preview (or a container of it).

    Returns (layout, index) where index is the position of the item holding the
    preview, so inserting at index puts the row directly above it. Horizontal
    layouts are skipped, because inserting there would put the row beside the
    preview instead of above it.
    """
    from PyQt5.QtWidgets import QBoxLayout

    child = preview
    parent = preview.parentWidget()
    hops = 0
    while parent is not None and hops < 6:
        lay = parent.layout()
        if lay is not None and isinstance(lay, QBoxLayout):
            idx = _layout_index_of(lay, child)
            if idx >= 0:
                horizontal = lay.direction() in (QBoxLayout.LeftToRight, QBoxLayout.RightToLeft)
                if not horizontal:
                    return lay, idx
        child = parent
        parent = parent.parentWidget()
        hops += 1
    return None


class ParamOverlayController(object):
    def __init__(self, handler, status_obj=None):
        self.h = handler
        self.STATUS = status_obj
        self.labels = {}       # widget name -> QLabel row
        self.placement = {}    # widget name -> "layout" or "overlay"
        self.targets = []      # (name, preview widget)
        self._orig_get_overlay_text = None
        self._last_key = None
        self.timer = None
        self.last_rows = []
        try:
            self.build()
        except Exception as exc:
            log_once("build", "could not build the cut-parameter row", exc)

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

    def _make_row(self, name):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QLabel, QSizePolicy
        from PyQt5.QtGui import QFont, QColor, QPalette

        lbl = QLabel()
        lbl.setObjectName("arcrunner_param_row_" + name)
        lbl.setTextFormat(Qt.PlainText)
        lbl.setWordWrap(False)
        lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lbl.setContentsMargins(LEFT_MARGIN_PX, TOP_MARGIN_PX, RIGHT_MARGIN_PX, BOTTOM_MARGIN_PX)
        f = QFont(FONT_FAMILY, FONT_POINT_SIZE)
        f.setWeight(QFont.Medium)
        lbl.setFont(f)
        # Solid background, both via palette (autoFillBackground) and stylesheet,
        # so no theme rule can make the row see-through.
        pal = lbl.palette()
        pal.setColor(QPalette.Window, QColor(BACKGROUND))
        pal.setColor(QPalette.WindowText, QColor(GREEN))
        lbl.setPalette(pal)
        on = "#" + lbl.objectName()
        lbl.setStyleSheet(
            "QLabel{g} {{ color: {c}; background: {b}; background-color: {b}; border: none;"
            " font-family: \"{fam}\"; font-size: {pt}pt; font-weight: 500; }}".format(
                g=on, c=GREEN, b=BACKGROUND, fam=FONT_FAMILY, pt=FONT_POINT_SIZE)
        )
        # Set after the stylesheet: Qt clears autoFillBackground when a style
        # sheet is applied. The style sheet already paints the solid colour;
        # this palette fill is a second guarantee that nothing shows through.
        lbl.setAutoFillBackground(True)
        lbl.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lbl.hide()
        return lbl

    def _place_row(self, name, gg, lbl):
        slot = None
        try:
            slot = find_vertical_slot(gg)
        except Exception as exc:
            log_once("slot_" + name, "layout lookup failed for " + name, exc)
        if slot is not None:
            lay, idx = slot
            lay.insertWidget(idx, lbl)
            self.placement[name] = "layout"
            return
        # Fallback: opaque strip pinned to the top of the preview itself.
        log_once("fallback_" + name,
                 "no vertical layout found above " + name + "; using an opaque strip on the preview")
        from PyQt5.QtCore import Qt
        lbl.setParent(gg)
        lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lbl.move(0, 0)
        self.placement[name] = "overlay"

    def build(self):
        from PyQt5.QtCore import QTimer, QEvent, QObject

        seen = set()
        for name in PREVIEW_WIDGET_NAMES:
            gg = self._find(name)
            if gg is None or id(gg) in seen:
                continue
            seen.add(id(gg))
            self.targets.append((name, gg))
        if not self.targets:
            log_once("nopreview", "preview widget not found; cut-parameter row not added")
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
            except Exception as exc:
                log_once("hook", "could not hide the stock FR/PH/PD/CH/KW column", exc)

        ctl = self

        class _ResizeFilter(QObject):
            def eventFilter(self, obj, ev):
                try:
                    if ev.type() in (QEvent.Resize, QEvent.Show):
                        ctl.refresh(force=True)
                except Exception as exc:
                    log_once("eventfilter", "resize handling failed", exc)
                return False

        self._filter = _ResizeFilter()

        for name, gg in self.targets:
            lbl = self._make_row(name)
            self._place_row(name, gg, lbl)
            for obj in (gg, lbl, lbl.parentWidget()):
                try:
                    if obj is not None:
                        obj.installEventFilter(self._filter)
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
        except Exception as exc:
            log_once("tick", "refresh failed", exc)

    def _width_of(self, lbl):
        fm = lbl.fontMetrics()
        adv = getattr(fm, "horizontalAdvance", None) or fm.width
        return lambda s: adv(s)

    def _row_width(self, name, gg, lbl):
        if self.placement.get(name) == "overlay":
            return gg.width()
        if lbl.isVisible() and lbl.width() > 1:
            return lbl.width()
        # Hidden (not laid out yet): use the container's content width.
        p = lbl.parentWidget()
        if p is not None and p.width() > 1:
            lay = p.layout()
            m = (lay.contentsMargins().left() + lay.contentsMargins().right()) if lay is not None else 0
            return p.width() - m
        return gg.width()

    def refresh(self, force=False):
        vals = read_stock_values(self.h)
        items = format_items(vals)
        key = [tuple(items)]
        for name, gg in self.targets:
            lbl = self.labels.get(name)
            try:
                key.append((gg.width(), gg.height(), gg.isVisible(),
                            lbl.width() if lbl is not None else 0,
                            lbl.isVisible() if lbl is not None else False))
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
            try:
                if not items:
                    if not lbl.isHidden():
                        lbl.hide()
                    if name != "conv_preview":
                        self.last_rows = []
                    continue
                avail = max(50, self._row_width(name, gg, lbl) - LEFT_MARGIN_PX - RIGHT_MARGIN_PX)
                rows = wrap_items(items, self._width_of(lbl), avail)
                text = "\n".join(rows)
                if lbl.text() != text:
                    lbl.setText(text)
                if self.placement.get(name) == "overlay":
                    lbl.setFixedWidth(gg.width())
                    lbl.adjustSize()
                    lbl.setFixedWidth(gg.width())
                    lbl.move(0, 0)
                if lbl.isHidden():
                    lbl.show()
                if not lbl.autoFillBackground():
                    # Showing / polishing a style-sheeted widget can clear it.
                    lbl.setAutoFillBackground(True)
                if self.placement.get(name) == "overlay":
                    lbl.raise_()
                if name != "conv_preview":
                    self.last_rows = rows
            except Exception as exc:
                log_once("update_" + name, "could not update the cut-parameter row for " + name, exc)
        # Repaint the previews so the stock column disappears right away.
        for _name, gg in self.targets:
            try:
                gg.update()
            except Exception:
                pass
