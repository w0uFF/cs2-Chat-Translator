import unittest
from unittest.mock import patch,MagicMock
from update_check import compare_release,check_release
import urllib.error
class UpdateTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(compare_release({'tag_name':'v19.10'},'19.4'),('available','v19.10'))
        self.assertEqual(compare_release({'tag_name':'19.4.0'},'19.4'),('current','19.4.0'))
    def test_invalid_release(self):
        for d in ({'tag_name':'nightly'},{'tag_name':'v20.0','draft':True},{'tag_name':'v20.0','prerelease':True}):
            with self.assertRaises(ValueError):compare_release(d)
    def test_missing_release(self):
        with patch('urllib.request.urlopen',side_effect=urllib.error.HTTPError('https://api.github.com',404,'not found',None,None)):
            self.assertEqual(check_release(),('none',None))
    def test_api(self):
        response=MagicMock()
        response.__enter__.return_value.read.return_value=b'{"tag_name":"v20.0"}'
        with patch('urllib.request.urlopen',return_value=response) as call:
            self.assertEqual(check_release(),('available','v20.0'))
            self.assertIn('/w0uFF/cs2-Chat-Translator/releases/latest',call.call_args.args[0].full_url)
