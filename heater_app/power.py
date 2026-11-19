"""Windows sleep notification: lets the app finish heater programmes before the PC
suspends (lid closed, Start > Sleep, low battery), so a heater is never left at full
power while the app is frozen."""
from __future__ import annotations

import ctypes
from typing import Callable

PBT_APMSUSPEND = 0x4
DEVICE_NOTIFY_CALLBACK = 2

try:
    _CALLBACK = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p)

    class _Params(ctypes.Structure):
        _fields_ = [("Callback", _CALLBACK), ("Context", ctypes.c_void_p)]
except AttributeError:  # not Windows
    _CALLBACK = None

_keep_alive: list = []  # the callback must outlive this module's caller


def on_suspend(fn: Callable[[], None]) -> bool:
    """Call `fn` (quickly; Windows allows about 2 s) when the PC is about to sleep.
    Returns False when registration isn't possible."""
    if _CALLBACK is None:
        return False
    try:
        def _cb(context, kind, setting):
            if kind == PBT_APMSUSPEND:
                try:
                    fn()
                except Exception:
                    pass
            return 0

        callback = _CALLBACK(_cb)
        params = _Params(callback, None)
        handle = ctypes.c_void_p()
        result = ctypes.windll.powrprof.PowerRegisterSuspendResumeNotification(
            DEVICE_NOTIFY_CALLBACK, ctypes.byref(params), ctypes.byref(handle))
        if result != 0:
            return False
        _keep_alive.extend([callback, params, handle])
        return True
    except Exception:
        return False


def unregister() -> None:
    """Drop the sleep callback before Python shuts down."""
    try:
        while _keep_alive:
            handle = _keep_alive.pop()
            if isinstance(handle, ctypes.c_void_p) and handle.value:
                ctypes.windll.powrprof.PowerUnregisterSuspendResumeNotification(handle)
        _keep_alive.clear()
    except Exception:
        pass