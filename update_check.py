"""Manual release check in a separate process, never in the offline engine."""
import json
import re
import urllib.request
import urllib.error
VERSION='19.5'
PAGE='https://github.com/w0uFF/cs2-Chat-Translator/releases'
API='https://api.github.com/repos/w0uFF/cs2-Chat-Translator/releases/latest'
def version_tuple(tag):
    if not isinstance(tag,str) or not re.fullmatch(r'v?\d+\.\d+(?:\.\d+)?',tag):
        raise ValueError('Unknown version format')
    parts=tuple(int(x) for x in tag.lstrip('v').split('.'))
    return parts+(0,)*(3-len(parts))
def compare_release(data,current=VERSION):
    if not isinstance(data,dict) or data.get('draft') or data.get('prerelease'):
        raise ValueError('Not a stable release')
    tag=data.get('tag_name')
    return ('available' if version_tuple(tag)>version_tuple(current) else 'current',tag)
def check_release():
    request=urllib.request.Request(API,headers={'Accept':'application/vnd.github+json','User-Agent':'CS2-Chat-Translator-Update-Check'})
    try:
        with urllib.request.urlopen(request,timeout=8) as response:
            raw=response.read(262145)
            if len(raw)>262144:raise ValueError('Response too large')
            return compare_release(json.loads(raw))
    except urllib.error.HTTPError as exc:
        if exc.code==404:return 'none',None
        raise
def main():
    import tkinter as tk
    import webbrowser
    import queue
    import threading
    root=tk.Tk();root.title('CS2 Chat Translator — Updates');root.resizable(False,False)
    root.attributes('-topmost',True)
    label=tk.Label(root,text=f'Installed version: {VERSION}\nChecking for updates…',padx=28,pady=20,justify='left')
    label.pack()
    result=queue.Queue()
    def worker():
        try:result.put(check_release())
        except Exception:result.put(('error',None))
    def finish():
        try:status,tag=result.get_nowait()
        except queue.Empty:
            root.after(100,finish);return
        if status=='available':
            label.configure(text=f'Installed version: {VERSION}\nNew release: {tag}')
            tk.Button(root,text='Open official download page',command=lambda:webbrowser.open(PAGE)).pack(pady=5)
        else:
            label.configure(text=f'Installed version: {VERSION}\n'+{'current':'No newer stable release found.','none':'No stable release has been published yet.','error':'Could not check for updates. Try again later.'}[status])
        tk.Button(root,text='Close',command=root.destroy).pack(pady=(4,14))
    threading.Thread(target=worker,daemon=True).start()
    root.after(100,finish);root.mainloop()
if __name__=='__main__':main()
