"""Exercise the real V18 UI subclass with mock foreground and translation."""
import tempfile
import os
import time
import threading
import tkinter as tk
import unittest
from unittest.mock import patch
from native_core import Settings
from pathlib import Path
from v19_chat import MockDelivery, V19ChatWindow


class Bridge:
    local = True
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
    def translate(self, text, target, **kwargs):
        self.started.set()
        self.release.wait(2)
        return {'status': 'translated', 'display': 'Translated: '+text, 'source': 'fr'}
    def close(self):
        self.release.set()


class Input:
    def __init__(self):
        self.fg = 42
        self.keys = set()
        self.fail = False
        self.restores = 0
        self.owner = 1
        self.attempts = 0
        self.defer_attempts = 0
    def foreground_game(self): return self.fg if self.fg == 42 else None
    def source_focused(self): return self.fg == 1
    def chat_focused(self, root): return self.source_focused()
    def entry_focused(self, root, entry): return self.source_focused() and root.focus_lastfor() == entry
    def foreground_context(self):
        return {42:('game',42),1:('own',1),0:('none',None)}.get(self.fg,('other',self.fg))
    def activate_chat(self, root):
        self.attempts += 1
        if not self.fail and self.attempts > self.defer_attempts: self.fg = 1
        return self.source_focused()
    def key_down(self, k): return k in self.keys
    def focus_game(self, hwnd):
        self.restores += 1
        self.fg = hwnd
        return True
    def is_game_focused(self, hwnd): return self.fg == hwnd
    def pid(self, hwnd): return self.owner
    def game_executable(self): return getattr(self,'executable',None)


class Gui(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = tk.Tk()
        self.api = Input()
        self.bridge = Bridge()
        self.mock = MockDelivery()
        self.activity = None
        # Mock OS window styles separately from the real Tk widget geometry.
        self.style_mock = patch('v19_chat.set_clickthrough', return_value=True)
        self.style_mock.start(); self.addCleanup(self.style_mock.stop)
        path=Path(self.tmp.name)/'settings.json'
        Settings(layout_setup_seen=True,chat_keys_v7=True,chat_keys_v11=True,local_configured=True,dual_keys=True).save(path)
        self.ui = V19ChatWindow(self.root, settings_path=path, bridge=self.bridge, input_api=self.api, mock_delivery=self.mock, activity=lambda: self.activity)
        self.ui.read.set('French')
        self.root.update()
        self.ui.dual_keys.set(True)
        self.pump(.08)
    def tearDown(self):
        self.bridge.release.set()
        self.ui.close()
        self.tmp.cleanup()
    def pump(self, sec):
        end = time.monotonic()+sec
        while time.monotonic()<end:
            self.root.update()
            time.sleep(.005)
    def press(self, key):
        self.api.keys.add(ord(key)); self.pump(.07)
        self.api.keys.clear(); self.pump(.12)
    def test_layout_reset_recovers_small_window_and_preserves_preferences(self):
        from native_core import Settings
        self.ui.read.set('French')
        self.ui.alpha.set(70)
        self.ui.draft.set('keep this draft')
        self.ui.settings_open = True
        self.ui.position_locked.set(False)
        self.ui.chat_height = 120
        self.root.geometry('420x120+40+80')
        self.root.update_idletasks()
        self.ui.layout()
        self.root.update_idletasks()
        self.assertTrue(self.ui.footer.winfo_ismapped())
        self.ui.reset_chat_layout()
        self.assertEqual(self.root.winfo_width(), 550)
        self.assertEqual(self.ui.chat_height, 420)
        saved = Settings.load(self.ui.path)
        self.assertEqual(saved.geometry, Settings().geometry)
        self.assertEqual(saved.read, 'fr')
        self.assertEqual(saved.opacity, 70)
        self.assertFalse(saved.position_locked)
        self.assertEqual(self.ui.draft.get(), 'keep this draft')

    def test_drag_shrink_then_grow_at_minimum(self):
        self.ui.settings_open=True
        self.ui.position_locked.set(False)
        self.ui.layout();self.root.update_idletasks()
        grip=self.ui.resize_grip
        def drag(dx,dy):
            x=grip.winfo_rootx()+grip.winfo_width()//2
            y=grip.winfo_rooty()+grip.winfo_height()//2
            self.assertTrue(grip.winfo_ismapped())
            self.assertGreater(grip.winfo_width(),1)
            self.assertGreater(grip.winfo_height(),1)
            self.assertLess(x,self.root.winfo_rootx()+self.root.winfo_width())
            self.assertLess(y,self.root.winfo_rooty()+self.root.winfo_height())
            grip.event_generate('<ButtonPress-1>',rootx=x,rooty=y)
            grip.event_generate('<B1-Motion>',rootx=x+dx,rooty=y+dy)
            self.pump(.1)
            grip.event_generate('<ButtonRelease-1>',rootx=x+dx,rooty=y+dy)
            self.pump(.1)
        drag(-2000,-2000)
        w,h=self.ui.minimum_chat_size()
        self.assertEqual((self.root.winfo_width(),self.root.winfo_height()),(w,h))
        self.assertTrue(grip.winfo_ismapped())
        drag(100,100)
        self.assertEqual((self.root.winfo_width(),self.root.winfo_height()),(w+100,h+100))
        self.assertIsNone(self.ui.resizing)

    def test_separate_reset_controls_preserve_other_axis(self):
        from native_core import Settings
        self.ui.chat_height=260
        self.root.geometry('700x260+130+140');self.root.update_idletasks()
        self.ui.reset_chat_position()
        self.assertEqual(Settings.load(self.ui.path).geometry,'700x260+40+80')
        self.root.geometry('+130+140');self.root.update_idletasks()
        self.ui.reset_chat_size()
        self.assertEqual(Settings.load(self.ui.path).geometry,'550x420+130+140')

    def test_recover_saved_undersized_geometry_on_restart(self):
        from native_core import Settings
        path=self.ui.path
        self.ui.close()
        Settings(geometry='300x120+130+140',position_locked=False,read='fr',opacity=70,layout_setup_seen=True,chat_keys_v7=True,chat_keys_v11=True,local_configured=True,dual_keys=True).save(path)
        self.root=tk.Tk();self.bridge=Bridge()
        self.ui=V19ChatWindow(self.root,settings_path=path,bridge=self.bridge,input_api=self.api,mock_delivery=self.mock)
        self.root.update_idletasks()
        self.assertEqual(Settings.load(path).geometry,'550x420+130+140')
        self.assertFalse(self.ui.position_locked.get())
        self.assertEqual(self.ui.read.get(),'French')
        self.assertEqual(self.ui.alpha.get(),70)

    def test_settings_reveals_hidden_overlay_for_resize(self):
        self.ui.show_overlay(False)
        self.ui.toggle_settings();self.root.update_idletasks()
        self.assertTrue(self.ui.overlay_visible)
        self.assertTrue(self.ui.settings_open)
        self.ui.position_locked.set(False);self.ui.change_lock()
        self.root.update_idletasks()
        self.assertTrue(self.ui.resize_grip.winfo_ismapped())

    def test_settings_hint_inside_chatbox_in_read_and_write_modes(self):
        for compact in (True,False):
            self.ui.set_mode(compact)
            self.root.update_idletasks()
            hint=self.ui.settings_hint
            row=self.ui.settings_hint_row
            self.assertEqual(hint.cget('text'),'Press F9 to open settings')
            self.assertIs(row.master,self.ui.history_frame)
            self.assertTrue(hint.winfo_ismapped())
            self.assertEqual(hint.pack_info()['side'],'right')
            self.assertLessEqual(row.winfo_y()+row.winfo_height(),self.ui.history.winfo_y())
        self.ui.set_mode(True)
        self.ui.chat_height=self.ui.minimum_chat_size()[1]
        self.ui.layout();self.root.update_idletasks()
        self.assertTrue(self.ui.settings_hint.winfo_ismapped())
        self.assertGreater(self.ui.history.winfo_height(),1)

    def test_tray_hide_show_and_settings(self):
        self.ui.tray_action('hide')
        self.assertFalse(self.ui.overlay_visible)
        self.press('Y')
        self.assertTrue(self.ui.compact.get())
        self.assertFalse(self.ui.overlay_visible)
        self.ui.tray_action('show');self.pump(.12)
        self.assertTrue(self.ui.overlay_visible)
        self.press('U')
        self.assertTrue(self.ui.composer_focused())
        self.ui.leave_chat()
        self.api.fg=99;self.pump(.12)
        self.assertFalse(self.ui.overlay_visible)
        self.ui.tray_action('show');self.pump(.12)
        self.assertTrue(self.ui.overlay_visible)
        self.ui.tray_action('settings');self.pump(.12)
        self.assertTrue(self.ui.settings_open)
        self.ui.tray_action('hide');self.pump(.12)
        self.assertFalse(self.ui.settings_open)
        self.assertFalse(self.ui.overlay_visible)

    def test_tray_updates_require_game_closed(self):
        with patch('v19_chat.messagebox.showinfo') as notice, patch('subprocess.Popen') as launch:
            self.ui.tray_action('updates')
            notice.assert_called_once()
            launch.assert_not_called()
            self.api.fg=99
            self.ui.tray_action('updates')
            launch.assert_called_once()
            self.assertIn('update_check.py',launch.call_args.args[0][-1])

    def test_production_never_installs_native_subclass_by_default(self):
        self.ui.close()
        self.root=tk.Tk()
        self.bridge=Bridge()
        # Even a Windows-like adapter exposing chat_hwnd must use passive keys.
        self.api.chat_hwnd=lambda root:42
        with patch('windows_hotkeys.WindowsChatHotkeys',side_effect=AssertionError('native subclass must not load')):
            self.ui=V19ChatWindow(self.root,settings_path=Path(self.tmp.name)/'settings.json',bridge=self.bridge,input_api=self.api,mock_delivery=self.mock)
            self.root.update()
            self.pump(.12)
            self.assertIsNone(self.ui.native_hotkeys)
            for key,channel in [('Y','All Chat'),('U','Team Chat')]:
                self.press(key)
                self.assertTrue(self.ui.overlay_visible)
                self.assertNotEqual(self.root.state(),'withdrawn')
                self.assertTrue(self.ui.composer_focused())
                self.assertEqual(self.ui.channel.get(),channel)
                self.ui.leave_chat()
                self.pump(.12)

    def test_native_hotkeys_first_use_and_scope(self):
        class FakeHotkeys:
            def __init__(self):self.active={};self.closed=False
            def sync(self,desired):self.active=dict(desired);return bool(desired)
            def close(self):self.closed=True;self.active.clear()
        hotkeys=FakeHotkeys()
        self.ui.native_hotkeys=hotkeys
        self.pump(.12)
        self.assertEqual(hotkeys.active,{'all':ord('Y'),'team':ord('U')})
        self.ui.on_registered_hotkey('all',ord('Y'))
        self.assertEqual(hotkeys.active,{})
        self.pump(.3)
        self.assertTrue(self.ui.composer_focused())
        self.ui.leave_chat();self.pump(.12)
        self.assertIn('team',hotkeys.active)
        self.api.fg=99
        self.ui.on_registered_hotkey('team',ord('U'))
        self.assertTrue(self.ui.compact.get())
        self.assertEqual(hotkeys.active,{})
        self.api.fg=42;self.pump(.12)
        self.ui.on_registered_hotkey('team',ord('U'));self.pump(.3)
        self.assertTrue(self.ui.composer_focused())
        self.assertEqual(self.ui.channel.get(),'Team Chat')
        self.assertEqual(hotkeys.active,{})

    def test_native_hotkey_registration_failure_keeps_passive_fallback(self):
        class Unavailable:
            def sync(self,desired):return False
            def close(self):pass
        self.ui.native_hotkeys=Unavailable()
        self.press('Y')
        self.assertTrue(self.ui.composer_focused())

    def prepare_native_test(self):
        from native_cfg_delivery import NativeConfigDelivery
        base=Path(self.tmp.name)/'game'
        exe=base/'bin'/'win64'/'cs2.exe'
        cfg=base/'csgo'/'cfg'
        cfg.mkdir(parents=True,exist_ok=True)
        log=cfg.parent/'console.log'
        log.touch()
        self.api.executable=exe
        self.ui.mock_delivery=None
        self.ui.own_name.set('Own')
        self.ui.native_confirm_key.set('F11')
        self.ui.native_active_key='F11'
        self.ui.native_delivery=NativeConfigDelivery.from_executable(exe)
        self.ui.attach_log(log)
        return log

    def test_native_delivery_uses_real_ui_translation_and_own_log_echo(self):
        from native_cfg_delivery import EMPTY
        log=self.prepare_native_test()
        self.press('U');self.ui.draft.set('bonjour')
        self.ui.enter_draft()
        self.assertEqual(self.api.fg,42)
        self.assertTrue(self.ui.compact.get())
        self.assertTrue(self.bridge.started.wait(.5))
        self.bridge.release.set();self.pump(.25)
        delivery=self.ui.native_delivery
        self.assertIn('say_team "Translated: bonjour"',delivery.path.read_text())
        self.assertIn('press F11',self.ui.pending_label.cget('text'))
        self.assertEqual(len(self.ui.rows),0)
        # Real Tail/parse_line and echo integration; synthetic log, not actual CS2.
        with log.open('a',encoding='utf-8') as f:
            f.write('[TEAM] Own: Translated: bonjour\n')
        self.pump(.2)
        self.assertEqual(delivery.path.read_text(),EMPTY)
        self.assertTrue(self.ui.rows[-1]['own_echo'])
        self.assertEqual(self.ui.rows[-1]['display'],'bonjour')
        self.assertIn('confirmed',self.ui.pending_label.cget('text'))

    def test_native_confirmation_key_persisted_and_used(self):
        from native_cfg_delivery import EMPTY
        self.prepare_native_test()
        self.ui.save_settings()
        self.assertEqual(Settings.load(self.ui.path).native_confirm_key,'F11')
        self.press('Y');self.ui.draft.set('bonjour');self.ui.enter_draft()
        self.bridge.release.set();self.pump(.3)
        delivery=self.ui.native_delivery
        self.assertIsNotNone(delivery.pending)
        self.api.keys.add(0x79);self.pump(.25);self.api.keys.clear()
        self.assertIsNone(delivery.pending.pressed)
        self.api.keys.add(0x7a);self.pump(.3);self.api.keys.clear()
        self.assertEqual(delivery.path.read_text(),EMPTY)
        self.assertIn('F11 observed',self.ui.pending_label.cget('text'))

    def test_native_delivery_cancels_late_translation_after_alt_tab(self):
        from native_cfg_delivery import EMPTY
        self.prepare_native_test()
        self.press('Y');self.ui.draft.set('bonjour');self.ui.enter_draft()
        self.assertTrue(self.bridge.started.wait(.5))
        self.api.fg=99;self.pump(.12)
        self.api.fg=42;self.pump(.12)
        self.bridge.release.set();self.pump(.25)
        self.assertEqual(self.ui.native_delivery.path.read_text(),EMPTY)
        self.assertIsNone(self.ui.native_delivery.pending)

    def test_native_delivery_disarms_after_staging_on_alt_tab(self):
        from native_cfg_delivery import EMPTY
        self.prepare_native_test()
        self.press('Y');self.ui.draft.set('bonjour');self.ui.enter_draft()
        self.assertTrue(self.bridge.started.wait(.5))
        self.bridge.release.set();self.pump(.25)
        self.assertIn('say "Translated: bonjour"',self.ui.native_delivery.path.read_text())
        self.api.fg=99;self.pump(.12)
        self.assertEqual(self.ui.native_delivery.path.read_text(),EMPTY)
        self.assertIsNone(self.ui.native_delivery.pending)

    def test_short_null_foreground_does_not_hide_read_overlay(self):
        self.api.fg=0;self.pump(.15)
        self.assertTrue(self.ui.overlay_visible)
        self.assertNotEqual(self.root.state(),'withdrawn')
        self.api.fg=42;self.pump(.1)
        self.assertTrue(self.ui.overlay_visible)
        self.api.fg=0;self.pump(.5)
        self.assertFalse(self.ui.overlay_visible)
        self.api.fg=42;self.pump(.1)
        self.assertTrue(self.ui.overlay_visible)

    def test_overlay_remaps_if_native_window_withdrawn(self):
        self.root.withdraw()
        self.assertTrue(self.ui.overlay_visible)
        self.pump(.15)
        self.assertNotEqual(self.root.state(),'withdrawn')
        self.assertEqual(self.api.fg,42)

    def test_game_identity_does_not_depend_on_caption(self):
        from chat_send import Win32Input
        from types import SimpleNamespace
        api=Win32Input.__new__(Win32Input)
        api.u=SimpleNamespace(IsWindow=lambda h:True,IsWindowVisible=lambda h:True,IsIconic=lambda h:False)
        api.executable_path=lambda h:str(Path(self.tmp.name)/'game'/'bin'/'win64'/'cs2.exe')
        self.assertTrue(api.game_window(42))
        api.executable_path=lambda h:str(Path(self.tmp.name)/'cs2.exe')
        self.assertFalse(api.game_window(42))
        api.executable_path=lambda h:None
        self.assertFalse(api.game_window(42))

    def test_settings_hint_tracks_game_and_desktop_context(self):
        self.assertEqual(self.ui.settings_hint.cget('text'),'Press F9 to open settings')
        self.press('Y')
        self.pump(.25)
        self.assertTrue(self.ui.composer_focused())
        self.assertEqual(self.ui.settings_hint.cget('text'),'Press F9 to open settings')
        self.api.fg=99;self.pump(.12)
        self.assertEqual(self.ui.settings_hint.cget('text'),'Press Ctrl+Alt+F9 to open settings')
        self.assertFalse(self.ui.overlay_visible)
        self.api.fg=42;self.pump(.12)
        self.assertEqual(self.ui.settings_hint.cget('text'),'Press F9 to open settings')
        self.assertTrue(self.ui.overlay_visible)
        self.api.fg=99;self.pump(.12)
        self.ui.toggle_settings()
        self.api.fg=1;self.pump(.12)
        self.assertTrue(self.ui.settings_hint.winfo_ismapped())
        self.assertEqual(self.ui.settings_hint.cget('text'),'Press Ctrl+Alt+F9 to open settings')

    def test_first_use_and_own_foreground(self):
        self.press('Y')
        self.assertEqual(self.api.fg, 1)
        self.assertTrue(self.ui.composer_focused())
        self.assertFalse(self.ui.compact.get())
        self.pump(.10)
        self.assertFalse(self.ui.compact.get())
        self.ui.leave_chat()
        self.assertEqual(self.api.fg, 42)
        self.press('U')
        self.assertEqual(self.ui.channel.get(), 'Team Chat')
        self.assertTrue(self.ui.composer_focused())
    def test_background_translation_and_literal_mock(self):
        self.press('U'); self.ui.draft.set('Bonjour; "test"')
        self.ui.enter_draft()
        self.assertEqual(self.api.fg, 42)
        self.assertTrue(self.ui.compact.get())
        self.assertTrue(self.bridge.started.wait(.5))
        self.assertEqual(self.mock.records, [])
        self.bridge.release.set(); self.pump(.2)
        self.assertEqual(self.mock.records, [('team', 'Translated: Bonjour; "test"')])
        self.assertEqual(self.api.fg, 42)
    def test_alt_tab_preserves_draft(self):
        self.press('Y'); self.ui.draft.set('draft')
        self.api.fg = 99; self.pump(.10)
        self.assertTrue(self.ui.compact.get())
        self.assertFalse(self.ui.overlay_visible)
        self.assertEqual(self.ui.draft.get(), 'draft')
        self.press('U'); self.assertEqual(self.api.fg, 99)
        self.api.fg = 42; self.pump(.10)
        self.assertTrue(self.ui.overlay_visible)
        self.assertTrue(self.ui.compact.get())
    def test_menu_provider(self):
        self.activity = 'menu'; self.press('Y')
        self.assertTrue(self.ui.compact.get())
        self.assertEqual(self.api.fg, 42)
    def test_failed_activation(self):
        self.ui.FOCUS_RETRY_SECONDS=.15; self.ui.FOCUS_CLICK_SECONDS=.15
        self.api.fail = True; self.press('Y'); self.pump(.45)
        self.assertTrue(self.ui.compact.get())
        self.assertEqual(self.api.fg, 42)
    def test_y_and_u_wait_for_delayed_activation(self):
        for key in ('Y','U'):
            self.api.defer_attempts=self.api.attempts+4
            self.press(key)
            self.assertFalse(self.ui.compact.get())
            self.pump(.65)
            self.assertTrue(self.ui.composer_focused())
            self.assertFalse(self.ui.compact.get())
            self.assertIsNone(self.ui.focus_handoff_started)
            self.ui.leave_chat()
            self.assertEqual(self.api.fg,42)

    def test_transient_missing_foreground_does_not_close_composer(self):
        self.api.fail=True
        self.press('Y')
        self.api.fg=0;self.pump(.15)
        self.assertFalse(self.ui.compact.get())
        self.api.fail=False;self.api.fg=42;self.pump(.5)
        self.assertTrue(self.ui.composer_focused())
        self.assertFalse(self.ui.compact.get())

    def test_external_foreground_cancels_pending_handoff(self):
        self.api.fail=True;self.press('U')
        self.ui.draft.set('preserve me')
        self.api.fg=99;self.pump(.15)
        self.assertTrue(self.ui.compact.get())
        self.assertEqual(self.ui.draft.get(),'preserve me')
        self.assertIsNone(self.ui.focus_handoff_started)
        attempts=self.api.attempts
        self.pump(.2)
        self.assertEqual(self.api.attempts,attempts)
        self.assertEqual(self.api.fg,99)

    def test_click_fallback_and_escape(self):
        self.ui.FOCUS_RETRY_SECONDS=.15
        self.api.fail=True;self.press('Y');self.pump(.3)
        self.assertFalse(self.ui.compact.get())
        self.assertIn('Click',self.ui.preview_label.cget('text'))
        attempts=self.api.attempts
        self.pump(.15)
        self.assertEqual(self.api.attempts,attempts)
        self.api.keys.add(0x1b);self.pump(.1)
        self.api.keys.clear()
        self.assertTrue(self.ui.compact.get())
        self.assertEqual(self.api.fg,42)

    def test_session_change_discards_stale_mock(self):
        self.press('Y'); self.ui.draft.set('bonjour'); self.ui.enter_draft()
        self.assertTrue(self.bridge.started.wait(.5))
        self.api.owner = 2; self.pump(.1)
        self.bridge.release.set(); self.pump(.2)
        self.assertEqual(self.mock.records, [])
    def test_console_mock_only(self):
        self.press('Y'); self.ui.channel.set('Console (mock)'); self.ui.draft.set('echo test')
        self.ui.enter_draft()
        self.assertEqual(self.mock.records, [('console', 'echo test')])
        self.assertEqual(self.api.fg, 42)
    def test_standard_no_delivery(self):
        self.ui.mock_delivery = None
        self.press('Y'); self.ui.draft.set('bonjour'); self.ui.enter_draft()
        self.assertTrue(self.bridge.started.wait(.5)); self.bridge.release.set(); self.pump(.2)
        self.assertEqual(self.mock.records, [])
        self.assertIsNone(self.ui.sender)
        self.assertEqual(self.ui.preview['status'], 'translated')

@unittest.skipUnless(os.name == 'nt', 'Win32 registration lifecycle')
class WindowsNativeHotkeys(unittest.TestCase):
    def test_register_unregister_real_win32_hotkeys(self):
        from chat_send import Win32Input
        from windows_hotkeys import WindowsChatHotkeys
        root=tk.Tk()
        self.addCleanup(root.destroy)
        root.update()
        keys=WindowsChatHotkeys(root,Win32Input(),lambda *_:None)
        self.addCleanup(keys.close)
        # Uncommon virtual keys avoid consuming ordinary typing on a CI desktop.
        self.assertTrue(keys.sync({'all':0x86,'team':0x87}))
        self.assertEqual(keys.active,{'all':0x86,'team':0x87})
        self.assertFalse(keys.sync({}))
        self.assertEqual(keys.active,{})
        self.assertTrue(keys.sync({'all':0x86,'team':0x87}))
        keys.close()
        self.assertEqual(keys.active,{})
        self.assertIsNone(keys.hwnd)

if __name__ == '__main__': unittest.main()
