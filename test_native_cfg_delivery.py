import tempfile
import unittest
from pathlib import Path
from native_cfg_delivery import NativeConfigDelivery, serialize_chat, NAME, EMPTY, MARKER

class NativeConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg=Path(self.tmp.name)
        self.log=self.cfg/'console.log'
        self.now=100.0
        self.delivery=NativeConfigDelivery(self.cfg,self.log,lambda:self.now)
        self.path=self.cfg/NAME
        self.session=(42,7)
    def stage(self,channel='all',text='Bonjour'):
        return self.delivery.stage(self.session,channel,text,'Hello','Own')
    def row(self,**changes):
        return dict({'from_log':True,'name':'Own','channel':'all','text':'Bonjour'},**changes)
    def test_confirmation_binding_allowlist(self):
        from native_cfg_delivery import confirmation_binding
        self.assertEqual(confirmation_binding('F11'),('bind "F11" "exec multilingual_chat_pilot_pending.cfg"',0x7a))
        for key in ('Off','F9','Y','F13','F10;quit'):
            with self.assertRaises(ValueError):confirmation_binding(key)
        with self.assertRaises(ValueError):confirmation_binding('F11',('F11','U'))

    def test_exact_channel_routing_and_unicode(self):
        self.stage()
        self.assertEqual(self.path.read_bytes(),(MARKER+'say "Bonjour"\n').encode())
        self.stage('team','Привет')
        self.assertEqual(self.path.read_bytes(),(MARKER+'say_team "Привет"\n').encode())
    def test_reject_unsafe_syntax_and_lengths(self):
        for text in ['','a;b','a"b','a\\b','a//b','a\nb','a\x00b','a\u202eb','a；b','a\u2028b','a'*121,'é'*61]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):self.stage(text=text)
                self.assertEqual(self.path.read_text(),EMPTY)
        with self.assertRaises(ValueError):serialize_chat('console','echo test')
    def test_reject_held_key_and_missing_identity(self):
        for session,name,held in [(None,'Own',False),(self.session,'',False),(self.session,'Own',True)]:
            with self.assertRaises(ValueError):
                self.delivery.stage(session,'all','Bonjour','Hello',name,held)
            self.assertEqual(self.path.read_text(),EMPTY)
    def test_expiry_and_context_change_clear_file(self):
        self.stage();self.now+=10
        self.assertEqual(self.delivery.poll(self.session,False),'expired')
        self.assertEqual(self.path.read_text(),EMPTY)
        self.stage()
        self.assertEqual(self.delivery.poll((42,8),False),'cancelled')
        self.assertEqual(self.path.read_text(),EMPTY)
    def test_physical_key_and_echo_grace(self):
        self.stage()
        self.delivery.poll(self.session,True)
        self.now+=.2
        self.assertEqual(self.delivery.poll(self.session,False),'awaiting_echo')
        self.assertEqual(self.path.read_text(),EMPTY)
        self.assertEqual(self.delivery.acknowledge(self.row(),self.session),'Hello')
        self.assertIsNone(self.delivery.acknowledge(self.row(),self.session))
    def test_echo_requires_exact_identity_channel_text(self):
        self.stage()
        for changes in [{'name':'Other'},{'channel':'team'},{'text':'Other'},{'from_log':False}]:
            self.assertIsNone(self.delivery.acknowledge(self.row(**changes),self.session))
        self.assertIsNone(self.delivery.acknowledge(self.row(),(42,8)))
        self.assertEqual(self.delivery.acknowledge(self.row(),self.session),'Hello')
        self.assertEqual(self.path.read_text(),EMPTY)
    def test_unconfirmed_clears_and_never_retries(self):
        self.stage();self.delivery.poll(self.session,True);self.now+=.2
        self.delivery.poll(self.session,False);self.now+=2.1
        self.assertEqual(self.delivery.poll(self.session,False),'unconfirmed')
        self.assertIsNone(self.delivery.poll(self.session,True))
        self.assertEqual(self.path.read_text(),EMPTY)
    def test_existing_unowned_file_untouched(self):
        self.path.write_text('user config')
        with self.assertRaises(OSError):NativeConfigDelivery(self.cfg,self.log)
        self.assertEqual(self.path.read_text(),'user config')
    def test_restart_clears_owned_stale_config(self):
        self.stage()
        replacement=NativeConfigDelivery(self.cfg,self.log)
        self.assertIsNone(replacement.pending)
        self.assertEqual(self.path.read_text(),EMPTY)
    def test_standard_executable_discovery_only(self):
        base=self.cfg/'game'
        exe=base/'bin'/'win64'/'cs2.exe'
        cfg=base/'csgo'/'cfg'
        cfg.mkdir(parents=True)
        (cfg.parent/'console.log').touch()
        delivery=NativeConfigDelivery.from_executable(exe)
        self.assertEqual(delivery.path,cfg.resolve()/NAME)
        self.assertTrue(delivery.matches_executable(exe))
        self.assertFalse(delivery.matches_executable(self.cfg/'cs2.exe'))
        delivery.stage(self.session,'all','Bonjour','Hello','Own')
        NativeConfigDelivery.clear_previous(exe)
        self.assertEqual(delivery.path.read_text(),EMPTY)
        with self.assertRaises(ValueError):NativeConfigDelivery.from_executable(self.cfg/'cs2.exe')

if __name__=='__main__':unittest.main()
