#!/usr/bin/env python3
"""
ArcRunner X11 window helper for QtPlasmaC User Buttons.
Zero external dependencies (uses libX11 directly via ctypes).

Usage:
  window_ctl.py fullscreen   # Cleanly toggle between fullscreen and maximized windowed
  window_ctl.py minimize     # Minimize (iconify) the active window to show the desktop
  window_ctl.py close        # Gracefully close the active window (_NET_CLOSE_WINDOW)
"""
import ctypes
import sys
import time

X11 = ctypes.CDLL("libX11.so.6")


class XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("l", ctypes.c_long * 5),
    ]


X11.XOpenDisplay.restype = ctypes.c_void_p
X11.XOpenDisplay.argtypes = [ctypes.c_char_p]
X11.XDefaultScreen.restype = ctypes.c_int
X11.XDefaultScreen.argtypes = [ctypes.c_void_p]
X11.XRootWindow.restype = ctypes.c_ulong
X11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
X11.XInternAtom.restype = ctypes.c_ulong
X11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
X11.XGetWindowProperty.restype = ctypes.c_int
X11.XGetWindowProperty.argtypes = [
    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
    ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_void_p),
]
X11.XSendEvent.restype = ctypes.c_int
X11.XSendEvent.argtypes = [
    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
    ctypes.c_long, ctypes.c_void_p,
]
X11.XIconifyWindow.restype = ctypes.c_int
X11.XIconifyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
X11.XFlush.argtypes = [ctypes.c_void_p]
X11.XFree.argtypes = [ctypes.c_void_p]
X11.XCloseDisplay.argtypes = [ctypes.c_void_p]


def get_active_window(dpy, root):
    atom = X11.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", 0)
    actual_type = ctypes.c_ulong()
    actual_fmt = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    prop = ctypes.c_void_p()
    rc = X11.XGetWindowProperty(
        dpy, root, atom, 0, 1, 0, 0,
        ctypes.byref(actual_type), ctypes.byref(actual_fmt),
        ctypes.byref(nitems), ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if rc != 0 or not prop.value or nitems.value < 1:
        return 0
    win = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))[0]
    X11.XFree(prop)
    return win


def get_wm_states(dpy, win):
    atom = X11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
    actual_type = ctypes.c_ulong()
    actual_fmt = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    prop = ctypes.c_void_p()
    rc = X11.XGetWindowProperty(
        dpy, win, atom, 0, 64, 0, 0,
        ctypes.byref(actual_type), ctypes.byref(actual_fmt),
        ctypes.byref(nitems), ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if rc != 0 or not prop.value or nitems.value < 1:
        return set()
    arr = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))
    states = {arr[i] for i in range(nitems.value)}
    X11.XFree(prop)
    return states


def send_ewmh(dpy, root, win, msg_atom, l0=0, l1=0, l2=0, l3=1, l4=0):
    ev = XClientMessageEvent()
    ev.type = 33  # ClientMessage
    ev.window = win
    ev.message_type = msg_atom
    ev.format = 32
    ev.l[0] = l0
    ev.l[1] = l1
    ev.l[2] = l2
    ev.l[3] = l3
    ev.l[4] = l4
    mask = (1 << 20) | (1 << 19)  # SubstructureRedirectMask | SubstructureNotifyMask
    X11.XSendEvent(dpy, root, 0, mask, ctypes.byref(ev))
    X11.XFlush(dpy)


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "fullscreen"
    dpy = X11.XOpenDisplay(None)
    if not dpy:
        sys.exit(1)
    try:
        screen = X11.XDefaultScreen(dpy)
        root = X11.XRootWindow(dpy, screen)
        win = get_active_window(dpy, root)
        if not win:
            sys.exit(1)
        if action == "minimize":
            X11.XIconifyWindow(dpy, win, screen)
            X11.XFlush(dpy)
        elif action == "close":
            wm_close = X11.XInternAtom(dpy, b"_NET_CLOSE_WINDOW", 0)
            send_ewmh(dpy, root, win, wm_close, 0, 1, 0, 0, 0)
        else:
            wm_state = X11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
            wm_fs = X11.XInternAtom(dpy, b"_NET_WM_STATE_FULLSCREEN", 0)
            wm_max_h = X11.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_HORZ", 0)
            wm_max_v = X11.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_VERT", 0)
            if wm_fs in get_wm_states(dpy, win):
                # Remove fullscreen first, then maximize so xfwm4 accepts it on the first press.
                send_ewmh(dpy, root, win, wm_state, 0, wm_fs, 0, 1, 0)
                time.sleep(0.04)
                send_ewmh(dpy, root, win, wm_state, 1, wm_max_h, wm_max_v, 1, 0)
            else:
                send_ewmh(dpy, root, win, wm_state, 1, wm_fs, 0, 1, 0)
    finally:
        X11.XCloseDisplay(dpy)


if __name__ == "__main__":
    main()
