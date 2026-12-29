"""COOL Downloader update and repair service. Network work runs outside Qt."""
import base64,csv,hashlib,io,json,os,re,shutil,subprocess,sys,tempfile,time,zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote,urlsplit
from urllib.request import Request,urlopen
from importlib.metadata import PathDistribution
from Cryptodome.Signature import eddsa

VERSION='1.2.0'
PUBLIC='59120aab5fa6831c56bc37875fc3e4ea162fce073a759bfd6d6bd1ad9912b1e4'
REPO='coolbtech97/COOL-Downloader'
BASE='https://raw.githubusercontent.com/'+REPO+'/'
ROOT=Path(__file__).resolve().parent
LIB=ROOT/'runtime/Lib'
APP=('COOL Downloader.pyw','maintenance.py')
MEDIA=('yt_dlp','yt_dlp_ejs')
STATE=Path(os.environ['LOCALAPPDATA'])/'COOL Downloader Maintenance'
NATIVE={'tools/ffmpeg.exe':'3ab4a9c404504ebff6662d6a48661db952f88ee7fb7d5949a711cad7a763b2cf',
'tools/ffprobe.exe':'ff181a5b52664aae7a9f673c3a718440706b33511e8a3e38064ff4f21f1a7bed',
'tools/node.exe':'f5109dc868ec38703ad8f305e0aceece717cb60d4889873f434017af4e96cccb',
'runtime/python.exe':'4d6f5f81a4bca11191c4c7c6b43632694d0a4ce74e068619d8fdc161d469859a'}
def version(v):
    if not re.fullmatch(r'\d+(?:\.\d+){1,3}',v):raise ValueError('Unexpected version')
    return tuple(map(int,v.split('.')))
def sha(data):return hashlib.sha256(data).hexdigest()
def fetch(url,limit=4000000):
    req=Request(url,headers={'User-Agent':'COOL-Downloader/'+VERSION,'Cache-Control':'no-cache'})
    with urlopen(req,timeout=13) as r:
        if urlsplit(r.url).scheme!='https':raise ValueError('Insecure redirect')
        data=r.read(limit+1)
    if len(data)>limit:raise ValueError('Unexpected download size')
    return data
def verify(raw):
    env=json.loads(raw)
    payload=env['payload'].encode()
    eddsa.new(eddsa.import_public_key(bytes.fromhex(PUBLIC)),'rfc8032').verify(payload,base64.b64decode(env['signature'],validate=True))
    m=json.loads(payload)
    if m['product']!='COOL Downloader' or set(m['files'])!=set(APP) or not re.fullmatch('[a-f0-9]{40}',m['commit']):
        raise ValueError('Invalid release description')
    if version(m['version'])<version(VERSION):raise ValueError('Older release refused')
    return m
def installed(name):
    return list(LIB.glob(name+'-[0-9]*.dist-info'))
def current(name):
    matches=installed(name)
    return PathDistribution(matches[0]).version if matches else 'missing'
def check_record(name):
    try:
        dist=installed(name)
        if len(dist)!=1 or not (LIB/name).is_dir():return False
        seen=False
        for f,h,_ in csv.reader((dist[0]/'RECORD').read_text(encoding='utf8').splitlines()):
            if not f.startswith(name+'/') or not h.startswith('sha256='):continue
            path=(LIB/f).resolve()
            if not path.is_relative_to((LIB/name).resolve()):return False
            digest=base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest()).decode().rstrip('=')
            if digest!=h[7:]:return False
            seen=True
        return seen
    except Exception:return False
def wheel(name,pinned=None):
    route=name.replace('_','-')+('/'+pinned if pinned else '')
    meta=json.loads(fetch('https://pypi.org/pypi/'+route+'/json',12000000))
    info=meta['info'];v=info['version'];version(v)
    if pinned and version(v)!=version(pinned):raise ValueError('Package version mismatch')
    if info['name'].replace('-','_').lower()!=name:raise ValueError('Wrong package')
    for op,minimum in re.findall(r'(>=|>|<=|<|==|!=)\s*([0-9.]+)',info.get('requires_python') or ''):
        t=version(minimum);py=sys.version_info[:len(t)]
        if not {'>=':py>=t,'>':py>t,'<=':py<=t,'<':py<t,'==':py==t,'!=':py!=t}[op]:
            raise ValueError('Requires a different Python runtime')
    item=next(u for u in meta['urls'] if not u['yanked'] and u['filename']==name+'-'+v+'-py3-none-any.whl')
    if not item['url'].startswith('https://files.pythonhosted.org/'):raise ValueError('Unexpected wheel host')
    return dict(name=name,v=v,url=item['url'],digest=item['digests']['sha256'],requires=info.get('requires_dist') or [])
def engine():
    y=wheel('yt_dlp')
    dep=next((re.match(r'yt[-_]dlp[-_]ejs\s*==\s*([\d.]+)',r) for r in y['requires'] if re.match(r'yt[-_]dlp[-_]ejs\s*==',r)),None)
    if not dep:raise ValueError('No tested EJS version listed')
    return [y,wheel('yt_dlp_ejs',dep[1])]
def get_release():
    return verify(fetch(BASE+'main/stable.json?check='+str(int(time.time()/300)),16384))
def upstream(name):
    if name=='Python':
        cur='.'.join(map(str,sys.version_info[:3]))
        candidates=re.findall(r'href="(\d+\.\d+\.\d+)/"',fetch('https://www.python.org/ftp/python/').decode())
        latest=max((v for v in candidates if version(v)[:2]==sys.version_info[:2]),key=version)
    elif name=='Node.js':
        cur='26.13.1'
        index=json.loads(fetch('https://nodejs.org/dist/index.json'))
        latest=next(v['version'][1:] for v in index if re.fullmatch(r'v26\.\d+\.\d+',v['version']) and 'win-x64-exe' in v['files'])
    elif name=='FFmpeg / FFprobe':
        cur='9.1'
        latest=fetch('https://www.gyan.dev/ffmpeg/builds/release-version').decode().strip()
    elif name=='Firefox':
        cur=re.search(r'(?m)^Version=([\d.]+)',(ROOT/'core/application.ini').read_text())[1]
        latest=json.loads(fetch('https://product-details.mozilla.org/1.0/firefox_versions.json'))['LATEST_FIREFOX_VERSION']
    else:
        pkg={'Qt':'pyside6_essentials','Pillow':'pillow'}[name]
        cur=current(pkg)
        latest=json.loads(fetch('https://pypi.org/pypi/'+pkg+'/json',16000000))['info']['version']
    return name+' '+cur+(' (upstream '+latest+')' if version(latest)>version(cur) else '')
def hash_file(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def scan(deep=False):
    plan=dict(app=None,wheels=[],lines=[],issues=[],faults=[],native={},catalog=[],deep=deep)
    with ThreadPoolExecutor(max_workers=8) as workers:
        catalog={n:workers.submit(upstream,n) for n in ('Python','Qt','Node.js','FFmpeg / FFprobe','Firefox','Pillow')}
        release=workers.submit(get_release);packages=workers.submit(engine)
        try:
            m=release.result()
            newer=version(m['version'])>version(VERSION)
            bad=any(not (ROOT/n).exists() or sha((ROOT/n).read_bytes().replace(b'\r\n',b'\n'))!=m['files'][n] for n in APP)
            if newer or (bad and deep):plan['app']=m
            plan['lines'].append('COOL Downloader '+VERSION+('  →  '+m['version'] if newer else '  ·  modified, run Repair scan' if bad else '  ·  verified'))
        except Exception as e:plan['issues'].append('GitHub release could not be verified ('+str(e)[:90]+').')
        try:
            pair=packages.result()
            for item in pair:
                name=item['name'];cur=current(name);desired=item['v']
                needs=cur=='missing' or version(cur)<version(desired)
                broken=deep and not check_record(name)
                if cur!='missing' and version(cur)>version(desired):
                    raise ValueError('Newer local engine detected. Review versions manually.')
                if needs or broken:plan['wheels'].append(item)
                plan['lines'].append(name.replace('_','-')+' '+cur+('  →  '+desired if needs else '  ·  repair' if broken else '  ·  current'))
        except Exception as e:
            plan['wheels']=[]
            plan['issues'].append('PyPI engine check incomplete ('+str(e)[:90]+').')
        for name,task in catalog.items():
            try:plan['catalog'].append(task.result())
            except Exception:plan['catalog'].append(name+' (check unavailable)')
    if deep:
        for n,digest in NATIVE.items():
            try:
                good=hash_file(ROOT/n)==digest
            except OSError:good=False
            if not good:
                candidate=shutil.which(Path(n).name)
                if candidate and hash_file(Path(candidate))==digest:
                    plan['native'][n]=candidate
                    plan['lines'].append('Restore verified copy of '+Path(n).name)
                else:plan['faults'].append(n)
        for n in ['core/firefox.exe','runtime/pythonw.exe','runtime/python312.dll','COOL Downloader.exe','runtime/Lib/PySide6/Qt6Core.dll']:
            if not (ROOT/n).is_file():plan['faults'].append(n)
        if not plan['faults'] and not plan['native']:plan['lines'].append('Bundled tools passed local checks.')
    return plan

def unpack_wheel(item,stage):
    raw=fetch(item['url'],32000000)
    if sha(raw)!=item['digest']:raise ValueError('Wheel checksum failed')
    name=item['name'];info=name+'-'+item['v']+'.dist-info'
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if sum(f.file_size for f in archive.infolist())>120000000:raise ValueError('Package too large')
        for file in archive.infolist():
            if file.filename.startswith(name+'-'+item['v']+'.data/data/share/'):continue
            parts=file.filename.rstrip('/').split('/')
            if parts[0] not in (name,info) or any(p in ('','.','..') or ':' in p or chr(92) in p for p in parts):
                raise ValueError('Unexpected wheel path')
            if not file.is_dir():
                target=stage.joinpath(*parts);target.parent.mkdir(exist_ok=True,parents=True)
                with target.open('xb') as f:f.write(archive.read(file))
    if not (stage/name).is_dir() or not (stage/info/'METADATA').exists():raise ValueError('Incomplete package')
    return [name,info]
def prepare(plan):
    STATE.mkdir(exist_ok=True,parents=True)
    stage=Path(tempfile.mkdtemp(prefix='cool-',dir=STATE))
    try:
        files=[];remove=[]
        for n,source in plan.get('native',{}).items():
            (stage/n).parent.mkdir(exist_ok=True)
            shutil.copyfile(source,stage/n)
            if hash_file(stage/n)!=NATIVE[n]:raise ValueError('Tool integrity check failed')
            files.append(n)
        if plan['app']:
            m=plan['app']
            for n in APP:
                data=fetch(BASE+m['commit']+'/'+quote(n),2000000)
                if sha(data)!=m['files'][n]:raise ValueError('Release checksum mismatch for '+n)
                compile(data,n,'exec')
                (stage/n).write_bytes(data);files.append(n)
        for w in plan['wheels']:
            files.extend(unpack_wheel(w,stage))
            remove.extend(p.name for p in installed(w['name']) if p.name not in files)
        return stage,files,remove
    except Exception:
        shutil.rmtree(stage,ignore_errors=True);raise
def probe():
    script="""import sys,runpy,pathlib
from yt_dlp import YoutubeDL
import yt_dlp_ejs
d=runpy.run_path('COOL Downloader.pyw')
app=d['QApplication']([])
d['light_theme'](app)
w=d['Window'](True)
assert w.windowTitle()=='COOL Downloader'
"""
    result=subprocess.run([str(ROOT/'runtime/python.exe'),'-B','-c',script],cwd=ROOT,timeout=45,
        capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,
        env=dict(os.environ,LOCALAPPDATA=str(STATE/'probe')))
    if result.returncode:raise RuntimeError('Startup check failed. Previous version restored.')
def apply(prepared):
    stage,files,remove=prepared
    backup=stage/'backup';backup.mkdir()
    moved=[];added=[]
    def dest(n):return (ROOT if n in APP or n in NATIVE else LIB)/n
    try:
        for n in [*files,*remove]:
            target=dest(n)
            (backup/n).parent.mkdir(exist_ok=True,parents=True)
            target.parent.mkdir(exist_ok=True,parents=True)
            if target.exists():
                target.replace(backup/n);moved.append(n)
            if n in files:
                (stage/n).replace(target);added.append(n)
        probe()
    except Exception:
        for n in reversed(added):dest(n).replace(stage/n)
        for n in reversed(moved):(backup/n).replace(dest(n))
        shutil.rmtree(stage,ignore_errors=True)
        raise
    shutil.rmtree(stage,ignore_errors=True)
