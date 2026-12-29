import unittest, tempfile, runpy, json, io, zipfile, base64
from pathlib import Path
from unittest.mock import patch

here=Path(__file__).resolve().parent
m=runpy.run_path(str(here/'maintenance.py'))
g=m['apply'].__globals__
class Updates(unittest.TestCase):
    def test_unsigned(self):
        with self.assertRaises(ValueError):
            m['verify'](json.dumps({'payload':'{}','signature':base64.b64encode(bytes(64)).decode()}))
    def test_checksum(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(g,fetch=lambda *a:b'changed'):
            with self.assertRaisesRegex(ValueError,'checksum'):
                m['unpack_wheel'](dict(url='',digest='0'*64),Path(temp))
    def test_outside_path(self):
        z=io.BytesIO()
        with zipfile.ZipFile(z,'w') as f:f.writestr('yt_dlp/../../escape','x')
        with tempfile.TemporaryDirectory() as temp,patch.dict(g,fetch=lambda *a:z.getvalue()):
            with self.assertRaisesRegex(ValueError,'Unexpected wheel path'):
                m['unpack_wheel'](dict(url='',name='yt_dlp',v='1.0',digest=m['sha'](z.getvalue())),Path(temp))
    def test_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);stage=root/'stage';stage.mkdir()
            for n in m['APP']:
                (root/n).write_text('before')
                (stage/n).write_text('after')
            def fail():raise RuntimeError('unhealthy')
            with patch.dict(g,ROOT=root,probe=fail):
                with self.assertRaisesRegex(RuntimeError,'unhealthy'):
                    m['apply']((stage,m['APP'],[]))
            for n in m['APP']:self.assertEqual((root/n).read_text(),'before')
            self.assertFalse(stage.exists())
    def test_feed_if_present(self):
        path=here/'stable.json'
        if path.exists() and json.loads(json.loads(path.read_bytes())['payload'])['version']==m['VERSION']:self.assertEqual(m['verify'](path.read_bytes())['product'],'COOL Downloader')
if __name__=='__main__':unittest.main()
