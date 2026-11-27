"""V19 standalone overlay with optional user-triggered native chat test."""
import time
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from chat_discovery import HOTKEYS
from native_chat import ChatWindow
from overlay_input import set_clickthrough
from native_cfg_delivery import NativeConfigDelivery, CONFIRM_KEYS, confirmation_binding


class MockDelivery:
    """In-process test sink only; never connects to a game or executes commands."""
    def __init__(self):
        self.records = []

    def submit(self, mode, text):
        if mode not in ('all', 'team', 'console') or not text.strip():
            raise ValueError('Invalid message')
        self.records.append((mode, text))


class V19ChatWindow(ChatWindow):
    FOCUS_RETRY_SECONDS = 1.2
    FOCUS_CLICK_SECONDS = 5.0
    FOCUS_SETTLE_SECONDS = 0.16
    FOREGROUND_GAP_SECONDS = 0.35
    def __init__(self, root, *args, mock_delivery=None, activity=None, hotkey_factory=None, **kwargs):
        self.tray = None
        self.tray_job = None
        self.tray_hidden = False
        self.tray_preview = False
        self.tray_settings = False
        self.update_process = None
        self.mock_delivery = mock_delivery
        self.native_delivery = None
        self.native_active_key = None
        self.native_ticket = None
        self.native_blocked = False
        self.native_cleaned_path = None
        self.native_hotkeys = None
        self.native_hotkey_ready = False
        self.opening_key = None
        self.activity = activity or (lambda: None)
        self.overlay_visible = True
        self.foreground_gap_since = None
        self.last_context = None
        self.focus_generation = 0
        self.focus_handoff_started = None
        self.focus_stable_since = None
        self.queued_preview = None
        self.v19_session = None
        super().__init__(root, *args, **kwargs)
        self.sender = None
        self.auto_send.set(False)
        for widget in self.config.winfo_children():
            for child in widget.winfo_children():
                if isinstance(child, ttk.Checkbutton) and child.cget('text') == 'Send to CS2 on Enter':
                    child.configure(text='Automatic delivery unavailable', state='disabled')
        if not self.local_mode:
            self.close()
            raise ValueError('V19 requires the offline translation engine')
        if mock_delivery is not None:
            self.channel_label.configure(values=['All Chat', 'Team Chat', 'Console (mock)'])
        # Do not subclass Tk's native window in the customer build. The native
        # WM_HOTKEY path is isolated to explicit test injection until diagnosed.
        # Production uses the earlier passive key-release path.
        if hotkey_factory is not None:
            try:
                self.native_hotkeys = hotkey_factory(root, self.input_api, self.on_registered_hotkey)
            except OSError:
                self.native_hotkeys = None
        self.native_confirm_key=tk.StringVar(value=self.settings.native_confirm_key)
        row=ttk.Frame(self.config);row.pack(fill='x',pady=2)
        ttk.Label(row,text='Native send confirmation').pack(side='left')
        self.native_key_select=ttk.Combobox(row,textvariable=self.native_confirm_key,values=('Off',*CONFIRM_KEYS),state='readonly',width=5)
        self.native_key_select.pack(side='left',padx=5)
        self.native_key_select.bind('<<ComboboxSelected>>',self.change_confirmation_key)
        self.native_send_button=ttk.Button(self.config,text='Enable native send test',command=self.toggle_native_delivery)
        self.native_send_button.pack(anchor='w',pady=2)
        self.trace_focus('startup passive hotkeys' if self.native_hotkeys is None else 'startup test hotkeys')
        self.entry.bind('<KeyPress>', self.ignore_opening_key, add='+')
        self.refresh_binding_help()
        self.update_mouse_mode()
        if self.input_api:
            context, _ = self.foreground_context()
            self.update_settings_hint(context)

    def start_tray(self):
        if self.tray is not None or self.closed:return
        try:
            from windows_tray import TrayController
            self.tray=TrayController()
            self.tray_job=self.root.after(100,self.poll_tray)
        except Exception:
            self.trace_focus('tray initialization failed')
            self.status.set('Tray icon unavailable — use Ctrl+Alt+F9 for settings')

    def poll_tray(self):
        self.tray_job=None
        if self.closed or self.tray is None:return
        if self.tray.error:
            self.trace_focus('tray worker failed')
            self.status.set('Tray icon unavailable — use Ctrl+Alt+F9 for settings')
            self.tray.close();self.tray=None
            return
        for action in self.tray.drain():
            self.tray_action(action)
            if self.closed:return
        self.tray_job=self.root.after(100,self.poll_tray)

    def tray_action(self,action):
        if self.closed:return
        if action=='exit':self.close()
        elif action=='settings':
            self.tray_hidden=False;self.tray_preview=True;self.tray_settings=True
            if not self.settings_open:self.toggle_settings()
            else:self.settings_window.deiconify();self.settings_window.lift()
            self.show_overlay(True)
        elif action=='show':
            self.tray_hidden=False;self.tray_preview=True;self.show_overlay(True)
        elif action=='hide':
            self.tray_hidden=True;self.tray_preview=False;self.tray_settings=False
            self.cancel_native_delivery();self.channel_pending=None
            self.sync_native_hotkeys(False);self.leave_chat(restore=False)
            if self.settings_open:
                self.settings_window.withdraw();self.settings_open=False
                self.settings_return=None;self.save_settings()
            self.show_overlay(False)
        elif action=='updates':self.check_updates()

    def check_updates(self):
        # Keep the translation process offline; refuse checks during CS2.
        if self.input_api is None or not hasattr(self.input_api,'game_executable'):
            messagebox.showinfo('Updates','Cannot verify that CS2 is closed.',parent=self.root);return
        try:
            if self.input_api.game_executable() or self.input_api.foreground_game():
                messagebox.showinfo('Updates','Close CS2 before checking for updates.',parent=self.root);return
        except (OSError,ValueError):
            messagebox.showinfo('Updates','Could not verify that CS2 is closed.',parent=self.root);return
        if self.update_process is not None and self.update_process.poll() is None:return
        import subprocess,sys
        try:
            self.update_process=subprocess.Popen([sys.executable,'-I',str(Path(__file__).with_name('update_check.py'))],cwd=str(Path(__file__).parent))
        except OSError:
            messagebox.showerror('Updates','Could not start the update checker.',parent=self.root)

    def refresh_binding_help(self):
        self.binding_help.configure(text=f'Reserve {self.all_key.get()} / {self.team_key.get()} for the translator. Rebind native CS2 chat separately. Enter translates and returns; ' + (f'{self.native_active_key} confirms a prepared message.' if self.native_delivery and not self.native_blocked else 'copy the result for manual delivery.'))

    def change_send_mode(self):
        self.auto_send.set(False)
        self.status.set('Live automated delivery is unavailable in V19')
        self.save_settings()

    def change_confirmation_key(self,event=None):
        if self.native_delivery is not None:
            self.native_confirm_key.set(self.native_active_key)
            return
        self.save_settings()

    def toggle_native_delivery(self):
        if self.native_delivery is not None:
            if not self.cancel_native_delivery():
                return
            key=self.native_active_key
            self.native_delivery=None;self.native_active_key=None
            self.native_blocked=False
            self.native_key_select.configure(state='readonly')
            self.native_send_button.configure(text='Enable native send test')
            self.refresh_binding_help()
            self.status.set(f'Native test disabled — restore your previous {key} bind in CS2')
            return
        if self.mock_delivery is not None:
            self.status.set('Native send test unavailable in mock mode')
            return
        key=self.native_confirm_key.get()
        try:
            bind,_=confirmation_binding(key,(self.all_key.get(),self.team_key.get()))
        except ValueError:
            self.status.set('Choose an unused function key, distinct from chat and settings')
            return
        if not self.own_name.get().strip() or self.manual_log:
            self.status.set('Enter your exact CS2 name and use Auto detect for the log')
            return
        if not messagebox.askyesno('Native chat delivery — experimental',
            f'For a private practice session only. Check that {key} is unused in CS2 and restore any previous native-send bind before changing keys. '
            f'After Enter, press {key} once when the translator says Ready. No input is simulated. '
            'A crash can leave a pending config; remove the bind and generated file before restarting the game. '
            'Continue and copy the setup command?',parent=self.settings_window):
            return
        try:
            executable = self.input_api.game_executable() if self.input_api else None
            self.native_delivery = NativeConfigDelivery.from_executable(executable)
            self.native_blocked = False
            self.attach_log(self.native_delivery.log)
            self.native_cleaned_path = self.native_delivery.log
        except (OSError,ValueError,UnicodeError):
            self.native_delivery = None
            self.status.set('Native test unavailable — verify CS2, -condebug and cfg access')
            return
        self.native_active_key=key
        self.native_key_select.configure(state='disabled')
        self.put_clipboard(bind)
        self.native_send_button.configure(text='Disable native send test')
        self.save_settings()
        self.refresh_binding_help()
        self.status.set(f'Bind command copied — check {key}, then paste once in CS2 console')

    def discover_log(self):
        super().discover_log()
        # Disarm our old owned file once on discovering CS2, even when the
        # experimental mode has not been enabled in this launch.
        if self.native_delivery is not None or not self.input_api or not hasattr(self.input_api,'game_executable'):
            return
        try:
            executable = self.input_api.game_executable()
            _, log = NativeConfigDelivery.paths_from_executable(executable)
            if log != self.native_cleaned_path:
                NativeConfigDelivery.clear_previous(executable)
                self.native_cleaned_path = log
        except ValueError:
            pass
        except OSError:
            self.status.set('Check prior native chat config before using native send')

    def cancel_native_delivery(self):
        self.native_ticket = None
        if self.native_delivery is not None:
            try:
                self.native_delivery.cancel()
            except OSError:
                self.native_blocked = True
                self.status.set('Could not clear native chat config — do not press the confirmation key; remove the generated config')
                return False
        return True

    def native_notice(self, message):
        self.status.set(message)
        self.pending_label.configure(text=message)
        self.notice_until = time.monotonic()+4
        if self.compact.get():
            self.layout()

    def native_context(self):
        context, hwnd = self.foreground_context()
        if (context != 'game' or not hwnd or not self.allowed() or not self.compact.get()
                or self.settings_open or self.manual_log or not self.opt.get()
                or self.tray_hidden or self.native_active_key not in CONFIRM_KEYS
                or self.native_active_key in (self.all_key.get(),self.team_key.get())):
            return None
        return (hwnd,self.input_api.pid(hwnd)) if hasattr(self.input_api,'pid') else hwnd

    def poll_native_delivery(self):
        delivery = self.native_delivery
        if delivery is None:
            return
        session = self.native_context()
        if session is None or self.native_blocked or self.own_name.get().strip() == '':
            self.cancel_native_delivery()
            return
        if self.native_ticket and (self.native_ticket[1] != session or time.monotonic() >= self.native_ticket[-1]):
            self.native_ticket = None
        if delivery.pending and delivery.pending.own_name != self.own_name.get().strip():
            self.cancel_native_delivery()
            return
        try:
            result = delivery.poll(session,self.input_api.key_down(HOTKEYS[self.native_active_key]))
        except OSError:
            self.native_blocked = True
            self.native_notice('Could not clear native config — do not press the confirmation key')
            return
        if result:
            self.native_notice({'expired':'Message expired — translate again',
                'cancelled':'Pending native message cancelled',
                'awaiting_echo':f'{self.native_active_key} observed — waiting for your chat echo',
                'unconfirmed':'Delivery unconfirmed — check CS2 chat; no retry'}[result])

    def change_draft(self,*args):
        if self.native_delivery is not None:
            self.cancel_native_delivery()
        super().change_draft(*args)

    def add(self,row,render=True):
        delivery = self.native_delivery
        original = None
        if (delivery is not None and not self.native_blocked and not self.manual_log
                and self.tail and self.tail.path.resolve() == delivery.log
                and delivery.pending and delivery.pending.own_name == self.own_name.get().strip()):
            try:
                original = delivery.acknowledge(row,self.native_context())
            except OSError:
                self.native_blocked = True
                self.native_notice('Could not clear native config — do not press the confirmation key')
        if original is not None:
            self.echo.record(row['channel'],row['text'],original)
        super().add(row,render=render)
        if original is not None:
            self.native_notice('Your chat echo confirmed')

    def update_mouse_mode(self):
        if self.supports_mouse_passthrough:
            passive = self.compact.get() and not (self.settings_open and not self.position_locked.get())
            if not set_clickthrough(self.root, passive, noactivate=passive):
                self.status.set('Overlay window style could not be verified')

    def trace_focus(self, event):
        # Local diagnostic metadata only. Never record chat text, keys typed,
        # usernames, process paths, window titles, or window identifiers.
        if os.name != 'nt' or not isinstance(event,str):
            return
        try:
            path = Path(self.path).parent / 'focus-diagnostic.log'
            if path.exists() and path.stat().st_size > 64000:
                path.unlink()
            with path.open('a',encoding='utf-8') as log:
                log.write(f'{time.strftime("%H:%M:%S")} {event}\n')
        except OSError:
            pass

    def show_overlay(self, visible):
        # The native window can be withdrawn independently of our Python flag.
        # Reconcile mapping, but never activate a passive window to do so.
        state = self.root.state()
        if visible:
            if not self.overlay_visible or state in ('withdrawn','iconic'):
                self.overlay_visible = True
                self.update_mouse_mode()
                self.root.deiconify()
                self.update_mouse_mode()
                self.trace_focus('overlay shown')
        elif self.overlay_visible or state != 'withdrawn':
            self.overlay_visible = False
            self.root.withdraw()
            self.trace_focus('overlay hidden')

    def toggle_settings(self):
        self.cancel_native_delivery()
        self.sync_native_hotkeys(False)
        if self.focus_handoff_started is not None or self.game_return is not None:
            self.leave_chat()
        super().toggle_settings()
        if self.settings_open:
            self.tray_hidden=False
            # Explicit settings access also reveals the overlay for resizing off-game.
            self.show_overlay(True)
            self.layout()

    def allowed(self):
        # Optional trusted local activity provider; unknown is not a menu detection claim.
        return self.activity() not in ('menu', 'textinput', 'settings')

    def foreground_context(self):
        api = self.input_api
        if hasattr(api, 'foreground_context'):
            return api.foreground_context()
        if api.source_focused(): return 'own', None
        game = api.foreground_game()
        return ('game', game) if game else ('other', None)

    def update_settings_hint(self, context):
        # The composer/settings can temporarily own focus during a game session.
        in_game = context == 'game' or (context in ('own', 'none') and bool(self.game_return or self.settings_return))
        hint = 'Press F9 to open settings' if in_game else 'Press Ctrl+Alt+F9 to open settings'
        if self.settings_hint.cget('text') != hint:
            self.settings_hint.configure(text=hint)

    def ignore_opening_key(self, event):
        # A held opening key must not type repeated Y/U characters into a draft.
        vk = HOTKEYS.get(event.keysym.upper())
        if self.opening_key is not None and vk == self.opening_key and self.input_api.key_down(vk):
            return 'break'

    def sync_native_hotkeys(self, allowed):
        if self.native_hotkeys is None:
            return False
        desired = {'all': HOTKEYS[self.all_key.get()], 'team': HOTKEYS[self.team_key.get()]} if allowed else {}
        self.native_hotkey_ready = self.native_hotkeys.sync(desired)
        return self.native_hotkey_ready

    def on_registered_hotkey(self, channel, vk):
        # Reject queued messages after Alt-tab or a configuration change.
        if self.closed or not self.native_hotkey_ready:
            return
        context, hwnd = self.foreground_context()
        key = self.all_key.get() if channel == 'all' else self.team_key.get()
        if context != 'game' or not hwnd or not self.allowed() or not self.compact.get() or self.settings_open or not self.dual_keys.get() or not self.bindings_valid() or HOTKEYS.get(key) != vk:
            self.sync_native_hotkeys(False)
            return
        self.trace_focus('registered chat shortcut')
        self.sync_native_hotkeys(False)
        self.channel_pending = None
        self.opening_key = vk
        self.channel.set('All Chat' if channel == 'all' else 'Team Chat')
        self.open_composer(hwnd)

    def poll_focus_key(self):
        if self.closed:
            return
        try:
            api = self.input_api
            if api:
                context, hwnd = self.foreground_context()
                if context != self.last_context:
                    self.trace_focus('foreground ' + context)
                    self.last_context = context
                game = hwnd if context == 'game' else None
                own = context == 'own'
                now = time.monotonic()
                if context == 'none':
                    if self.foreground_gap_since is None:
                        self.foreground_gap_since = now
                else:
                    self.foreground_gap_since = None
                short_gap = self.foreground_gap_since is not None and now - self.foreground_gap_since < self.FOREGROUND_GAP_SECONDS
                handoff = self.focus_handoff_started is not None
                transient = handoff and context == 'none'
                if handoff and (context == 'other' or (game and game != self.game_return)):
                    self.leave_chat(restore=False)
                    handoff = False
                if handoff and api.key_down(0x1b):
                    self.leave_chat(restore=own)
                    handoff = False
                if game:
                    self.tray_preview=False
                    identity = (game, api.pid(game)) if hasattr(api, 'pid') else game
                    if self.v19_session is not None and identity != self.v19_session:
                        self.change_draft()
                        self.queued_preview = None
                    self.v19_session = identity
                if (transient and handoff) or short_gap:
                    # A temporary null foreground is not evidence of Alt-tab.
                    # Don't activate, hide or change the composer during it.
                    self.channel_pending = None
                elif not game and not own:
                    self.channel_pending = None
                    if not self.compact.get() or self.game_return is not None:
                        self.leave_chat(restore=False)
                    self.show_overlay(self.tray_preview and not self.tray_hidden)
                    if self.settings_open and not self.tray_settings:
                        self.settings_window.withdraw()
                        self.settings_open = False
                        self.settings_return = None
                elif not self.settings_open:
                    if game:
                        self.show_overlay(not self.tray_hidden)
                        if not self.compact.get() and self.focus_handoff_started is None:
                            self.leave_chat(restore=False)
                    elif own and self.game_return is not None:
                        self.show_overlay(True)
                self.poll_native_delivery()
                self.update_settings_hint(context)
                settings_hit = self.settings_edge.update(0x78, api.key_down(0x78))
                global_hit = self.settings_global_edge.update(0x78, api.key_down(0x78) and api.key_down(17) and api.key_down(18))
                if global_hit or (settings_hit and (game or own)):
                    self.toggle_settings()
                allowed = bool(game and not self.tray_hidden and self.allowed() and self.compact.get() and not self.settings_open)
                dual = self.dual_keys.get() and self.bindings_valid()
                if self.opening_key is not None and not api.key_down(self.opening_key):
                    self.opening_key = None
                registered = self.sync_native_hotkeys(allowed and dual and self.opening_key is None)
                if not allowed or not dual or registered:
                    self.channel_pending = None
                for ch, var in [('all', self.all_key), ('team', self.team_key)]:
                    vk = HOTKEYS.get(var.get()) if dual else None
                    down = bool(vk and api.key_down(vk))
                    if self.channel_edges[ch].update(vk, down) and allowed and dual and not registered and self.opening_key is None:
                        self.trace_focus('passive shortcut down ' + ch)
                        self.channel_pending = (ch, vk, game)
                    if self.channel_pending and self.channel_pending[:2] == (ch, vk) and not down:
                        pending = self.channel_pending
                        self.channel_pending = None
                        if allowed and game == pending[2] and api.foreground_game() == game:
                            self.trace_focus('passive shortcut release ' + ch)
                            self.channel.set('All Chat' if ch == 'all' else 'Team Chat')
                            self.open_composer(game)
                            allowed = False
                if self.channel_pending and self.channel_pending[2] != game:
                    self.channel_pending = None
        except (OSError, tk.TclError) as exc:
            self.trace_focus('poll error ' + type(exc).__name__)
            self.cancel_native_delivery()
            self.channel_pending = None
            self.sync_native_hotkeys(False)
        finally:
            if not self.closed:
                self.hotkey_job = self.root.after(30, self.poll_focus_key)

    def open_composer(self, hwnd):
        if not self.input_api or self.input_api.foreground_game() != hwnd or not self.allowed():
            return
        self.cancel_native_delivery()
        self.cancel_focus_check()
        self.focus_generation += 1
        generation = self.focus_generation
        self.trace_focus('composer opening')
        self.game_return = hwnd
        self.focus_handoff_started = time.monotonic()
        self.focus_stable_since = None
        self.native_chat_expected = False
        self.show_overlay(True)
        self.trace_focus('composer layout start')
        self.set_mode(False)
        self.root.lift()
        self.root.update_idletasks()
        self.trace_focus('composer layout complete')
        self.channel_label.configure(state='readonly')
        self.preview_label.configure(text='Opening chat…')
        self.trace_focus('composer activation start')
        focused = self.request_composer_focus(hwnd)
        self.trace_focus('composer activation returned ' + ('focused' if focused else 'pending'))
        # Mapping/geometry changes may be asynchronous on the first write.
        # Refresh after Tk has processed the native layout, before retrying.
        self.focus_job = self.root.after(40, lambda: self.verify_composer_focus(generation))

    def verify_composer_focus(self, generation):
        if generation != self.focus_generation or self.closed or self.compact.get():
            return
        self.focus_job = None
        if self.focus_handoff_started is None:
            return
        context, hwnd = self.foreground_context()
        if context == 'other' or (context == 'game' and hwnd != self.game_return):
            self.trace_focus('composer cancelled external foreground')
            self.leave_chat(restore=False)
            return
        now = time.monotonic()
        elapsed = now - self.focus_handoff_started
        if self.composer_focused():
            if self.focus_stable_since is None:
                self.focus_stable_since = now
            if now - self.focus_stable_since >= self.FOCUS_SETTLE_SECONDS:
                self.focus_handoff_started = None
                self.focus_stable_since = None
                self.trace_focus('composer focus confirmed')
                self.status.set('Chat keyboard focus acquired')
                if self.preview is None:
                    self.preview_label.configure(text='Enter to translate · Esc to return')
                return
        else:
            self.focus_stable_since = None
            if elapsed < self.FOCUS_RETRY_SECONDS and context in ('own', 'game'):
                self.request_composer_focus(self.game_return)
            elif elapsed >= self.FOCUS_RETRY_SECONDS:
                self.preview_label.configure(text='Click the message field to write · Esc to cancel')
                self.status.set('Windows has not granted keyboard focus — click the message field')
        if elapsed >= self.FOCUS_RETRY_SECONDS + self.FOCUS_CLICK_SECONDS:
            self.trace_focus('composer focus timeout')
            self.leave_chat()
            message = 'Chat focus unavailable — press Y/U to retry'
            self.status.set(message)
            self.pending_label.configure(text=message)
            self.notice_until = now + 3
            self.layout()
            return
        self.focus_job = self.root.after(60, lambda: self.verify_composer_focus(generation))

    def leave_chat(self, event=None, close_active_native=False, restore=True):
        self.focus_generation += 1
        self.focus_handoff_started = None
        self.focus_stable_since = None
        self.cancel_focus_check()
        hwnd = self.game_return
        self.game_return = None
        self.native_chat_expected = False
        if not self.compact.get():
            self.set_mode(True)
        if restore and hwnd and self.input_api and self.input_api.source_focused():
            self.input_api.focus_game(hwnd)
            if not self.input_api.is_game_focused(hwnd):
                self.status.set('Windows refused focus restoration — select CS2 manually')
        return 'break'

    def enter_draft(self, event=None):
        if not self.composer_focused():
            return 'break'
        text = self.draft.get().strip()
        if not text:
            return self.leave_chat()
        mode = self.channel.get()
        if mode == 'Console (mock)':
            if self.mock_delivery is not None:
                self.mock_delivery.submit('console', text)
                self.status.set('Mock console recorded — not executed')
            return self.leave_chat()
        self.change_draft()
        self.queued_preview = None
        if len(text.encode('utf-16-le'))//2 > 400 or not self.opt.get():
            self.status.set('Enable translation and enter 1–400 characters — draft preserved')
        elif self.enqueue(('draft', 0, self.draft_epoch, text, self.code(self.send), self.write_source())):
            self.queued_preview = (self.draft_epoch, 'all' if mode == 'All Chat' else 'team', self.v19_session)
            if self.native_delivery and not self.native_blocked and self.game_return and self.v19_session:
                self.native_ticket = (self.draft_epoch,self.v19_session,self.queued_preview[1],text,self.own_name.get().strip(),time.monotonic()+10)
            self.status.set('Translating in background…')
        else:
            self.status.set('Translator busy — draft preserved')
        self.leave_chat()
        return 'break'

    def hide_settings(self):
        self.tray_settings=False
        super().hide_settings()

    def close(self):
        if self.closed:return
        if self.tray_job is not None:
            self.root.after_cancel(self.tray_job);self.tray_job=None
        if self.tray is not None:
            self.tray.close();self.tray=None
        self.trace_focus('application closing')
        self.cancel_native_delivery()
        if self.native_hotkeys is not None:
            self.native_hotkeys.close()
        if not self.closed:
            self.leave_chat()
        super().close()

    def tick(self):
        super().tick()
        if self.closed or self.queued_preview is None:
            return
        epoch, mode, session = self.queued_preview
        if epoch != self.draft_epoch or session != self.v19_session:
            self.queued_preview = None
            return
        if self.preview is None:
            return
        self.queued_preview = None
        ticket,self.native_ticket = self.native_ticket,None
        if self.preview['status'] in ('translated', 'original'):
            if self.mock_delivery is not None:
                self.mock_delivery.submit(mode, self.preview['display'])
            msg = 'Translation ready — reopen and Copy; no message sent'
            if (ticket and self.native_delivery and not self.native_blocked and ticket[:3] == (epoch,session,mode)
                    and ticket[1] == self.native_context() and ticket[4] == self.own_name.get().strip()
                    and time.monotonic() < ticket[-1]):
                try:
                    if not self.native_delivery.matches_executable(self.input_api.game_executable()):
                        raise ValueError('CS2 installation changed')
                    self.native_delivery.stage(session,mode,self.preview['display'],ticket[3],ticket[4],self.input_api.key_down(HOTKEYS[self.native_active_key]))
                    msg = f'Ready — press {self.native_active_key} once to send to ' + ('All Chat' if mode == 'all' else 'Team Chat')
                except (ValueError,UnicodeError):
                    msg = 'Native message not prepared — reopen and Copy'
                except OSError:
                    self.native_blocked = True
                    msg = 'Native config write failed — do not press the confirmation key'
        else:
            msg = 'Translation failed — draft preserved'
        self.status.set(msg)
        self.pending_label.configure(text=msg)
        self.notice_until = time.monotonic() + (10 if msg.startswith('Ready') else 4)
        if self.compact.get():
            self.layout()


def main():
    import argparse
    import native_chat
    import local_translate
    parser = argparse.ArgumentParser()
    parser.add_argument('--mock-development', action='store_true')
    args = parser.parse_args()
    mock = MockDelivery() if args.mock_development else None
    settings_path = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "MultilingualChatPilot" / "settings-v19.json"
    def create_window(*a,**kw):
        window=V19ChatWindow(*a,settings_path=settings_path,mock_delivery=mock,**kw)
        if os.name=='nt':window.start_tray()
        return window
    native_chat.ChatWindow=create_window
    # Existing offline initialization, mutex and model engine remain unchanged.
    import sys
    sys.argv = [sys.argv[0]]
    # Keep fatal native exceptions separate from the privacy-limited focus log.
    # Python faulthandler output can contain local source paths; never upload it automatically.
    import faulthandler
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    with (settings_path.parent / 'focus-crash.log').open('w',encoding='utf-8') as crash_log:
        faulthandler.enable(file=crash_log,all_threads=True)
        try:
            local_translate.main()
        finally:
            faulthandler.disable()


if __name__ == '__main__':
    main()
