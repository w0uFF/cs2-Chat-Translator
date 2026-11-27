import os
import unittest
from unittest.mock import patch

@unittest.skipUnless(os.name=='nt','Windows tray backend')
class TrayTests(unittest.TestCase):
    def test_real_menu_constructed_and_actions_queued(self):
        import pystray
        from windows_tray import TrayController
        # Use the real Windows backend and image/menu construction, but no
        # assumption that a hosted CI session has an interactive Explorer tray.
        with patch('threading.Thread.start'):
            tray=TrayController()
        self.addCleanup(tray.close)
        self.assertEqual(tray.icon.title,'CS2 Chat Translator')
        menu=list(tray.icon.menu)
        labels=[item.text for item in menu if item is not pystray.Menu.SEPARATOR]
        self.assertEqual(labels,['Settings','Show translator','Hide translator','Check for updates','Exit translator'])
        self.assertTrue(menu[0].default)
        for item in menu:
            if item is not pystray.Menu.SEPARATOR:item(tray.icon)
        self.assertEqual(list(tray.drain()),['settings','show','hide','updates','exit'])
        tray.close()
        self.assertEqual(list(tray.drain()),[])
