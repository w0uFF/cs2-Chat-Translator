"""Local-only translation. No chat text is sent over the network."""
import os, threading, argparse, time, sys, json, re
from pathlib import Path
from collections import OrderedDict
from native_core import LANGUAGES, comparable_text
for key,value in {'ARGOS_DEVICE_TYPE':'cpu','ARGOS_INTER_THREADS':'1','ARGOS_INTRA_THREADS':'1','OMP_NUM_THREADS':'1','MKL_NUM_THREADS':'1','ARGOS_COMPUTE_TYPE':'int8','ARGOS_CHUNK_TYPE':'MINISBD','ARGOS_MODEL_PROVIDER':'OPENNMT'}.items():
    os.environ[key]=value

class ModelNotInstalled(RuntimeError): pass

# Refuse Python network access in the actual local application and offline smoke test.
# Setup runs separately and may download the dependencies and language resources.
def deny_network(event,args):
    if event in {'socket.connect','socket.getaddrinfo','socket.gethostbyname','socket.gethostbyaddr','socket.sendto','socket.sendmsg'}:
        raise RuntimeError('Network access is disabled in offline translation mode')

def enable_offline():
    sys.addaudithook(deny_network)

# Argos reuses mutable translation objects across engine instances. Serialize registry
# access and identical model routes, while allowing distinct routes to run concurrently.
_REGISTRY_LOCK=threading.RLock()
_ROUTE_LOCKS={}

class ArgosEngine:
    def __init__(self, allow_download=False):
        self.allow_download=allow_download
        from argostranslate import package, translate
        self.package=package; self.translate=translate; self.index=None; self.routes={}; self.pairs=None; self.progress=""
    def installed_pairs(self):
        if getattr(self,"pairs",None) is None:
            self.pairs={(p.from_code,p.to_code) for p in self.package.get_installed_packages() if p.type=="translate"}
        return self.pairs
    def ensure(self,source,target):
        if source==target:return
        installed=self.installed_pairs()
        if (source,target) in installed:return
        if not getattr(self,"allow_download",False):
            raise ModelNotInstalled(f"Missing language model {source} -> {target}; run Setup to repair.")
        self.progress=f"Downloading language model ({source} → {target})…"
        if self.index is None:
            self.package.update_package_index();self.index={(p.from_code,p.to_code):p for p in self.package.get_available_packages() if p.type=='translate'}
        pair=(source,target)
        if pair not in self.index:raise LookupError('Language pair unavailable')
        self.package.install_from_path(self.index[pair].download())
        self.pairs=None
        self.refresh_languages()
        if pair not in self.installed_pairs():
            raise RuntimeError(f'Model installation did not register {source} -> {target}')
    def refresh_languages(self):
        self.routes={};self.languages=None
        clear=getattr(self.translate.get_installed_languages,'cache_clear',None)
        if clear is not None:clear()
    def route(self,source,target):
        if not hasattr(self,"routes"):self.routes={}
        key=(source,target)
        if key in self.routes:return self.routes[key]
        if getattr(self,"languages",None) is None:
            self.languages={lang.code:lang for lang in self.translate.get_installed_languages()}
        a,b=self.languages.get(source),self.languages.get(target)
        route=a.get_translation(b) if a is not None and b is not None else None
        if route is not None:self.routes[key]=route
        return route
    def translate_pair(self,text,source,target):
        self.ensure(source,target)
        with _REGISTRY_LOCK:
            route=self.route(source,target)
            if route is None:
                self.refresh_languages()
                route=self.route(source,target)
            lock=_ROUTE_LOCKS.setdefault((source,target),threading.Lock())
        if route is None:
            raise RuntimeError(f'Installed model could not load translation direction {source} -> {target}')
        self.progress=f"Translating ({source} → {target})…"
        with lock:return route.translate(text)
    def run(self,text,source,target):
        if source==target:return text
        # Prefer already-installed direct model, otherwise English pivot.
        pairs=self.installed_pairs()
        route=[source,target] if (source,target) in pairs or 'en' in (source,target) else [source,'en',target]
        for a,b in zip(route,route[1:]):
            text=self.translate_pair(text,a,b)
        return text

def detect(text):
    from langdetect import DetectorFactory, detect_langs
    DetectorFactory.seed=0
    normalized=text.strip().casefold()
    if normalized in {'hi','hello','hey','thanks','thank you','good luck','have fun','good game','nice','yes','no'}:return 'en'
    if normalized in {'bonjour','salut','merci','bonne chance','oui','non'}:return 'fr'
    if normalized in {'привет','спасибо','да','нет','пока'}:return 'ru'
    if re.fullmatch(r'(?:hi|hello|hey|thanks|good luck|nice|good job|well played)[ !,.?]+(?:team|guys|everyone|all|mate)[ !,.?]*',normalized):return 'en'
    result=detect_langs(text)
    if not result or result[0].prob<.75:return None
    return 'zh' if result[0].lang in ('zh-cn','zh-tw') else result[0].lang

class LocalBridge:
    local=True
    def __init__(self,engine=None,detector=detect):
        self.engine=engine;self.detector=detector;self.cache=OrderedDict();self.warmed=set();self.closed=threading.Event()
    def warm(self,source,target):
        # Only installed models: never download on the startup warm-up path.
        if self.closed.is_set() or source==target or (source,target) in self.warmed:return
        try:
            if self.engine is None:self.engine=ArgosEngine()
            if not hasattr(self.engine,'installed_pairs'):return
            if (source,target) not in self.engine.installed_pairs():return
            self.engine.translate_pair(SAMPLES[source],source,target);self.warmed.add((source,target))
        except Exception:pass
        finally:
            if self.engine is not None and hasattr(self.engine,'progress'):self.engine.progress=''
    @property
    def progress(self):return getattr(self.engine,'progress','')
    def translate(self,text,target,source_hint=None,queue_ms=0):
        start=time.perf_counter()
        result=self._translate(text,target,source_hint)
        # Timing only; no chat content, usernames or credentials.
        try:
            directory=Path(os.getenv('LOCALAPPDATA',str(Path.home())))/'MultilingualChatPilot'/'offline'
            directory.mkdir(parents=True,exist_ok=True); log=directory/'translation-timing.log'
            if log.exists() and log.stat().st_size>128000:log.unlink()
            with log.open('a',encoding='utf-8') as f:f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {result['status']} {result.get('reason','ok')} source={result.get('source','unknown')} target={target} queue={queue_ms}ms detect={result.get('detect_ms',0)}ms inference={result.get('inference_ms',0)}ms total={round((time.perf_counter()-start)*1000)}ms\n")
        except OSError:pass
        finally:
            if self.engine is not None and hasattr(self.engine,'progress'):self.engine.progress=''
        return result
    def _translate(self,text,target,source_hint=None):
        fail={'status':'unavailable','display':text}
        if self.closed.is_set() or target not in LANGUAGES or not text.strip() or len(text.encode('utf-16-le'))//2>400:return fail
        key=(text,target,source_hint)
        if key in self.cache:
            self.cache.move_to_end(key);return dict(self.cache[key],reason="cache_hit",detect_ms=0,inference_ms=0)
        source=None;detect_ms=0;infer_at=None
        try:
            if text.strip().casefold() in {'gg','glhf','hf','nt','wp','gj','lol','afk','eco','ggwp','ns'}:r={'status':'original','display':text,'reason':'universal_abbreviation'}
            else:
                detected_at=time.perf_counter()
                # An explicitly selected typing language is authoritative, not a guess.
                if source_hint in LANGUAGES:source=source_hint
                else:
                    try:source=self.detector(text)
                    except Exception:source=None
                detect_ms=round((time.perf_counter()-detected_at)*1000)
                if source not in LANGUAGES:return {'status':'uncertain','display':text,'reason':'language_detection','detect_ms':detect_ms}
                if source==target:r={'status':'original','display':text,'source':source,'detect_ms':detect_ms,'reason':'same_language'}
                else:
                    infer_at=time.perf_counter()
                    if self.engine is None:self.engine=ArgosEngine()
                    out=self.engine.run(text,source,target)
                    inference_ms=round((time.perf_counter()-infer_at)*1000)
                    if not isinstance(out,str) or not out.strip() or len(out)>1000:return dict(fail,reason='invalid_model_output',source=source,detect_ms=detect_ms,inference_ms=inference_ms)
                    if comparable_text(out)==comparable_text(text):return dict(fail,reason='unchanged_model_output',source=source,detect_ms=detect_ms,inference_ms=inference_ms)
                    r={'status':'translated','display':out,'source':source,'detect_ms':detect_ms,'inference_ms':inference_ms}
            self.cache[key]=r
            if len(self.cache)>512:self.cache.popitem(last=False)
            return dict(r)
        except ModelNotInstalled:
            return dict(fail,model_missing=True,reason="missing_model",source=source or 'unknown',detect_ms=detect_ms,inference_ms=round((time.perf_counter()-infer_at)*1000) if infer_at is not None else 0)
        except Exception as exc:
            return dict(fail,reason=type(exc).__name__,source=source or 'unknown',detect_ms=detect_ms,inference_ms=round((time.perf_counter()-infer_at)*1000) if infer_at is not None else 0)
    def close(self):self.closed.set()

SAMPLES={'en':'Hello, good luck! Have fun.', 'fr':'Bonjour, bonne chance ! Amusez-vous bien.', 'ru':'Привет, удачи! Хорошей игры.', 'sv':'Hej, lycka till! Ha så kul.', 'de':'Hallo, viel Glück! Viel Spaß.', 'es':'Hola, buena suerte. Diviértete.', 'pl':'Cześć, powodzenia! Miłej zabawy.', 'tr':'Merhaba, iyi şanslar! İyi eğlenceler.', 'pt':'Olá, boa sorte! Divirta-se.', 'zh':'你好，祝你好运！玩得开心。', 'ja':'こんにちは、幸運を祈ります。楽しんでください。', 'uk':'Привіт, удачі! Гарної гри.', 'fi':'Hei, onnea! Pidä hauskaa.', 'it':'Ciao, buona fortuna! Divertiti.'}

def required_pairs():
    return [(a,b) for code in LANGUAGES if code!='en' for a,b in [('en',code),(code,'en')]]

def report_progress(path,percent,message):
    if not path:return
    path=Path(path);tmp=path.with_suffix('.models.tmp')
    try:
        tmp.write_text(json.dumps({'percent':percent,'message':message,'state':'running'}),encoding='utf-8')
        os.replace(tmp,path)
    except OSError:pass # cosmetic only; installer logs still record results

def setup(offline=False,status_path=None):
    if offline:enable_offline()
    os.environ['ARGOS_DEBUG']='1'
    engine=ArgosEngine(allow_download=not offline)
    pairs=required_pairs()
    if not offline:
        for i,(a,b) in enumerate(pairs):
            report_progress(status_path,65+int(12*i/len(pairs)),f'Preparing language models ({i+1}/{len(pairs)})')
            print(f'Preparing {a} -> {b} ...',flush=True);engine.ensure(a,b)
    for i,(a,b) in enumerate(pairs):
        start,end=(84,89) if offline else (77,84)
        report_progress(status_path,start+int((end-start)*i/len(pairs)),f'Checking offline languages ({i+1}/{len(pairs)})' if offline else f'Preparing translation resources ({i+1}/{len(pairs)})')
        text=SAMPLES[a]
        print(f'Checking {a} -> {b} ...',flush=True)
        out=engine.run(text,a,b)
        if not isinstance(out,str) or not out.strip() or out.strip()==text.strip():raise RuntimeError(f'Invalid model output for {a} -> {b}')
        print(f'{a} -> {b}: OK',flush=True)

def main():
    parser=argparse.ArgumentParser();group=parser.add_mutually_exclusive_group();group.add_argument('--setup',action='store_true');group.add_argument('--verify-offline',action='store_true');parser.add_argument('--status-path');args=parser.parse_args()
    if args.setup or args.verify_offline:setup(offline=args.verify_offline,status_path=args.status_path);return
    enable_offline()
    import tkinter as tk
    from tkinter import messagebox
    from native_chat import ChatWindow
    mutex=None
    if os.name=='nt':
        import ctypes as C
        from ctypes import wintypes as W
        k=C.WinDLL('kernel32',use_last_error=True)
        k.CreateMutexW.argtypes=[C.c_void_p,W.BOOL,W.LPCWSTR];k.CreateMutexW.restype=W.HANDLE
        k.CloseHandle.argtypes=[W.HANDLE];k.CloseHandle.restype=W.BOOL
        C.set_last_error(0);mutex=k.CreateMutexW(None,False,'Local\\MultilingualChatPilotOffline')
        if not mutex:raise OSError('Unable to create instance lock')
        if C.get_last_error()==183:
            k.CloseHandle(mutex);return
    try:
        root=tk.Tk();ChatWindow(root,bridge=LocalBridge(),outgoing_bridge=LocalBridge());root.mainloop()
    finally:
        if mutex:k.CloseHandle(mutex)
if __name__=='__main__':main()
