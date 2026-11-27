"""Opt-in native CS2 chat configuration experiment; no generated input."""
from dataclasses import dataclass
from pathlib import Path
import os
import tempfile
import time
import unicodedata
from chat_discovery import log_from_executable, HOTKEYS

NAME = 'multilingual_chat_pilot_pending.cfg'
MARKER = '// Multilingual Chat Pilot: generated chat only\n'
EMPTY = MARKER + '// No pending message\n'
CONFIRM_KEYS = tuple(f'F{i}' for i in range(1,13) if i != 9)

def confirmation_binding(key, reserved=()):
    if key not in CONFIRM_KEYS or key in reserved:
        raise ValueError('Choose an unused confirmation key, distinct from chat and settings')
    return f'bind "{key}" "exec {NAME}"', HOTKEYS[key]

def serialize_chat(channel, text):
    """Fail closed on ambiguous command syntax; no arbitrary console commands."""
    command = {'all': 'say', 'team': 'say_team'}.get(channel)
    if command is None or not isinstance(text, str):
        raise ValueError('Invalid chat channel or message')
    text = text.strip()
    if not text or len(text.encode('utf-8')) > 120:
        raise ValueError('Native test requires 1–120 UTF-8 bytes; use Copy for longer messages')
    # Do not assume CS2 has JSON/Python-style escaping. Reject rather than
    # silently modify ambiguous text (including Unicode compatibility forms).
    for value in (text, unicodedata.normalize('NFKC', text)):
        if any(c in value for c in ('"', ';', '\\', '//')) or any(
                unicodedata.category(c).startswith('C') or c in '\u2028\u2029' for c in value):
            raise ValueError('Unsafe chat punctuation for native test; use Copy')
    return MARKER + command + ' "' + text + '"\n', text

@dataclass
class Pending:
    session: object
    channel: str
    text: str
    original: str
    own_name: str
    deadline: float
    pressed: float | None = None
    armed: bool = True

class NativeConfigDelivery:
    """Single-slot, best-effort expiry and echo acknowledgement, not exactly-once."""
    TTL = 10.0
    READ_GRACE = 0.18
    ECHO_GRACE = 2.0

    @staticmethod
    def paths_from_executable(executable):
        log = log_from_executable(executable)
        if log is None or not log.is_absolute() or not log.is_file():
            raise ValueError('CS2 and its console.log must be detected; add -condebug in Steam')
        cfg = log.parent / 'cfg'
        if not cfg.is_dir() or cfg.is_symlink() or cfg.resolve().parent != log.parent.resolve():
            raise ValueError('Standard CS2 configuration directory not found')
        return cfg.resolve(), log.resolve()

    @classmethod
    def from_executable(cls, executable, clock=time.monotonic):
        cfg, log = cls.paths_from_executable(executable)
        return cls(cfg, log, clock)

    @classmethod
    def clear_previous(cls, executable):
        cfg, log = cls.paths_from_executable(executable)
        path = cfg / NAME
        if path.exists() or path.is_symlink():
            cls(cfg, log)

    def matches_executable(self, executable):
        try:
            cfg, log = self.paths_from_executable(executable)
            return self.path == cfg / NAME and self.log == log
        except (OSError, ValueError):
            return False

    def __init__(self, cfg, log, clock=time.monotonic):
        self.path = Path(cfg) / NAME
        self.log = Path(log)
        self.clock = clock
        self.pending = None
        self._write(EMPTY)

    def _write(self, content):
        # Never replace a user-created configuration, junction target or symlink.
        if self.path.is_symlink():
            raise OSError('Native chat config is not a regular owned file')
        if self.path.exists():
            if not self.path.is_file():
                raise OSError('Native chat config is not a regular owned file')
            with self.path.open('rb') as f:
                if f.read(len(MARKER.encode('utf-8'))) != MARKER.encode('utf-8'):
                    raise OSError('Existing native chat config is not owned by translator')
        fd, tmp = tempfile.mkstemp(prefix='.chat-pilot-', suffix='.tmp', dir=self.path.parent)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(content.encode('utf-8'))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def cancel(self):
        if self.pending is not None and self.pending.armed:
            self._write(EMPTY)
        self.pending = None

    def stage(self, session, channel, text, original, own_name, key_down=False):
        self.cancel()
        if session is None or not own_name.strip() or key_down:
            raise ValueError('Game session, your CS2 name and released confirmation key required')
        content, text = serialize_chat(channel, text)
        self._write(content)
        self.pending = Pending(session, channel, text, original, own_name.strip(), self.clock()+self.TTL)
        return text

    def poll(self, session, key_down):
        p = self.pending
        if p is None:
            return None
        now = self.clock()
        if session != p.session:
            self.cancel()
            return 'cancelled'
        if now >= p.deadline:
            self.cancel()
            return 'unconfirmed' if p.pressed is not None else 'expired'
        if key_down and p.pressed is None:
            p.pressed = now
        if p.armed and p.pressed is not None and now-p.pressed >= self.READ_GRACE:
            self._write(EMPTY)
            p.armed = False
            p.deadline = min(p.deadline, now+self.ECHO_GRACE)
            return 'awaiting_echo'
        return None

    def acknowledge(self, row, session):
        p = self.pending
        if (p is None or session != p.session or self.clock() >= p.deadline or
                not row.get('from_log') or row.get('name') != p.own_name or
                row.get('channel') != p.channel or row.get('text','').strip() != p.text):
            return None
        # Exact own echo is evidence of a visible chat line, not proof of transport.
        self.cancel()
        return p.original
