"""Run on the release owner's Windows account with the bundled runtime."""
import ctypes, os, json, sys, re, base64, hashlib
from pathlib import Path
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

ROOT=Path(__file__).resolve().parent
KEY=Path(os.environ['LOCALAPPDATA'])/'COOL Release Signing'/'signing-key.dpapi'
class Blob(ctypes.Structure):
    _fields_=[('size',ctypes.c_ulong),('data',ctypes.c_void_p)]
def protect(data,lock):
    buf=ctypes.create_string_buffer(data)
    source=Blob(len(data),ctypes.addressof(buf))
    target=Blob()
    dll=ctypes.windll.crypt32
    func=dll.CryptProtectData if lock else dll.CryptUnprotectData
    if not func(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target)):
        raise ctypes.WinError()
    try:return ctypes.string_at(target.data,target.size)
    finally:ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))

def main():
    if sys.argv[1:]==['init']:
        KEY.parent.mkdir(exist_ok=True,parents=True)
        key=ECC.generate(curve='Ed25519')
        with KEY.open('xb') as f:f.write(protect(key.export_key(format='DER'),True))
    key=ECC.import_key(protect(KEY.read_bytes(),False))
    public=key.public_key().export_key(format='raw').hex()
    if sys.argv[1:]==['init']:
        print(public)
        return
    commit=sys.argv[1]
    if not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('Pass the full source commit ID')
    code=(ROOT/'maintenance.py').read_text(encoding='utf8')
    if "PUBLIC='"+public+"'" not in code:raise ValueError('Wrong signing key')
    version=re.search(r"(?m)^VERSION='([0-9]+[.][0-9]+[.][0-9]+)'",code)[1]
    files={}
    for name in ['COOL Downloader.pyw','maintenance.py']:
        data=(ROOT/name).read_bytes().replace(b'\r\n',b'\n')
        from urllib.request import urlopen
        from urllib.parse import quote
        with urlopen('https://raw.githubusercontent.com/coolbtech97/COOL-Downloader/'+commit+'/'+quote(name),timeout=25) as source:
            if source.read()!=data:raise ValueError('Remote source differs from local '+name)
        compile(data,name,'exec')
        files[name]=hashlib.sha256(data).hexdigest()
    payload=json.dumps(dict(product='COOL Downloader',version=version,commit=commit,files=files),sort_keys=True,separators=(',',':'))
    signature=eddsa.new(key,'rfc8032').sign(payload.encode())
    (ROOT/'stable.json').write_text(json.dumps(dict(payload=payload,signature=base64.b64encode(signature).decode()),indent=2)+'\n',encoding='utf8')
    print('Signed',version,commit)
if __name__=='__main__':main()
