"""Native user-initiated hotkeys, scoped by the UI to foreground CS2.

RegisterHotKey is a normal Windows shortcut API. No keyboard hook, simulated input,
thread attachment, game modification or system foreground-policy changes.
"""
import ctypes as C
import os
from ctypes import wintypes as W

class WindowsChatHotkeys:
    WM_HOTKEY = 0x0312
    WM_NCDESTROY = 0x0082
    IDS = {'all': 0x5101, 'team': 0x5102}

    def __init__(self, root, api, on_hotkey):
        if os.name != 'nt':
            raise OSError('Windows only')
        self.root, self.api, self.on_hotkey = root, api, on_hotkey
        self.hwnd = None
        self.active = {}
        self.failed = None
        self.closed = False
        self.u = C.WinDLL('user32', use_last_error=True)
        self.com = C.WinDLL('comctl32', use_last_error=True)
        self.u.RegisterHotKey.argtypes = [W.HWND, C.c_int, W.UINT, W.UINT]
        self.u.RegisterHotKey.restype = W.BOOL
        self.u.UnregisterHotKey.argtypes = [W.HWND, C.c_int]
        self.u.UnregisterHotKey.restype = W.BOOL
        ptr = C.c_size_t
        result = C.c_ssize_t
        proc = C.WINFUNCTYPE(result, W.HWND, W.UINT, W.WPARAM, W.LPARAM, ptr, ptr)
        self.callback = proc(self._dispatch)
        self.com.SetWindowSubclass.argtypes = [W.HWND, proc, ptr, ptr]
        self.com.SetWindowSubclass.restype = W.BOOL
        self.com.RemoveWindowSubclass.argtypes = [W.HWND, proc, ptr]
        self.com.RemoveWindowSubclass.restype = W.BOOL
        self.com.DefSubclassProc.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        self.com.DefSubclassProc.restype = result
        self.subclass_id = 0x4354

    def _dispatch(self, hwnd, message, wp, lp, sid, ref):
        if message == self.WM_HOTKEY:
            channel = next((ch for ch, ident in self.IDS.items() if ident == wp), None)
            if channel and channel in self.active:
                vk = (lp >> 16) & 0xffff
                if self.active[channel] == vk:
                    # Run on the Tk UI thread at the next idle, following the real hotkey.
                    try:
                        self.root.after_idle(self.on_hotkey, channel, vk)
                    except Exception:
                        pass
                return 0
        if message == self.WM_NCDESTROY:
            self.disarm()
            self.com.RemoveWindowSubclass(hwnd, self.callback, self.subclass_id)
            self.hwnd = None
        return self.com.DefSubclassProc(hwnd, message, wp, lp)

    def disarm(self):
        if self.hwnd:
            for channel in self.active:
                self.u.UnregisterHotKey(self.hwnd, self.IDS[channel])
        self.active.clear()

    def sync(self, desired):
        desired = dict(desired)
        if self.closed:
            return False
        if not desired:
            self.disarm()
            self.failed = None
            return False
        hwnd = self.api.chat_hwnd(self.root)
        if not hwnd:
            return False
        if hwnd != self.hwnd:
            self.disarm()
            if self.hwnd:
                self.com.RemoveWindowSubclass(self.hwnd, self.callback, self.subclass_id)
            self.hwnd = None
            self.failed = None
            if not self.com.SetWindowSubclass(hwnd, self.callback, self.subclass_id, 0):
                return False
            self.hwnd = hwnd
        if desired == self.active:
            return True
        if desired == self.failed:
            return False
        self.disarm()
        for channel, vk in desired.items():
            if not self.u.RegisterHotKey(hwnd, self.IDS[channel], 0x4000, vk):
                self.disarm()
                self.failed = desired
                return False
            self.active[channel] = vk
        self.failed = None
        return True

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.disarm()
        if self.hwnd:
            self.com.RemoveWindowSubclass(self.hwnd, self.callback, self.subclass_id)
            self.hwnd = None
