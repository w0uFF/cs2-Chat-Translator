"""Native desktop pilot; all Tk calls run on the UI thread."""
import os, queue, re, threading, time, tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from collections import deque
from chat_echo import EchoTracker
from native_core import Settings, Tail, Bridge, LANGUAGES, comparable_text
from overlay_input import set_clickthrough
from chat_send import SendSequence, Win32Input
from chat_discovery import HOTKEYS, FocusKey, log_from_executable

class ChatWindow:
    MIN_CHAT_WIDTH=420
    MIN_CHAT_HEIGHT=180
    def __init__(self, root, settings_path=None, bridge=None, input_api=None, prompt_on_start=False, outgoing_bridge=None):
        self.root=root; self.path=Path(settings_path or Path(os.getenv('LOCALAPPDATA',str(Path.home())))/'MultilingualChatPilot'/'settings.json')
        self.settings=Settings.load(self.path); self.bridge=bridge or Bridge(); self.local_mode=bool(getattr(self.bridge,"local",False)); self.tail=None; self.rows=deque(maxlen=100); self.epoch=0; self.draft_epoch=0; self.next_id=0; self.closed=False
        self.outgoing_bridge=outgoing_bridge;self.outgoing_jobs=queue.PriorityQueue(maxsize=8) if outgoing_bridge is not None else None;self.warm_epoch=0;self.echo=EchoTracker();self.pending_echo=None
        self.jobs=queue.PriorityQueue(maxsize=17); self.job_sequence=0; self.results=queue.Queue(); self.stop=threading.Event(); self.consent=threading.Event(); self.log_consent=threading.Event()
        self.worker=threading.Thread(target=self.run_jobs,daemon=True); self.worker.start()
        self.outgoing_worker=threading.Thread(target=self.run_jobs,args=(self.outgoing_jobs,self.outgoing_bridge),daemon=True) if self.outgoing_bridge is not None else None
        if self.outgoing_worker:self.outgoing_worker.start()
        s=self.settings;
        if self.local_mode and not s.local_configured:s.auto_send=True;s.local_configured=True
        if self.local_mode and not s.chat_keys_v7:
            # Preserve custom keys; retire the old Enter shortcut and request one-time setup.
            s.enter_shortcuts=False;s.layout_setup_seen=False;s.chat_keys_v7=True
            if not s.dual_keys:s.all_key,s.team_key,s.native_all,s.native_team='Y','U','F11','F12'

        if self.local_mode and not s.chat_keys_v11:
            s.focus_key='Off';s.enter_shortcuts=False;s.dual_keys=True
            s.native_all=s.all_key;s.native_team=s.team_key;s.chat_keys_v11=True
        self.native_chat_expected=False;self.send_deadline=None;self.notice_until=0
        width,height,x,y=re.fullmatch(r'(\d+)x(\d+)([+-]\d+)([+-]\d+)',s.geometry).groups()
        recovered=int(width)<self.MIN_CHAT_WIDTH or int(height)<self.MIN_CHAT_HEIGHT
        if recovered:
            default=Settings().geometry.split('+',1)[0];s.geometry=default+x+y
        root.title('Multilingual Chat — private pilot'); root.configure(bg='#101216'); root.geometry(s.geometry); root.minsize(self.MIN_CHAT_WIDTH,self.MIN_CHAT_HEIGHT); root.protocol('WM_DELETE_WINDOW',self.close)
        root.overrideredirect(True); root.attributes('-alpha',1.0)
        self.own_name=tk.StringVar(value=s.own_name)
        self.write=tk.StringVar(value={'read':'Same as Read in','auto':'Auto detect'}.get(s.write,LANGUAGES.get(s.write,'Same as Read in')));self.read=tk.StringVar(value=LANGUAGES[s.read]); self.send=tk.StringVar(value=LANGUAGES[s.send]); self.originals=tk.BooleanVar(value=s.originals); self.top=tk.BooleanVar(value=True); self.alpha=tk.IntVar(value=s.opacity); self.font=tk.IntVar(value=s.font); self.opt=tk.BooleanVar(value=False); self.live_log=tk.BooleanVar(value=False); self.draft=tk.StringVar(); self.preview=None; self.follow=tk.BooleanVar(value=True); self.log_open=False
        self.auto_send=tk.BooleanVar(value=s.auto_send); self.channel=tk.StringVar(value=s.channel); self.send_intent=None; self.sending=False
        if input_api is None and os.name=='nt':
            try:input_api=Win32Input()
            except OSError:pass
        self.input_api=input_api; self.focus_key=tk.StringVar(value=s.focus_key); self.key_edge=FocusKey(); self.enter_shortcuts=tk.BooleanVar(value=s.enter_shortcuts); self.channel_edges={'all':FocusKey(),'team':FocusKey()}; self.channel_pending=None; self.all_key=tk.StringVar(value=s.all_key); self.team_key=tk.StringVar(value=s.team_key); self.native_all=tk.StringVar(value=s.native_all); self.native_team=tk.StringVar(value=s.native_team); self.dual_keys=tk.BooleanVar(value=s.dual_keys); self.pending_hidden=False; self.chat_height=180; self.game_return=None; self.next_discovery=0; self.manual_log=False; self.hotkey_job=None;self.focus_job=None
        if self.local_mode and self.focus_key.get()=='F9':self.focus_key.set('F8')
        self.approved=s.cloud_approved;self.notice_seen=s.cloud_notice_seen or s.cloud_approved;self.notice_job=None
        self.sender=SendSequence(input_api,root.after,self.put_clipboard,root.clipboard_get) if input_api else None
        self.transparent=tk.BooleanVar(value=s.transparent); self.compact=tk.BooleanVar(value=s.compact); self.settings_open=False; self.drag=None; self.resizing=None; self.position_locked=tk.BooleanVar(value=s.position_locked); self.settings_edge=FocusKey(); self.supports_mouse_passthrough=os.name=='nt'; self.settings_return=None; self.layout_setup_seen=s.layout_setup_seen; self.settings_global_edge=FocusKey()
        style=ttk.Style(root); style.theme_use('clam')
        style.configure('.',background='#17191d',foreground='#eeeeee',font=('Segoe UI',10)); style.configure('TFrame',background='#17191d'); style.configure('TLabel',background='#17191d',foreground='#e7e7e7'); style.configure('TCheckbutton',background='#17191d',foreground='#e7e7e7',indicatorcolor='#353940'); style.configure('TButton',background='#292d32',foreground='#eeeeee',bordercolor='#41454c',padding=6); style.map('TButton',background=[('active','#42464c')],foreground=[('disabled','#777777')]); style.configure('TCombobox',fieldbackground='#292d32',foreground='#eeeeee',arrowcolor='#eeeeee',background='#292d32'); style.map('TCombobox',fieldbackground=[('readonly','#292d32')],foreground=[('readonly','#eeeeee')]); root.option_add('*TCombobox*Listbox.background','#292d32');root.option_add('*TCombobox*Listbox.foreground','#eeeeee'); style.configure('Accent.TLabel',foreground='#f68223',font=('Segoe UI',13,'bold'))
        frame=ttk.Frame(root,padding=4); frame.pack(fill='both',expand=True)
        header=ttk.Frame(frame);self.header=header;header.pack(fill='x'); title=ttk.Label(header,text='Chat',style='TLabel');title.pack(side='left'); title.bind('<ButtonPress-1>',self.start_drag);title.bind('<B1-Motion>',self.move_drag);header.bind('<ButtonPress-1>',self.start_drag);header.bind('<B1-Motion>',self.move_drag)
        ttk.Button(header,text='×',width=2,command=self.close).pack(side='right');ttk.Button(header,text='Settings',command=self.toggle_settings).pack(side='right',padx=4);self.mode_button=ttk.Button(header,command=self.toggle_mode);self.mode_button.pack(side='right')
        self.settings_window=tk.Toplevel(root);self.settings_window.title('Chat Translator — Settings');self.settings_window.withdraw();self.settings_window.configure(bg='#17191d');self.settings_window.protocol('WM_DELETE_WINDOW',self.hide_settings);self.settings_window.attributes('-topmost',True)
        settings_frame=ttk.Frame(self.settings_window,padding=12);settings_frame.pack(fill='both',expand=True)
        ttk.Label(settings_frame,text='Chat Translator settings',style='Accent.TLabel').pack(anchor='w',pady=(0,8))
        self.config=ttk.Frame(settings_frame);self.language_bar=ttk.Frame(settings_frame);self.language_bar.pack(fill='x',pady=2);bar=self.language_bar
        for title,var,callback in [('Read in',self.read,self.change_read),('Send in',self.send,self.change_send)]:
            ttk.Label(bar,text=title).pack(side='left',padx=(0,4)); cb=ttk.Combobox(bar,textvariable=var,values=list(LANGUAGES.values()),state='readonly',width=12); cb.pack(side='left',padx=(0,6)); cb.bind('<<ComboboxSelected>>',callback)
        if self.local_mode:
            bar=ttk.Frame(settings_frame);bar.pack(fill='x',pady=2);ttk.Label(bar,text='Write in').pack(side='left',padx=(0,4));cb=ttk.Combobox(bar,textvariable=self.write,values=['Same as Read in','Auto detect',*LANGUAGES.values()],state='readonly',width=20);cb.pack(side='left');cb.bind('<<ComboboxSelected>>',self.change_write)
        if self.local_mode:
            bar=ttk.Frame(settings_frame);bar.pack(fill='x',pady=2);ttk.Label(bar,text='Your CS2 name (optional)').pack(side='left');ttk.Entry(bar,textvariable=self.own_name,width=20).pack(side='left',padx=4)
        bar=ttk.Frame(self.config);bar.pack(fill='x')
        ttk.Checkbutton(bar,text='Local translation' if self.local_mode else 'Cloud translation',variable=self.opt,command=self.toggle_cloud).pack(side='left')
        ttk.Button(bar,text='Locate log manually',command=self.open_log).pack(side='left',padx=4)
        ttk.Button(bar,text='Auto detect',command=self.reset_discovery).pack(side='left')
        bar=ttk.Frame(self.config);bar.pack(fill='x',pady=4)
        if not self.local_mode:
            ttk.Label(bar,text='Focus chat key').pack(side='left');key=ttk.Combobox(bar,textvariable=self.focus_key,values=[k for k in HOTKEYS if not self.local_mode or k!='F9'],state='readonly',width=5);key.pack(side='left',padx=5);key.bind('<<ComboboxSelected>>',self.change_bindings)
        ttk.Checkbutton(bar,text='Send to CS2 on Enter',variable=self.auto_send,command=self.change_send_mode).pack(side='left')
        bar=ttk.Frame(self.config);bar.pack(fill='x',pady=2)
        ttk.Checkbutton(bar,text='Enable chat shortcuts' if self.local_mode else 'Use All / Team shortcuts',variable=self.dual_keys,command=self.change_bindings).pack(side='left')
        for label,var in [('All',self.all_key),('Team',self.team_key)]:
            ttk.Label(bar,text=label).pack(side='left'); cb=ttk.Combobox(bar,textvariable=var,values=[k for k in HOTKEYS if k!='Off' and (not self.local_mode or k!='F9')],state='readonly',width=4);cb.pack(side='left');cb.bind('<<ComboboxSelected>>',self.change_bindings)
        if not self.local_mode:
            bar=ttk.Frame(self.config);bar.pack(fill='x',pady=2)
            for label,var in [('CS2 send All',self.native_all),('Team',self.native_team)]:
                ttk.Label(bar,text=label).pack(side='left');cb=ttk.Combobox(bar,textvariable=var,values=[k for k in HOTKEYS if k!='Off' and (not self.local_mode or k!='F9')],state='readonly',width=4);cb.pack(side='left');cb.bind('<<ComboboxSelected>>',self.change_bindings)
        self.binding_help=ttk.Label(self.config,text='',wraplength=460);self.binding_help.pack(anchor='w');self.refresh_binding_help()
        # Enter submits only inside the composer. Y/U select the channel.
        bar=ttk.Frame(self.config);bar.pack(fill='x');ttk.Label(bar,text='Opacity').pack(side='left');tk.Scale(bar,from_=35,to=100,orient='horizontal',variable=self.alpha,command=lambda _:self.appearance(),length=135,bg='#17191d',fg='#eeeeee',highlightthickness=0).pack(side='left')
        ttk.Label(self.config,text='Local translation: no chat text leaves this PC. Models are installed during Setup.' if self.local_mode else 'New chat text is translated by Groq / Cloudflare. Use with participants’ agreement.',wraplength=460).pack(anchor='w')
        bar=ttk.Frame(self.config);bar.pack(fill='x',pady=4);ttk.Checkbutton(bar,text='Originals',variable=self.originals,command=self.appearance).pack(side='left');ttk.Checkbutton(bar,text='Follow',variable=self.follow,command=self.render).pack(side='left');ttk.Label(bar,text='Font').pack(side='left');tk.Spinbox(bar,from_=9,to=24,textvariable=self.font,width=3,command=self.appearance,state='readonly',readonlybackground='#292d32',fg='#eeeeee',buttonbackground='#292d32').pack(side='left'); self.trans_check=ttk.Checkbutton(self.config,text='Fully clear chat background (Windows)' ,variable=self.transparent,command=self.appearance);self.trans_check.pack(anchor='w')
        if os.name!='nt':self.trans_check.configure(state='disabled')
        self.status=tk.StringVar(value='Waiting for CS2 · automatic log discovery'); self.status_label=ttk.Label(settings_frame,textvariable=self.status,wraplength=500)
        self.config.pack(fill='x');self.status_label.pack(anchor='w',pady=8)
        ttk.Checkbutton(settings_frame,text='Lock chat position and size',variable=self.position_locked,command=self.change_lock).pack(anchor='w')
        reset_bar=ttk.Frame(settings_frame);reset_bar.pack(fill='x',pady=(4,0))
        ttk.Button(reset_bar,text='Reset size to default',command=self.reset_chat_size).pack(side='left',padx=(0,6))
        ttk.Button(reset_bar,text='Reset position to default',command=self.reset_chat_position).pack(side='left')
        ttk.Label(settings_frame,text='F9 in CS2 or Ctrl+Alt+F9 anywhere: settings. Unlock to drag or resize the chat, then lock it again.',wraplength=460).pack(anchor='w',pady=4)
        ttk.Button(settings_frame,text='Done',command=self.hide_settings).pack(side='right');ttk.Button(settings_frame,text='Exit translator',command=self.close).pack(side='left')
        self.history_frame=ttk.Frame(frame); self.history_frame.pack(fill='both',expand=True)
        # Reserve a slim row inside the chatbox, not over chat messages.
        self.settings_hint_row=tk.Frame(self.history_frame,bg='#101216',borderwidth=0,highlightthickness=0)
        self.settings_hint_row.pack(side='top',fill='x')
        self.settings_hint=tk.Label(self.settings_hint_row,text='Press Ctrl+Alt+F9 to open settings',font=('Segoe UI',9),fg='#9da0a7',bg='#101216',borderwidth=0,highlightthickness=0,padx=5,pady=1)
        self.settings_hint.pack(side='right')
        self.history=tk.Text(self.history_frame,bg='#101216',fg='#ececec',wrap='word',height=5,relief='flat',state='disabled',padx=5,pady=4); self.history.pack(side='left',fill='both',expand=True); scroll=ttk.Scrollbar(self.history_frame,orient='vertical',command=self.history.yview);self.scroll=scroll;self.history.configure(yscrollcommand=scroll.set); self.history.tag_configure('team',foreground='#83b7ec'); self.history.tag_configure('all',foreground='#e2c47b'); self.history.tag_configure('source',foreground='#9da0a7')
        self.pending_label=ttk.Label(frame,text="Translating…",wraplength=500)
        self.composer=ttk.Frame(frame); self.compose_bar=ttk.Frame(self.composer);self.compose_bar.pack(fill='x');self.channel_label=ttk.Combobox(self.compose_bar,textvariable=self.channel,values=['All Chat','Team Chat'],state='readonly',width=10);self.channel_label.pack(side='left');self.channel_label.bind('<<ComboboxSelected>>',lambda e:self.save_settings());ttk.Label(self.compose_bar,text='Send in').pack(side='left',padx=5); cb=ttk.Combobox(self.compose_bar,textvariable=self.send,values=list(LANGUAGES.values()),state='readonly',width=14);cb.pack(side='left');cb.bind('<<ComboboxSelected>>',self.change_send);self.entry=tk.Entry(self.composer,textvariable=self.draft,bg='#292d32',fg='#eeeeee',insertbackground='#eeeeee',relief='flat');self.entry.pack(fill='x',ipady=6);self.draft.trace_add('write',self.change_draft);self.entry.bind('<Return>',self.enter_draft);self.preview_label=ttk.Label(self.composer,text='Write in any language',wraplength=500);self.preview_label.pack(anchor='w',pady=4)
        bar=ttk.Frame(self.composer);bar.pack(fill='x');ttk.Button(bar,text='Translate draft',command=self.prepare).pack(side='left');self.copy=ttk.Button(bar,text='Copy translation',command=self.copy_preview,state='disabled');self.copy.pack(side='left',padx=5)
        if not self.sender:self.auto_send.set(False)
        self.footer=ttk.Frame(frame);self.footer.pack(fill='x');self.language_label=ttk.Label(self.footer,text='');self.resize_grip=tk.Label(self.footer,text='◢',fg='#f68223',bg='#17191d',cursor='sizing',width=3,padx=4,pady=3);self.resize_grip.pack(side='right');self.resize_grip.bind('<ButtonPress-1>',self.start_resize);self.resize_grip.bind('<B1-Motion>',self.move_resize)
        root.bind('<Escape>',self.leave_chat);root.bind('<ButtonRelease-1>',self.finish_layout_edit,add='+');self.root.update_idletasks();self.chat_height=max(self.MIN_CHAT_HEIGHT,self.root.winfo_height());self.entry.focus_set();self.set_mode(True);self.appearance()
        if self.local_mode and os.name=='nt' and not self.layout_setup_seen:self.root.after_idle(self.toggle_settings)
        if self.local_mode or self.approved:self.opt.set(True);self.live_log.set(True);self.consent.set();self.log_consent.set()
        if recovered:self.save_settings()
        self.warm_selected()
        self.tick_job=root.after(50,self.tick);self.hotkey_job=root.after(30,self.poll_focus_key)
        if prompt_on_start and not self.notice_seen and not self.local_mode:self.notice_job=root.after_idle(self.first_run_notice)

    def start_drag(self,e):
        if not self.position_locked.get():self.drag=(e.x_root,e.y_root,self.root.winfo_x(),self.root.winfo_y())
    def move_drag(self,e):
        if self.drag and not self.position_locked.get():
            x,y,a,b=self.drag;self.root.geometry(f'{a+e.x_root-x:+d}{b+e.y_root-y:+d}')
    def start_resize(self,e):
        if not self.position_locked.get():self.resizing=(e.x_root,e.y_root,self.root.winfo_width(),self.root.winfo_height())
    def minimum_chat_size(self):
        # Reserve the header, footer and usable history even while controls are hidden.
        width=max(self.MIN_CHAT_WIDTH,self.header.winfo_reqwidth()+8,self.footer.winfo_reqwidth()+8)
        height=max(self.MIN_CHAT_HEIGHT,self.header.winfo_reqheight()+self.footer.winfo_reqheight()+56)
        return width,height
    def move_resize(self,e):
        if self.resizing and not self.position_locked.get():
            x,y,w,h=self.resizing;extra=getattr(self,'extra_height',0);min_w,min_h=self.minimum_chat_size()
            self.chat_height=max(min_h,h+e.y_root-y-extra)
            self.root.geometry(f'{max(min_w,w+e.x_root-x)}x{self.chat_height+extra}')
    def finish_layout_edit(self,event=None):
        if self.drag or self.resizing:
            self.drag=None;self.resizing=None;self.save_settings()
    def apply_default_layout(self, size=False, position=False):
        # Geometry only; leave drafts, lock and all other preferences unchanged.
        self.drag=None;self.resizing=None
        width,height,x,y=re.fullmatch(r'(\d+)x(\d+)([+-]\d+)([+-]\d+)',Settings().geometry).groups()
        geometry=''
        if size:
            self.chat_height=int(height)
            geometry=f'{width}x{self.chat_height+getattr(self,"extra_height",0)}'
        if position:geometry+=x+y
        self.root.geometry(geometry);self.root.update_idletasks()
        self.layout();self.root.update_idletasks();self.save_settings()
        self.status.set('Default chat '+('size and position' if size and position else 'size' if size else 'position')+' restored')
    def reset_chat_size(self):self.apply_default_layout(size=True)
    def reset_chat_position(self):self.apply_default_layout(position=True)
    def reset_chat_layout(self):self.apply_default_layout(size=True,position=True)
    def change_lock(self):
        self.drag=None;self.resizing=None;self.layout();self.save_settings()
    def update_mouse_mode(self):
        if self.local_mode and self.supports_mouse_passthrough:
            through=(self.compact.get() or self.pending_hidden) and not (self.settings_open and not self.position_locked.get())
            if not set_clickthrough(self.root,through):self.status.set('Mouse pass-through could not be configured')
    def toggle_settings(self):
        if self.pending_hidden or self.sending:return
        self.cancel_focus_check()
        if self.settings_open:self.hide_settings();return
        self.settings_open=True;self.layout_setup_seen=True
        if self.input_api and hasattr(self.input_api,'foreground_game'):self.settings_return=self.input_api.foreground_game()
        self.settings_window.update_idletasks()
        w=self.settings_window.winfo_reqwidth();h=self.settings_window.winfo_reqheight();x=self.root.winfo_x()+self.root.winfo_width()+12;y=self.root.winfo_y()
        if x+w>self.root.winfo_screenwidth():x=max(0,self.root.winfo_x()-w-12)
        y=max(0,min(y,self.root.winfo_screenheight()-h));self.settings_window.geometry(f'+{max(0,x)}+{y}')
        self.settings_window.deiconify();self.settings_window.lift();self.settings_window.focus_force();self.layout();self.save_settings()
    def hide_settings(self):
        self.settings_open=False;self.settings_window.withdraw();self.layout();self.save_settings()
        hwnd=self.settings_return;self.settings_return=None
        if hwnd and self.input_api and self.input_api.source_focused():self.input_api.focus_game(hwnd)
    def toggle_mode(self):
        self.set_mode(not self.compact.get())
        if not self.compact.get():self.entry.focus_set()
    def layout(self):
        compact=self.compact.get(); editing=not compact and not self.pending_hidden
        show_controls=not self.local_mode or editing or (self.settings_open and not self.position_locked.get())
        if show_controls:
            self.header.pack(fill='x',before=self.history_frame);self.footer.pack(side='bottom',fill='x',before=self.history_frame)
        else:self.header.pack_forget();self.footer.pack_forget()
        if self.pending_hidden or (compact and self.notice_until>time.monotonic()):self.pending_label.pack(fill="x",before=self.history_frame)
        else:self.pending_label.pack_forget()
        if editing:self.composer.pack(side='bottom',fill='x',before=self.history_frame,pady=3)
        else:self.composer.pack_forget()
        if compact:self.scroll.pack_forget()
        else:self.scroll.pack(side='right',fill='y')
        self.root.update_idletasks()
        self.extra_height=self.composer.winfo_reqheight()+6 if editing else 0
        min_w,min_h=self.minimum_chat_size();self.chat_height=max(min_h,self.chat_height)
        self.root.minsize(min_w,min_h+self.extra_height)
        self.root.geometry(f'{max(min_w,self.root.winfo_width())}x{self.chat_height+self.extra_height}')
        self.root.attributes('-alpha',1.0 if editing else self.alpha.get()/100)
        self.update_mouse_mode()
    def set_mode(self,compact):
        if compact:self.cancel_focus_check()
        if compact and (self.sending or self.send_intent is not None):self.change_draft()
        self.pending_hidden=False;self.compact.set(compact);self.mode_button.configure(text='Write' if compact else 'Read')
        self.layout()
    def bindings_valid(self):
        if self.local_mode:
            keys=[self.all_key.get(),self.team_key.get()]
            return len(set(keys))==2 and all(k in HOTKEYS and k not in ('Off','F9') for k in keys)
        keys=[self.all_key.get(),self.team_key.get(),self.native_all.get(),self.native_team.get()]
        return len(set(keys))==4 and all(k in HOTKEYS and HOTKEYS[k] is not None for k in keys) and self.focus_key.get() not in keys
    def refresh_binding_help(self):
        if self.local_mode:
            self.binding_help.configure(text=f'Use the same chat keys in CS2: {self.all_key.get()} / {self.team_key.get()}. Enter to send, Esc to return.')
            return
        self.binding_help.configure(text=f'In CS2 keyboard settings, set All Chat to {self.native_all.get()} and Team Chat to {self.native_team.get()}. Then enable chat shortcuts above. Use {self.all_key.get()} / {self.team_key.get()} to write, Enter to send, Esc to cancel.')
    def change_bindings(self,event=None):
        self.refresh_binding_help()
        if self.dual_keys.get() and not self.bindings_valid():
            self.dual_keys.set(False);self.status.set('Choose two distinct chat keys' if self.local_mode else 'Choose four distinct keys, also different from the focus shortcut')
        self.save_settings()
    def language_summary(self):self.language_label.configure(text=f'Read: {self.read.get()}  ·  Send: {self.send.get()}')
    def code(self,var):return next(k for k,v in LANGUAGES.items() if v==var.get())
    def write_code(self):
        return {'Same as Read in':'read','Auto detect':'auto'}.get(self.write.get()) or self.code(self.write)
    def write_source(self):
        source=self.write_code();return self.code(self.read) if source=='read' else None if source=='auto' else source
    def warm_selected(self):
        if not self.local_mode or not hasattr(self.bridge,'warm'):return
        source=self.write_source() or 'en';target=self.code(self.send);read=self.code(self.read)
        self.warm_epoch+=1
        # Warm only outgoing routes on the dedicated lane; incoming models load on demand from disk.
        pairs=[(source,target)] if 'en' in (source,target) else [(source,'en'),('en',target)]
        if source==target:pairs=[]
        for a,b in dict.fromkeys(pairs):
            if a!=b:self.enqueue(('warm',0,self.warm_epoch,a,b))
    def change_write(self,event=None):
        self.change_draft();self.warm_selected();self.save_settings()
    def appearance(self):
        self.root.attributes('-topmost',True); self.root.attributes('-alpha',1.0 if not self.compact.get() and not self.pending_hidden else self.alpha.get()/100); self.history.configure(font=('Segoe UI',self.font.get()),bg='#101216'); self.language_summary()
        if os.name=='nt':
            try:
                key='#010203' if self.transparent.get() else ''
                self.root.attributes('-transparentcolor',key);self.history.configure(bg=key or '#101216')
                self.settings_hint_row.configure(bg=key or '#101216');self.settings_hint.configure(bg=key or '#101216')
            except tk.TclError:self.transparent.set(False)
        self.update_mouse_mode();self.render()
    def first_run_notice(self):
        self.notice_job=None
        if not self.closed and not self.notice_seen:
            self.opt.set(True);self.toggle_cloud()
    def toggle_cloud(self):
        if self.local_mode:
            self.change_consent();self.live_log.set(self.opt.get())
            if self.opt.get():self.log_consent.set()
            self.status.set("Local translation enabled" if self.opt.get() else "Local translation disabled");return
        if self.opt.get() and not self.approved:
            if not messagebox.askyesno('Enable translation','Chat text is sent to the shared gateway and Groq / Cloudflare for translation. Enable only with participants’ agreement. This choice is remembered; disable in Settings at any time.',parent=self.root):
                self.opt.set(False)
        self.notice_seen=True;self.approved=bool(self.opt.get());self.change_consent()
        self.live_log.set(self.approved)
        if self.approved:
            self.log_consent.set();self.status.set('Cloud translation enabled · new messages only')
        else:self.log_consent.clear()
        self.save_settings()
    def attach_log(self,path):
        path=Path(path)
        if self.tail and self.tail.path==path:return
        self.echo.clear();self.tail=Tail(path);self.tail.poll();self.log_open=True
        self.status.set('CS2 chat connected' if self.opt.get() else 'Chat connected · enable translation in Settings')
    def reset_discovery(self):
        self.manual_log=False;self.tail=None;self.next_discovery=0;self.status.set('Waiting for CS2 · automatic log discovery')
    def discover_log(self):
        if self.manual_log or not self.input_api or not hasattr(self.input_api,'game_executable'):return
        try:path=log_from_executable(self.input_api.game_executable())
        except (OSError,ValueError):path=None
        if path and path.is_file():self.attach_log(path)
        elif path:
            self.tail=None;self.log_open=False;self.status.set('CS2 found · console.log missing (add -condebug in Steam)')
        elif self.tail:
            self.tail=None;self.log_open=False;self.status.set('Waiting for CS2 · automatic log discovery')
    def open_log(self):
        path=filedialog.askopenfilename(filetypes=[('Text logs','*.log *.txt'),('All files','*')]);
        if path:self.manual_log=True;self.attach_log(path)
    def poll_focus_key(self):
        if self.closed:return
        try:
            api=self.input_api; key=None if self.local_mode else HOTKEYS.get(self.focus_key.get()); channel=None
            if api and hasattr(api,'key_down'):
                fired=self.key_edge.update(key, bool(key and api.key_down(key)))
                if self.local_mode:
                    settings_hit=self.settings_edge.update(0x78,api.key_down(0x78))
                    global_hit=self.settings_global_edge.update(0x78,api.key_down(0x78) and api.key_down(17) and api.key_down(18))
                    if global_hit or (settings_hit and (api.foreground_game() or api.source_focused())):
                        self.toggle_settings();fired=False
                dual=self.dual_keys.get() and self.bindings_valid()
                for ch,var in [('all',self.all_key),('team',self.team_key)]:
                    vk=HOTKEYS.get(var.get()) if dual else None
                    down=bool(vk and api.key_down(vk))
                    if self.channel_edges[ch].update(vk,down):
                        hwnd=api.foreground_game()
                        if hwnd and self.compact.get() and not self.settings_open and not self.sending and self.send_intent is None:self.channel_pending=(ch,vk,hwnd)
                    if self.channel_pending and self.channel_pending[:2]==(ch,vk) and not down:
                        if api.foreground_game()==self.channel_pending[2]:channel=ch
                        self.channel_pending=None
                if not dual or (self.channel_pending and api.foreground_game()!=self.channel_pending[2]):self.channel_pending=None
                if (fired or channel) and self.compact.get() and not self.settings_open and not self.sending and self.send_intent is None:
                    hwnd=api.foreground_game()
                    if hwnd:
                        self.game_return=hwnd
                        if channel:self.channel.set('All Chat' if channel=='all' else 'Team Chat')
                        if self.settings_open:self.hide_settings()
                        self.native_chat_expected=bool(self.local_mode and channel)
                        self.open_composer(hwnd)
        except (OSError,tk.TclError):pass
        self.hotkey_job=self.root.after(30,self.poll_focus_key)
    def cancel_focus_check(self):
        if self.focus_job is not None:
            self.root.after_cancel(self.focus_job);self.focus_job=None
    def chat_foreground(self):
        api=self.input_api
        if not api:return True
        if hasattr(api,'chat_focused'):return api.chat_focused(self.root)
        return api.source_focused()
    def composer_focused(self):
        if not self.chat_foreground():return False
        api=self.input_api
        if api and hasattr(api,'entry_focused'):return api.entry_focused(self.root,self.entry)
        return True
    def request_composer_focus(self,hwnd):
        api=self.input_api
        if not api:return False
        # Request foreground activation only while the original game is active.
        # Focus the actual Tk input after our window is activated, not just the wrapper.
        if not self.chat_foreground() and api.foreground_game()!=hwnd:return False
        self.root.update_idletasks()
        self.entry.focus_set()
        if not self.chat_foreground():
            if hasattr(api,'activate_chat'):api.activate_chat(self.root)
            else:self.entry.focus_force()
        if not self.chat_foreground():return False
        if hasattr(api,'entry_focused'):
            # Already foreground: this is local widget focus, not a background activation bypass.
            self.entry.focus_force()
        else:self.entry.focus_set()
        self.root.update_idletasks()
        if hasattr(api,'focus_entry') and not self.composer_focused():
            api.focus_entry(self.root,self.entry)
            self.root.update_idletasks()
        return self.composer_focused()
    def open_composer(self,hwnd):
        self.cancel_focus_check();self.notice_until=0;self.game_return=hwnd
        self.channel_label.configure(state='disabled' if self.native_chat_expected else 'readonly')
        self.set_mode(False);self.root.lift();self.root.update_idletasks()
        self.preview_label.configure(text='Opening chat…')
        self.request_composer_focus(hwnd)
        self.focus_job=self.root.after(50,self.verify_composer_focus)
    def verify_composer_focus(self,attempt=0):
        self.focus_job=None
        if self.closed or self.compact.get() or self.pending_hidden or self.sending or self.settings_open:return
        if self.composer_focused():
            self.entry.focus_set();self.preview_label.configure(text='Enter to send · Esc to return')
            self.status.set('Chat keyboard focus acquired');return
        self.preview_label.configure(text='Windows did not switch focus — click here to write. Draft preserved.')
        self.status.set('Chat focus not acquired')
        # A delayed map/style transition can make the first request fail. Retry only
        # while the original game window remains active; no input injection or bypass.
        if attempt<3 and self.game_return and (self.chat_foreground() or self.input_api.foreground_game()==self.game_return):
            self.request_composer_focus(self.game_return)
            self.focus_job=self.root.after(75,lambda:self.verify_composer_focus(attempt+1))
    def leave_chat(self,event=None,close_active_native=False):
        self.set_mode(True)
        hwnd=self.game_return;native_open=self.native_chat_expected;self.game_return=None;self.native_chat_expected=False;self.channel_label.configure(state='readonly')
        if hwnd and self.input_api:
            if self.input_api.source_focused():
                if self.input_api.focus_game(hwnd) and native_open and self.input_api.is_game_focused(hwnd):self.input_api.press(0x1B)
            elif close_active_native and native_open and self.input_api.is_game_focused(hwnd):
                self.input_api.press(0x1B)
        return 'break'
    def save_settings(self):
        try:Settings(read=self.code(self.read),send=self.code(self.send),write=self.write_code(),opacity=self.alpha.get(),font=self.font.get(),originals=self.originals.get(),topmost=True,geometry=f'{self.root.winfo_width()}x{self.chat_height}{self.root.winfo_x():+d}{self.root.winfo_y():+d}',transparent=self.transparent.get(),compact=self.compact.get(),cloud_approved=self.approved,cloud_notice_seen=self.notice_seen,auto_send=self.auto_send.get(),channel=self.channel.get(),focus_key=self.focus_key.get(),all_key=self.all_key.get(),team_key=self.team_key.get(),native_all=self.native_all.get(),native_team=self.native_team.get(),dual_keys=self.dual_keys.get(),enter_shortcuts=self.enter_shortcuts.get(),local_configured=self.settings.local_configured,position_locked=self.position_locked.get(),layout_setup_seen=self.layout_setup_seen,chat_keys_v7=self.settings.chat_keys_v7,chat_keys_v11=self.settings.chat_keys_v11,own_name=self.own_name.get().strip()[:80],native_confirm_key=getattr(self,'native_confirm_key',None).get() if hasattr(self,'native_confirm_key') else self.settings.native_confirm_key).save(self.path)
        except (OSError,tk.TclError):pass
    def change_read(self,event=None):
        self.epoch+=1;self.language_summary()
        if self.local_mode and self.write_code()=='read':self.change_draft()
        for r in self.rows:
            if not r.get('own_echo'):r.update(display=r['text'],status='original')
        self.render();self.warm_selected();self.save_settings()
    def change_send(self,event=None):self.language_summary();self.change_draft();self.warm_selected();self.save_settings()
    def change_draft(self,*args):
        was_hidden=self.pending_hidden;self.pending_echo=None;self.send_intent=None; self.sending=False; self.pending_hidden=False;self.send_deadline=None
        if was_hidden:self.layout()
        if self.sender:self.sender.cancel()
        self.draft_epoch+=1; self.preview=None; self.copy.configure(state='disabled'); self.preview_label.configure(text=f'Write in: {LANGUAGES.get(self.write_source(), "Auto detect")}' if self.local_mode else 'Write in any language')
    def change_consent(self):
        self.epoch+=1; self.change_draft()
        if not self.opt.get():self.live_log.set(False);self.log_consent.clear()
        if self.opt.get():self.consent.set(); self.status.set('Local translation enabled' if self.local_mode else 'Cloud enabled · drafts and samples; chat log requires separate consent')
        else:
            self.consent.clear(); self.status.set('Local translation disabled' if self.local_mode else 'Cloud translation disabled')
            for r in self.rows:
                if r['status']=='pending':r.update(status='original',display=r['text'])
            self.render()
    def change_log_consent(self):
        if self.live_log.get():
            if not self.opt.get():
                self.live_log.set(False);self.status.set('Enable cloud consent first');return
            if not messagebox.askyesno('Private chat translation','Enable only in a session where participants have agreed to cloud translation. New recognized chat message text will be sent to the configured gateway and its translation providers. Player names and channel metadata are not sent. Continue?',parent=self.root):
                self.live_log.set(False);return
            self.log_consent.set();self.status.set('Live chat translation enabled · new messages only')
        else:
            self.log_consent.clear();self.epoch+=1
            for r in self.rows:
                if r['status']=='pending':r.update(status='original',display=r['text'])
            self.status.set('Live chat translation disabled');self.render()
    def enqueue(self,job):
        priority=0 if job[0]=='draft' else 2 if job[0]=='warm' else 1
        # Keep incoming work off the outgoing lane.
        lane=self.outgoing_jobs if getattr(self,"outgoing_jobs",None) is not None and job[0] in ("draft","warm") else self.jobs
        if priority and lane.qsize()>=lane.maxsize-1:return False
        self.job_sequence+=1
        try:lane.put_nowait((priority,self.job_sequence,job,time.monotonic()));return True
        except queue.Full:return False
    def add(self,row,render=True):
        self.next_id+=1; r=dict(row,id=self.next_id,display=row['text'],status='original'); self.rows.append(r)
        own=self.echo.match(row,self.own_name.get()) if self.local_mode and row.get('from_log') else None
        if own is not None:
            r.update(display=own,status='original',own_echo=True)
        elif self.opt.get() and (not row.get('from_log',False) or self.log_consent.is_set()):
            kind='log' if row.get('from_log',False) else 'row'
            r['status']='pending' if self.enqueue((kind,r['id'],self.epoch,r['text'],self.code(self.read))) else 'unavailable'
        if render:self.render()
    def change_send_mode(self):
        self.change_draft()
        if self.auto_send.get() and not self.local_mode and not messagebox.askyesno('Private session chat sending','Use only in your agreed private session. Requires native chat keys matching your settings, normal in-match view with chat closed, and no competing windows. Windows input is attempted once; verify delivery yourself. Continue?',parent=self.root):self.auto_send.set(False)
        self.save_settings()
    def enter_draft(self,event=None):
        if self.sending or self.send_intent is not None:return 'break'
        if self.input_api and not self.composer_focused():
            self.preview_label.configure(text='Click the message field first — draft preserved');return 'break'
        if not self.draft.get().strip() and not self.sending and self.send_intent is None:
            self.draft.set('')
            return self.leave_chat()
        if self.local_mode and not self.auto_send.get():
            self.return_unsent('Automatic sending is disabled — draft saved');return 'break'
        self.prepare(send=self.auto_send.get());return 'break'
    def return_unsent(self,msg):
        # Invalidate queued/in-flight results before returning input to the game.
        self.change_draft();self.notice_until=time.monotonic()+4
        self.pending_label.configure(text=msg);self.preview_label.configure(text=msg)
        self.status.set(msg)
        self.leave_chat(close_active_native=True)
    def prepare(self,send=False):
        if self.sending or self.send_intent is not None:return
        t=self.draft.get().strip(); self.change_draft()
        if not t or len(t.encode('utf-16-le'))//2>400:
            if send and self.local_mode:self.return_unsent('Message too long — draft saved')
            else:self.preview_label.configure(text='Enter 1–400 characters')
            return
        if not self.opt.get():
            if send and self.local_mode:self.return_unsent('Translation disabled — draft saved')
            else:self.preview_label.configure(text='Enable translation first')
            return
        queued=self.enqueue(('draft',0,self.draft_epoch,t,self.code(self.send),self.write_source()) if self.local_mode else ('draft',0,self.draft_epoch,t,self.code(self.send)))
        if queued and send and self.sender:
            self.send_intent=(self.draft_epoch,'all' if self.channel.get()=='All Chat' else 'team');self.pending_hidden=True;self.pending_label.configure(text="Translating…");self.root.focus_set();self.layout()
            if self.local_mode:self.send_deadline=time.monotonic()+1.5
        elif send and self.local_mode:
            self.return_unsent("Translator busy — draft saved" if not queued else "Sending unavailable — draft saved");return
        self.preview_label.configure(text='Translating…' if queued else 'Busy — draft preserved')
    def run_jobs(self,lane=None,bridge=None):
        lane=self.jobs if lane is None else lane;bridge=self.bridge if bridge is None else bridge
        while not self.stop.is_set():
            try:_,_,job,queued_at=lane.get(timeout=.1)
            except queue.Empty:continue
            kind,i,e,t,target,*extra=job
            if not self.consent.is_set() or self.stop.is_set():continue
            if kind=='warm':
                if e==self.warm_epoch:bridge.warm(t,target)
                continue
            # Skip queued stale work after language changes or draft edits.
            if e!=(self.epoch if kind in ('row','log') else self.draft_epoch):continue
            if kind=='log' and not self.log_consent.is_set():continue
            try:
                if self.local_mode:r=bridge.translate(t,target,source_hint=extra[0] if extra else None,queue_ms=round((time.monotonic()-queued_at)*1000))
                else:r=bridge.translate(t,target)
            except Exception:r={'status':'unavailable','display':t}
            self.results.put((kind,i,e,r))
    def tick(self):
        if self.closed:return
        changed=False
        now=time.monotonic()
        if self.send_deadline is not None and now>=self.send_deadline:
            self.return_unsent("Translation timed out — draft saved")
        if self.notice_until and now>=self.notice_until:
            self.notice_until=0
            if not self.pending_hidden:self.pending_label.pack_forget()
        if now>=self.next_discovery:self.next_discovery=now+3;self.discover_log()
        if self.tail:
            for r in self.tail.poll():self.add(dict(r,from_log=True),render=False);changed=True
        while True:
            try:kind,i,e,r=self.results.get_nowait()
            except queue.Empty:break
            if not self.opt.get():continue
            if r.get('connection_error')=='authorization': self.status.set('Access rejected — close and run Configure_Connection.bat')
            elif r.get('connection_error')=='quota': self.status.set('Translation quota reached — try later')
            if kind in ('row','log') and e==self.epoch and (kind!='log' or self.log_consent.is_set()):
                for row in self.rows:
                    if row['id']==i:row.update(r);changed=True;break
            elif kind=='draft' and e==self.draft_epoch:
                if self.local_mode:
                    source=self.write_source();target=self.code(self.send)
                    # Never submit an unchanged cross-language draft, even if a backend
                    # mislabeled it as translated or auto detection chose the target.
                    if r['status'] in ('translated','original'):
                        unchanged=comparable_text(r['display'])==comparable_text(self.draft.get().strip())
                        same_explicit=source==target and r['status']=='original' and r.get('source')==target
                        if (r['status']=='original' or unchanged) and not same_explicit:
                            r=dict(r,status='unavailable',reason='unchanged_model_output')
                self.preview=r; self.preview_label.configure(text=r['display'] if r['status'] in ('translated','original') else ('No translation produced — check Write in / Send in; draft preserved' if r.get('reason')=='unchanged_model_output' else 'Language model missing — rerun Setup; draft preserved' if r.get('model_missing') else 'Language not recognized — select Write in in Settings; draft preserved' if r['status']=='uncertain' else 'Offline translation failed — draft preserved (see timing log)')); self.copy.configure(state='normal' if r['status'] in ('translated','original') else 'disabled')
                intent=self.send_intent;self.send_intent=None;self.send_deadline=None
                if intent and intent[0]==e and self.auto_send.get() and r['status'] in ('translated','original'):
                    use_dual=self.dual_keys.get()
                    if use_dual and not self.bindings_valid():
                        self.send_finished(False,'Invalid chat bindings — check Settings');continue
                    self.sending=True;key=HOTKEYS.get(self.native_all.get() if intent[1]=='all' else self.native_team.get()) if use_dual else None
                    if self.local_mode:key=HOTKEYS.get(self.all_key.get() if intent[1]=='all' else self.team_key.get())
                    self.pending_echo=(intent[1],r['display'],self.draft.get().strip()) if self.local_mode else None
                    self.sender.start(r['display'],intent[1],self.send_finished,chat_key=key, expected_target=self.game_return, chat_already_open=self.native_chat_expected)
                elif intent:
                    if self.local_mode:self.return_unsent(self.preview_label.cget("text"))
                    else:self.pending_hidden=False;self.set_mode(False)
        if self.local_mode and self.send_intent is not None:
            progress=getattr(self.outgoing_bridge or self.bridge,'progress','')
            if progress:self.status.set(progress)
            self.pending_label.configure(text=progress or "Translating…")
        if changed:self.render()
        self.tick_job=self.root.after(50,self.tick)
    def render(self):
        position=self.history.yview()[0]; self.history.configure(state='normal'); self.history.delete('1.0','end')
        for r in self.rows:
            self.history.insert('end',f"[{r['channel'].upper()}] {r['name']}: ",r['channel']); self.history.insert('end',r['display']+(f" [{r['status']}]" if r['status'] in ('pending','uncertain','unavailable') else '')+'\n')
            if self.originals.get() and r['display']!=r['text']:self.history.insert('end',r['text']+'\n','source')
        self.history.configure(state='disabled'); self.history.see('end') if self.follow.get() else self.history.yview_moveto(position)
    def put_clipboard(self,text):
        self.root.clipboard_clear();self.root.clipboard_append(text)
    def send_finished(self,ok,msg):
        self.sending=False
        pending=self.pending_echo;self.pending_echo=None
        if ok and pending:self.echo.record(*pending)
        if ok:
            self.draft.set('')
            self.game_return=None;self.native_chat_expected=False;self.channel_label.configure(state='readonly');self.set_mode(True)
        elif self.local_mode:
            self.return_unsent(msg);return
        else:
            self.pending_hidden=False;self.set_mode(False)
        self.status.set(msg)
        if not ok:self.preview_label.configure(text=msg)
    def copy_preview(self):
        if self.preview and self.preview['status'] in ('translated','original'):self.put_clipboard(self.preview['display'])
    def close(self):
        if self.closed:return
        self.closed=True;
        if self.sender:self.sender.cancel()
        self.stop.set();self.consent.clear();self.log_consent.clear()
        if getattr(self,"tick_job",None) is not None:
            self.root.after_cancel(self.tick_job);self.tick_job=None
        if self.hotkey_job is not None:self.root.after_cancel(self.hotkey_job);self.hotkey_job=None
        if self.notice_job is not None:self.root.after_cancel(self.notice_job);self.notice_job=None
        if self.focus_job is not None:self.root.after_cancel(self.focus_job);self.focus_job=None
        self.save_settings()
        self.bridge.close();self.worker.join(timeout=.5)
        if self.outgoing_bridge:self.outgoing_bridge.close();self.outgoing_worker.join(timeout=.5)
        self.root.destroy()
if __name__=='__main__':
    root=tk.Tk(); ChatWindow(root); root.mainloop()
