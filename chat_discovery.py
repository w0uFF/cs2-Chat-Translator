"""Discover only the standard CS2 log adjacent to the running executable."""
from pathlib import Path

HOTKEYS = {'Off':None, **{chr(i):i for i in range(65,91)}, **{f'F{i}':0x70+i-1 for i in range(1,13)}}

def log_from_executable(executable):
    if not executable:return None
    p=Path(executable)
    if p.name.casefold()!='cs2.exe':return None
    # game/bin/win64/cs2.exe -> game/csgo/console.log
    if len(p.parents)<3:return None
    if tuple(x.name.casefold() for x in p.parents[:3])!=('win64','bin','game'):return None
    return p.parents[2]/'csgo'/'console.log'

class FocusKey:
    """One action per physical key press; never intercepts keyboard input."""
    def __init__(self):self.down=False;self.key=None
    def update(self,key,down):
        if key!=self.key:
            self.key=key;self.down=bool(down);return False
        fired=bool(key is not None and down and not self.down)
        self.down=bool(down);return fired

class ReturnChord:
    """Latch modifiers at key-down, act only on release in the same game window."""
    def __init__(self):self.down=False;self.pending=None
    def update(self,down,shift,blocked,hwnd,enabled=True):
        result=None
        if not enabled or blocked or not hwnd:self.pending=None
        elif down and not self.down:self.pending=(hwnd,'all' if shift else 'team')
        elif self.pending and self.pending[0]!=hwnd:self.pending=None
        elif not down and self.down and self.pending:
            result=self.pending;self.pending=None
        self.down=down
        return result
