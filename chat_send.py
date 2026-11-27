"""User-initiated normal Windows chat input; no game memory, commands, hooks or retries."""
import os
import unicodedata


def valid_message(text):
    if not isinstance(text, str) or not text.strip():
        return False
    try:
        # Conservative pilot limit, not a claim about the game's actual limit.
        return len(text.encode('utf-8')) <= 240 and not any(unicodedata.category(c) in ('Cc', 'Cs', 'Zl', 'Zp') for c in text)
    except UnicodeError:
        return False


class SendSequence:
    """UI-thread scheduled sequence. Stop on focus changes or input failure."""
    def __init__(self, api, schedule, copy, read_clipboard):
        self.api=api; self.schedule=schedule; self.copy=copy; self.read_clipboard=read_clipboard
        self.generation=0; self.active=False

    def cancel(self):
        self.generation+=1; self.active=False

    def start(self, text, channel, done, chat_key=None, expected_target=None, chat_already_open=False):
        if self.active:return False
        if not valid_message(text) or channel not in ('all','team'):
            done(False,'Use a short, single-line message');return False
        self.generation+=1; g=self.generation; self.active=True
        def finish(ok, msg):
            if g!=self.generation:return
            self.active=False; self.generation+=1; done(ok,msg)
        def guard(fn):
            def run():
                if g!=self.generation:return
                try:fn()
                except Exception:finish(False,'Input stopped — copy the translation and check the game')
            return run
        try:
            if not self.api.source_focused():
                finish(False,'Translator lost focus — draft preserved');return False
            target=self.api.find_game()
            if not target or (expected_target is not None and target!=expected_target):
                finish(False,'Open one visible CS2 game window first');return False
        except Exception:
            finish(False,'Unable to identify CS2 — draft preserved');return False
        def ready():
            if not self.api.is_game_focused(target):
                finish(False,'CS2 lost focus — no further input');return False
            if self.api.keys_held() or (chat_key is not None and hasattr(self.api,'key_down') and self.api.key_down(chat_key)):
                finish(False,'Release keyboard keys — no further input');return False
            return True
        def submit():
            if ready():
                if self.read_clipboard()!=text:finish(False,'Clipboard changed — no further input');return
                if not self.api.press(0x0D):finish(False,'Enter not accepted — check game');return
                finish(True,'Chat input submitted — verify in game')
        def paste():
            if ready():
                if self.read_clipboard()!=text:finish(False,'Clipboard changed — no further input');return
                if not self.api.paste():finish(False,'Paste not accepted — check game');return
                self.schedule(220,guard(submit))
        def open_chat():
            if ready():
                if not self.api.press(chat_key if chat_key is not None else ord('Y' if channel=='all' else 'U')):finish(False,'Chat key not accepted');return
                self.schedule(250,guard(paste))
        def handoff(attempt=0):
            if not self.api.source_focused():finish(False,'Translator lost focus — draft preserved');return
            if self.api.keys_held():
                if attempt>=20:finish(False,'Release keyboard keys and try again');return
                self.schedule(50,guard(lambda:handoff(attempt+1)));return
            self.copy(text)
            if not self.api.focus_game(target):finish(False,'Windows refused game focus — use Copy');return
            self.schedule(150,guard(paste if chat_already_open else open_chat))
        guard(handoff)()
        return True


class Win32Input:
    def __init__(self):
        if os.name!='nt':raise OSError('Windows only')
        import ctypes as C
        from ctypes import wintypes as W
        self.C=C; self.W=W; self.u=C.WinDLL('user32',use_last_error=True); self.k=C.WinDLL('kernel32',use_last_error=True)
        self.callback=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
        self.u.EnumWindows.argtypes=[self.callback,W.LPARAM]; self.u.EnumWindows.restype=W.BOOL
        self.u.GetForegroundWindow.restype=W.HWND
        self.u.GetFocus.argtypes=[];self.u.GetFocus.restype=W.HWND
        self.u.SetFocus.argtypes=[W.HWND];self.u.SetFocus.restype=W.HWND
        self.u.GetWindowThreadProcessId.argtypes=[W.HWND,C.POINTER(W.DWORD)];self.u.GetWindowThreadProcessId.restype=W.DWORD
        for n in ('IsWindowVisible','IsIconic','IsWindow','SetForegroundWindow'):
            f=getattr(self.u,n);f.argtypes=[W.HWND];f.restype=W.BOOL
        self.u.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,C.c_int];self.u.GetWindowTextW.restype=C.c_int
        self.u.GetAsyncKeyState.argtypes=[C.c_int];self.u.GetAsyncKeyState.restype=C.c_short
        self.k.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD];self.k.OpenProcess.restype=W.HANDLE
        self.k.QueryFullProcessImageNameW.argtypes=[W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)];self.k.QueryFullProcessImageNameW.restype=W.BOOL
        self.k.CloseHandle.argtypes=[W.HANDLE];self.k.CloseHandle.restype=W.BOOL
        UP=C.c_size_t
        class KEYBDINPUT(C.Structure):_fields_=[('wVk',W.WORD),('wScan',W.WORD),('dwFlags',W.DWORD),('time',W.DWORD),('dwExtraInfo',UP)]
        class MOUSEINPUT(C.Structure):_fields_=[('dx',W.LONG),('dy',W.LONG),('mouseData',W.DWORD),('dwFlags',W.DWORD),('time',W.DWORD),('dwExtraInfo',UP)]
        class HARDWAREINPUT(C.Structure):_fields_=[('uMsg',W.DWORD),('wParamL',W.WORD),('wParamH',W.WORD)]
        class UNION(C.Union):_fields_=[('ki',KEYBDINPUT),('mi',MOUSEINPUT),('hi',HARDWAREINPUT)]
        class INPUT(C.Structure):_fields_=[('type',W.DWORD),('data',UNION)]
        self.INPUT=INPUT;self.KEYBDINPUT=KEYBDINPUT;self.UNION=UNION
        self.u.SendInput.argtypes=[W.UINT,C.POINTER(INPUT),C.c_int];self.u.SendInput.restype=W.UINT
    def pid(self, hwnd):
        p=self.W.DWORD(); self.u.GetWindowThreadProcessId(hwnd,self.C.byref(p));return p.value
    def source_focused(self):return self.pid(self.u.GetForegroundWindow())==os.getpid()
    def chat_hwnd(self,root):
        self.u.GetAncestor.argtypes=[self.W.HWND,self.W.UINT];self.u.GetAncestor.restype=self.W.HWND
        hwnd=self.u.GetAncestor(root.winfo_id(),2) or root.winfo_id()
        return hwnd if self.pid(hwnd)==os.getpid() else None
    def chat_focused(self,root):
        hwnd=self.chat_hwnd(root)
        return bool(hwnd and self.u.GetForegroundWindow()==hwnd)
    def native_chat_focus(self,root):
        # Tk can route native keyboard focus through its top-level wrapper.
        # Verify the actual focused HWND belongs to the chat, not an unrelated dialog.
        wrapper=self.chat_hwnd(root)
        focus=self.u.GetFocus()
        return bool(wrapper and focus and (focus==wrapper or self.u.GetAncestor(focus,2)==wrapper))
    def entry_focused(self,root,entry):
        return self.chat_focused(root) and self.native_chat_focus(root) and root.focus_get() == entry
    def focus_entry(self,root,entry):
        # Restore native focus to our already-foreground wrapper, then let Tk
        # route typing to the selected Entry widget. No cross-thread focus changes.
        if not self.chat_focused(root) or not entry.winfo_ismapped():return False
        wrapper=self.chat_hwnd(root)
        if not wrapper:return False
        if not self.native_chat_focus(root):self.u.SetFocus(wrapper)
        entry.focus_set()
        return self.native_chat_focus(root)
    def activate_chat(self,root):
        # Normal Windows activation only; never bypass foreground restrictions.
        hwnd=self.chat_hwnd(root)
        if not hwnd:return False
        self.u.SetForegroundWindow(hwnd)
        return self.chat_focused(root)

    def game_window(self, hwnd, allow_minimized=False):
        if not hwnd or not self.u.IsWindow(hwnd) or not self.u.IsWindowVisible(hwnd) or (not allow_minimized and self.u.IsIconic(hwnd)):return False
        # Window captions can be empty or change during activation. Verify
        # the actual executable and standard installation layout instead.
        from chat_discovery import log_from_executable
        executable=self.executable_path(hwnd)
        return bool(executable and log_from_executable(executable) is not None)
    def executable_path(self,hwnd):
        if not hwnd:return None
        h=self.k.OpenProcess(0x1000,False,self.pid(hwnd)) # Executable identity only.
        if not h:return None
        try:
            buf=self.C.create_unicode_buffer(32768);size=self.W.DWORD(len(buf))
            return buf.value if self.k.QueryFullProcessImageNameW(h,0,buf,self.C.byref(size)) else None
        finally:self.k.CloseHandle(h)
    def game_executable(self):
        found=[]
        @self.callback
        def visit(hwnd,_):
            if self.game_window(hwnd,allow_minimized=True):found.append(hwnd)
            return True
        self.u.EnumWindows(visit,0)
        return self.executable_path(found[0]) if len(found)==1 else None
    def foreground_context(self):
        # Classify one foreground HWND snapshot, not two independent reads.
        hwnd=self.u.GetForegroundWindow()
        if not hwnd:return 'none', None
        if self.pid(hwnd)==os.getpid():return 'own', hwnd
        if self.game_window(hwnd):return 'game', hwnd
        return 'other', hwnd
    def foreground_game(self):
        hwnd=self.u.GetForegroundWindow()
        return hwnd if self.game_window(hwnd) else None
    def key_down(self,vk):return bool(self.u.GetAsyncKeyState(vk)&0x8000)
    def find_game(self):
        found=[]
        @self.callback
        def visit(hwnd,_):
            if self.game_window(hwnd):found.append(hwnd)
            return True
        self.u.EnumWindows(visit,0)
        return found[0] if len(found)==1 else None
    def focus_game(self,hwnd):
        return self.game_window(hwnd) and bool(self.u.SetForegroundWindow(hwnd) or self.u.GetForegroundWindow()==hwnd)
    def is_game_focused(self,hwnd):return self.u.GetForegroundWindow()==hwnd and self.game_window(hwnd)
    def keys_held(self):return any(self.u.GetAsyncKeyState(k)&0x8000 for k in (0x0D,0x10,0x11,0x12,0x5B,0x5C,ord('Y'),ord('U'),ord('V')))
    def _events(self,items):
        events=(self.INPUT*len(items))(*(self.INPUT(1,self.UNION(ki=self.KEYBDINPUT(k,0,2 if up else 0,0,0))) for k,up in items))
        return self.u.SendInput(len(events),events,self.C.sizeof(self.INPUT))==len(events)
    def press(self,key):return self._events([(key,False),(key,True)])
    def paste(self):return self._events([(0x11,False),(ord('V'),False),(ord('V'),True),(0x11,True)])
