"""Tray callbacks queue actions; only the Tk thread changes the overlay."""
import queue
import threading

class TrayController:
    def __init__(self):
        import pystray
        from PIL import Image, ImageDraw
        self.actions=queue.SimpleQueue()
        self.closed=False
        self.error=False
        image=Image.new('RGBA',(64,64),(0,0,0,0))
        draw=ImageDraw.Draw(image)
        draw.rounded_rectangle((3,5,60,55),radius=12,fill='#2469cb')
        draw.polygon([(14,48),(12,62),(31,52)],fill='#2469cb')
        for y in (19,29,39):
            draw.rounded_rectangle((15,y,48,y+4),radius=2,fill='white')
        def action(name):
            def callback(icon,item):
                if not self.closed:self.actions.put(name)
            return callback
        self.icon=pystray.Icon('CS2ChatTranslator',image,'CS2 Chat Translator',pystray.Menu(
            pystray.MenuItem('Settings',action('settings'),default=True),
            pystray.MenuItem('Show translator',action('show')),
            pystray.MenuItem('Hide translator',action('hide')),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('Check for updates',action('updates')),
            pystray.MenuItem('Exit translator',action('exit'))))
        self.thread=threading.Thread(target=self._run,name='Translator tray',daemon=True)
        self.thread.start()
    def _run(self):
        try:self.icon.run(setup=self._setup)
        except Exception:self.error=True
    def _setup(self,icon):
        if self.closed:icon.stop()
        else:icon.visible=True
    def drain(self):
        while not self.closed:
            try:yield self.actions.get_nowait()
            except queue.Empty:return
    def close(self):
        if self.closed:return
        self.closed=True
        try:self.icon.stop()
        except Exception:pass
