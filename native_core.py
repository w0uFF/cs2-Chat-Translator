"""Independent, read-only text log pilot. No game commands or game memory."""
import json, os, re, subprocess, threading, queue, tempfile, unicodedata
from pathlib import Path
from dataclasses import dataclass, asdict
LANGUAGES = dict(en='English',fr='French',ru='Russian',sv='Swedish',de='German',es='Spanish',pl='Polish',tr='Turkish',pt='Portuguese',zh='Simplified Chinese',ja='Japanese',uk='Ukrainian',fi='Finnish',it='Italian')
def comparable_text(text):
    # Ignore case, whitespace and punctuation: cosmetic edits are not translation.
    return ''.join(c for c in unicodedata.normalize('NFKC',text).casefold() if not c.isspace() and not unicodedata.category(c).startswith('P'))

@dataclass
class Settings:
    read: str='en'
    send: str='en'
    write: str='read'
    opacity: int=85
    font: int=12
    originals: bool=False
    topmost: bool=True
    geometry: str='550x420+40+80'
    transparent: bool=False
    compact: bool=False
    cloud_approved: bool=False
    cloud_notice_seen: bool=False
    auto_send: bool=False
    channel: str='All Chat'
    focus_key: str='F8'
    all_key: str='Y'
    team_key: str='U'
    native_all: str='F11'
    native_team: str='F12'
    dual_keys: bool=False
    enter_shortcuts: bool=True
    local_configured: bool=False
    position_locked: bool=True
    layout_setup_seen: bool=False
    chat_keys_v7: bool=False
    chat_keys_v11: bool=False
    own_name: str=""
    native_confirm_key: str='Off'
    @classmethod
    def load(cls,path):
        try:
            raw=json.loads(Path(path).read_text(encoding='utf-8'))
            s=cls()
            for k in ('read','send'):
                if raw.get(k) in LANGUAGES: setattr(s,k,raw[k])
            if raw.get('write') in (*LANGUAGES, 'read', 'auto'):s.write=raw['write']
            for k,lo,hi in [('opacity',35,100),('font',9,24)]:
                v=raw.get(k)
                if type(v) is int and lo<=v<=hi: setattr(s,k,v)
            for k in ('originals','topmost','transparent','compact','cloud_approved','cloud_notice_seen','auto_send','dual_keys','enter_shortcuts','local_configured','position_locked','layout_setup_seen','chat_keys_v7','chat_keys_v11'):
                if type(raw.get(k)) is bool: setattr(s,k,raw[k])
            if isinstance(raw.get('own_name'),str):s.own_name=raw['own_name'].strip()[:80]
            if raw.get('channel') in ('All Chat','Team Chat'):s.channel=raw['channel']
            from chat_discovery import HOTKEYS
            if isinstance(raw.get('focus_key'),str) and raw['focus_key'] in HOTKEYS:s.focus_key=raw['focus_key']
            for k in ('all_key','team_key','native_all','native_team'):
                if isinstance(raw.get(k),str) and raw[k] in HOTKEYS and raw[k]!='Off':setattr(s,k,raw[k])
            if raw.get('native_confirm_key') in ('Off',*(f'F{i}' for i in range(1,13) if i!=9)):s.native_confirm_key=raw['native_confirm_key']
            g=raw.get('geometry','')
            if isinstance(g,str) and re.fullmatch(r'\d{3,4}x\d{3,4}[+-]\d{1,5}[+-]\d{1,5}',g): s.geometry=g
            return s
        except (OSError,ValueError,TypeError,AttributeError): return cls()
    def save(self,path):
        path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix='settings-',suffix='.tmp',dir=path.parent)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(asdict(self),f)
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
# Explicitly tagged text records only. Format coverage is provisional until real samples are checked.
CHAT=re.compile(r'^\s*(?:(?:\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2}\s+)|(?:\[[0-9:]+\]\s*))?\[(ALL|TEAM|T|CT)\]\s+([^:\r\n]{1,80})\s*:\s*(.{1,400})$',re.I)
def parse_line(line):
    line=line.lstrip('\ufeff').replace('\u200e','').replace('\u200f','')
    m=CHAT.fullmatch(line)
    if not m:return None
    channel,name,text=m.groups(); name=name.strip(); text=text.strip()
    if not name or not text or len(text.encode('utf-16-le'))//2>400 or any(ord(c)<32 for c in text+name):return None
    return {'name':name,'channel':'all' if channel.upper()=='ALL' else 'team','text':text}
class Tail:
    """Bounded binary tail, starts at EOF; handles partial UTF-8 records, truncation and rotation."""
    def __init__(self,path):
        self.path=Path(path); self.identity=None; self.offset=0; self.pending=b''; self.discard=False; self.anchor=b''
    def poll(self):
        try:
            with self.path.open('rb') as f:
                st=os.fstat(f.fileno()); ident=(st.st_dev,st.st_ino)
                if self.identity is None:
                    self.identity=ident; self.offset=st.st_size
                    if self.offset:
                        f.seek(self.offset-1); self.discard=f.read(1)!=b'\n'
                    f.seek(max(0,self.offset-64)); self.anchor=f.read(min(64,self.offset)); return []
                f.seek(max(0,self.offset-len(self.anchor)))
                if ident!=self.identity or st.st_size<self.offset or f.read(len(self.anchor))!=self.anchor:
                    self.identity=ident; self.offset=0; self.pending=b''; self.discard=False
                f.seek(self.offset); data=f.read(65536); self.offset=f.tell()
                f.seek(max(0,self.offset-64)); self.anchor=f.read(min(64,self.offset))
        except OSError:return []
        out=[]
        parts=data.split(b'\n')
        for i,part in enumerate(parts):
            complete=i<len(parts)-1
            if not self.discard:
                self.pending+=part
                if len(self.pending)>4096:self.pending=b''; self.discard=True
            if complete:
                if not self.discard:
                    try:
                        row=parse_line(self.pending.decode('utf-8').rstrip('\r'))
                        if row:out.append(row)
                    except UnicodeError:pass
                self.pending=b''; self.discard=False
        return out
def sanitize_diagnostics(value):
    allowed={'groq':{'openai/gpt-oss-120b','openai/gpt-oss-20b'},'cf':{'@cf/openai/gpt-oss-120b','@cf/openai/gpt-oss-20b'}}
    outcomes={'translate','ignore','uncertain','quota','temporary','blocked','invalid'}
    if not isinstance(value,list):return []
    out=[]
    for item in value[:4]:
        if not isinstance(item,dict):continue
        p,m,o=(item.get(k) for k in ('provider','model','outcome'))
        if all(isinstance(x,str) for x in (p,m,o)) and m in allowed.get(p,set()) and o in outcomes:out.append(dict(provider=p,model=m,outcome=o))
    return out

class Bridge:
    """One in-flight request; isolated response queue for each child generation."""
    def __init__(self,script=None,timeout=6.0,command=None,env=None):
        self.script=script or Path(__file__).with_name('native_bridge.mjs')
        self.command=command or ['node',str(self.script)]
        self.env=env; self.timeout=timeout; self.proc=None; self.replies=None
        self.lock=threading.Lock(); self.state=threading.Lock(); self.closed=False
    @staticmethod
    def _read(proc,replies):
        try:
            while True:
                line=proc.stdout.readline(8193)
                if not line or len(line)>8192:break
                try:replies.put_nowait(line)
                except queue.Full:break
        except (OSError,ValueError,UnicodeError):pass
        finally:
            try:replies.put_nowait(None)
            except queue.Full:pass
    def _start(self):
        with self.state:
            if self.closed:raise OSError('closed')
            if self.proc is not None and self.proc.poll() is None:return self.proc,self.replies
            if self.proc is not None:self._dispose(self.proc)
            p=subprocess.Popen(self.command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',env=self.env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            q=queue.Queue(maxsize=2);self.proc=p;self.replies=q
            threading.Thread(target=self._read,args=(p,q),daemon=True).start()
            return p,q
    @staticmethod
    def _dispose(p):
        if p.poll() is None:
            try:p.kill()
            except OSError:pass
        try:p.wait(timeout=.5)
        except subprocess.TimeoutExpired:pass
        for stream in (p.stdin,p.stdout):
            try:stream.close()
            except (OSError,ValueError):pass
    def _reset(self,p):
        with self.state:
            if self.proc is p:
                self.proc=None;self.replies=None;self._dispose(p)
    def translate(self,text,target):
        failed={'status':'unavailable','display':text}
        with self.lock:
            p=None
            try:
                p,q=self._start()
                p.stdin.write(json.dumps({'text':text,'target':target,'consent':True},ensure_ascii=True)+'\n');p.stdin.flush()
                line=q.get(timeout=self.timeout)
                if line is None:raise ValueError('EOF')
                r=json.loads(line)
                if not isinstance(r,dict):raise ValueError('invalid response')
                diag=sanitize_diagnostics(r.get('diagnostics'))
                if diag:failed['diagnostics']=diag
                if r.get('decision')=='translate' and isinstance(r.get('translation'),str) and r['translation'].strip():return {'status':'translated','display':r['translation'],**({'diagnostics':diag} if diag else {})}
                if r.get('decision')=='ignore':return {'status':'original','display':text,**({'diagnostics':diag} if diag else {})}
                if r.get('decision')=='uncertain':return {'status':'uncertain','display':text,**({'diagnostics':diag} if diag else {})}
                if 'error' in r:return failed
                raise ValueError('invalid response')
            except (OSError,ValueError,AttributeError,queue.Empty):
                if p is not None:self._reset(p)
                return failed
    def close(self):
        with self.state:
            self.closed=True
            p,q=self.proc,self.replies;self.proc=None;self.replies=None
            if q is not None:
                try:q.put_nowait(None)
                except queue.Full:pass
            if p is not None:self._dispose(p)
