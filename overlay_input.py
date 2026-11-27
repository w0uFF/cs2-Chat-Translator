"""Normal Win32 layered-window mouse pass-through, limited to our own Tk window."""
import os

def set_clickthrough(root, enabled, noactivate=False):
    if os.name != 'nt': return False
    import ctypes as C
    from ctypes import wintypes as W
    u=C.WinDLL('user32',use_last_error=True)
    u.GetAncestor.argtypes=[W.HWND,W.UINT];u.GetAncestor.restype=W.HWND
    hwnd=u.GetAncestor(root.winfo_id(),2) or root.winfo_id()
    get=u.GetWindowLongW;get.argtypes=[W.HWND,C.c_int];get.restype=C.c_long
    put=u.SetWindowLongW;put.argtypes=[W.HWND,C.c_int,C.c_long];put.restype=C.c_long
    style=get(hwnd,-20)
    # WS_EX_TRANSPARENT on an existing layered Tk window passes mouse input through.
    new=(style|0x20) if enabled else (style&~0x20)
    if enabled and not (style&0x80000):
        # Tk owns layered-window initialization; ensure alpha creates its layer.
        root.attributes('-alpha',0.99)
        style=get(hwnd,-20);new=style|0x20
        if not (style&0x80000):return False
    new=(new|0x08000000) if noactivate else (new&~0x08000000)
    if style!=new:
        C.set_last_error(0);result=put(hwnd,-20,new)
        if result==0 and C.get_last_error():return False
        # Refresh cached extended window styles without activating the window.
        pos=u.SetWindowPos;pos.argtypes=[W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT];pos.restype=W.BOOL
        if not pos(hwnd,None,0,0,0,0,0x0001|0x0002|0x0004|0x0010|0x0020|0x0200):return False
    actual=get(hwnd,-20)
    return bool(actual&0x20)==bool(enabled) and bool(actual&0x08000000)==bool(noactivate)
