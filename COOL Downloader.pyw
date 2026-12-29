import os,re,threading,subprocess,sys,time,uuid
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
local = Path(os.environ['LOCALAPPDATA'])
install=Path(__file__).resolve().parent
python=install/'runtime/python.exe'
tools=install/'tools'
import runpy,types
maint=types.SimpleNamespace(**runpy.run_path(str(install/'maintenance.py')))
env=os.environ.copy()
env['PATH']=str(tools)+os.pathsep+env.get('PATH','')

def video_id(text):
    try:
        u = urlsplit(text.strip())
        host = u.hostname or ''
        if u.scheme not in ('http','https'):
            return
        if host == 'youtu.be':
            key = u.path.strip('/')
        elif host == 'youtube.com' or host.endswith('.youtube.com'):
            if u.path == '/watch':
                key = parse_qs(u.query)['v'][0]
            elif u.path.startswith(('/shorts/', '/live/', '/embed/')):
                key = u.path.split('/')[2]
            else:
                return
        else:
            return
        if re.fullmatch('[a-zA-Z0-9_-]{11}',key):
            return key
    except (ValueError,KeyError,IndexError):
        return


import json, queue, itertools
from io import BytesIO
from urllib.request import urlopen
from PIL import Image, ImageOps
from concurrent.futures import ThreadPoolExecutor
events = queue.Queue()
common = [str(python),'-m','yt_dlp','--ignore-config','--no-playlist',
          '--ffmpeg-location',str(tools),'--js-runtimes','node:'+str(tools/'node.exe'),'--no-color','--encoding','utf-8','--socket-timeout','20']
options = dict(encoding='utf8', errors='replace', env=env, creationflags=subprocess.CREATE_NO_WINDOW)
browser=install/'core/firefox.exe'
data_dir=local/('VideoSaver' if (local/'VideoSaver').exists() else 'COOL Downloader')
profile=data_dir/'YouTubeProfile'
login_window=None
login_state='checking'
probe_id=0
probe_timer=None
probe_code=r'''
import sys,re
from yt_dlp import YoutubeDL
try:
    with YoutubeDL({'cookiesfrombrowser':('firefox',sys.argv[1]),'quiet':True,'no_warnings':True,'socket_timeout':10}) as client:
        with client.urlopen('https://www.youtube.com/') as response:
            page=response.read(1500000)
        match=re.search(rb'"LOGGED_IN"\s*:\s*(true|false)',page)
        print(('yes' if match[1]==b'true' else 'no') if match else 'unknown')
except Exception:
    print('unknown')
'''

def verify_session(token):
    state='unknown'
    try:
        if not session_args():
            state='no'
        else:
            result=subprocess.run([str(python),'-c',probe_code,str(profile)],
                                  capture_output=True,timeout=20,**options)
            value=result.stdout.strip()
            if result.returncode==0 and value in ('yes','no'):
                state=value
    except (OSError,subprocess.TimeoutExpired):
        pass
    events.put(('session',token,state))

def session_args():
    if (profile/'cookies.sqlite').is_file():
        return ['--cookies-from-browser','firefox:'+str(profile)]
    return []

def needs_login(text):
    return any(fragment in text.lower() for fragment in (
        'sign in','not a bot','login required','login_required','authentication required',
        'cookies are no longer valid','cookies have expired','http error 401','log in to'))

def readable_error(text):
    if needs_login(text):
        return 'YouTube needs verification. Click Sign in again, complete the check and close Firefox.'
    return text

def url(key):
    return 'https://www.youtube.com/watch?v='+key

def formats(data):
    if data.get('is_live'):
        raise ValueError('This video is live. Try again after the stream ends.')
    streams = [f for f in data['formats'] if not f.get('has_drm')]
    audio = any(f.get('vcodec')=='none' and f.get('acodec') not in (None,'none') for f in streams)
    sizes = set()
    for f in streams:
        if f.get('vcodec') in (None,'none') or not f.get('height'):
            continue
        if not audio and f.get('acodec') in (None,'none'):
            continue
        h,w = int(f['height']),int(f.get('width') or f['height'])
        sizes.add((h,w))
    if not sizes:
        raise ValueError('No downloadable video with audio was found.')
    choices = {}
    for h,w in sorted(sizes,reverse=True):
        label = str(min(h,w))+'p'
        filt = '[height='+str(h)+'][width='+str(w)+']'
        choices.setdefault(label,'bv'+filt+'+ba/b'+filt)
    return choices

def thumbnail(token,key):
    try:
        with urlopen('https://i.ytimg.com/vi/'+key+'/mqdefault.jpg',timeout=8) as response:
            with Image.open(BytesIO(response.read(2000000))) as img:
                preview=ImageOps.fit(img.convert('RGB'),(416,234),method=Image.Resampling.LANCZOS)
        events.put(('thumbnail',token,preview))
    except Exception:
        events.put(('thumbnail',token,None))

def inspect_video(token,key):
    try:
        r = subprocess.run(common+session_args()+['--dump-single-json','--no-warnings','--',url(key)],
                           capture_output=True,timeout=85,**options)
        if r.returncode:
            raise ValueError(r.stderr.strip() or 'Could not find this video.')
        data = json.loads(r.stdout)
        events.put(('found',token,key,data['title'],formats(data)))
    except Exception as exc:
        events.put(('error',token,str(exc)))

root=data_dir
db=root/'queue.json'

blue='#315AF3'
paths={
 'save':'M12 3v12m-5-5 5 5 5-5 M4 15v4q0 2 2 2h12q2 0 2-2v-4',
 'folder':'M3 19V5q0-1 1-1h6l2 3h8q1 0 1 1v11q0 1-1 1H4q-1 0-1-1Z M3 10h18',
 'paste':'M8 5H5v16h14V5h-3 M9 3h6v4H9Z M9 12h6m-6 4h4',
 'link':'M9 15l6-6M10 7l2-2a5 5 0 0 1 7 7l-2 2 M14 17l-2 2a5 5 0 0 1-7-7l2-2',
 'user':'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21a8 7 0 0 1 16 0',
 'video':'M3 5h13v14H3z M16 10l5-3v10l-5-3',
 'audio':'M9 17V5l11-2v12M9 17a3 3 0 1 1-6 0 3 3 0 0 1 6 0M20 15a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
 'pause':'M8 5v14M16 5v14','play':'M6 4l13 8-13 8Z','close':'M6 6l12 12M18 6 6 18',
 'retry':'M4 11a8 8 0 1 1 1 6M4 5v6h6','list':'M4 5h16M4 12h16M4 19h11',
 'check':'M5 12l5 5L20 6','settings':'M3 7h5m4 0h9M3 17h10m4 0h4M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0'}
def svg(body,w,h):
    p=QPixmap(w*2,h*2); p.fill(Qt.transparent)
    painter=QPainter(p)
    QSvgRenderer(body.encode()).render(painter)
    painter.end();p.setDevicePixelRatio(2)
    return p
def icon(name,color='#405173'):
    return QIcon(svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{paths[name]}" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',22,22))
def box(horizontal=True,gap=10,pad=0):
    b=QHBoxLayout() if horizontal else QVBoxLayout()
    b.setContentsMargins(pad,pad,pad,pad);b.setSpacing(gap)
    return b
def label(text,style=''):
    w=QLabel(text);w.setTextFormat(Qt.PlainText);w.setStyleSheet(style);return w
def button(text,fn,symbol=None,kind='',hint=''):
    b=QPushButton(text);b.setObjectName(kind);b.setCursor(Qt.PointingHandCursor)
    if symbol:b.setIcon(icon(symbol,'white' if kind=='primary' else '#42557B'))
    if hint:b.setToolTip(hint)
    b.clicked.connect(lambda: fn())
    return b
def async_call(fn,*args):
    threading.Thread(target=fn,args=args,daemon=True).start()
def open_dir(directory):
    try:
        Path(directory).mkdir(exist_ok=True,parents=True)
        os.startfile(directory)
    except OSError as exc:QMessageBox.warning(None,'Folder',str(exc))
def transient(error):
    return not needs_login(error) and bool(re.search(
        r'timed? out|timeout|connection|network|temporar|unreachable|reset by peer|remote end closed|'
        r'getaddrinfo|resolve host|name resolution|dns |incomplete|bytes read|unexpected eof|'
        r'HTTP Error (?:408|425|429|5\d\d)|WinError (?:100\d+|11001)|socket|transport error|'
        r'unable to download (?:webpage|api page)|fragment .*not found',error,re.I))
def command(j):
    audio=j['fmt'] in ('mp3','original')
    extra=['-x','--audio-format','best'] if j['fmt']=='original' else ['-x','--audio-format','mp3','--audio-quality','0'] if audio else []
    suffix='original audio' if j['fmt']=='original' else 'audio' if audio else '%(width)sx%(height)s'
    return common[1:]+session_args()+extra+[
        '--progress','--continue','--part','--no-overwrites','--abort-on-unavailable-fragments',
        '--retries','2','--fragment-retries','2','--extractor-retries','2',
        '--retry-sleep','2','--retry-sleep','fragment:2','--newline','--progress-delta','0.5',
        '--windows-filenames','--trim-filenames','135','-f','ba/b' if audio else j['fmt'],
        '-S','abr,asr' if audio else 'res,ext:mp4:m4a','-P',j['directory'],
        '-o','%(title)s [%(id)s] '+suffix+'.%(ext)s',
        '--print','after_move:FILE:%(filepath)s','--no-simulate','--',url(j['key'])]

style="""
QWidget {font-family:'Segoe UI';font-size:14px;color:#1B2842}
QWidget#window,QScrollArea,QWidget#rows {background:#F4F6FB;border:none}
QFrame#card {background:white;border:1px solid #DFE5F0;border-radius:16px}
QFrame#header {background:white;border-bottom:1px solid #DEE4F0}
QLabel {background:transparent;border:none}
QPushButton,QComboBox,QLineEdit,QSpinBox {background:white;border:1px solid #D8DFEB;border-radius:9px;padding:9px 12px;font-weight:600;min-height:19px}
QLineEdit {font-weight:400;padding:11px}
QComboBox::drop-down {border:none;width:20px} QLineEdit:focus,QComboBox:focus {border:1px solid #4469FA}
QPushButton:hover,QComboBox:hover {background:#F0F4FF;border-color:#B5C8F9}
QPushButton:checked,QPushButton#soft {background:#EAF0FF;color:#254ED7;border-color:#C9D7FF}
QPushButton#primary {color:white;background:#315AF3;border:1px solid #315AF3;padding:11px 17px}
QPushButton#primary:hover {background:#2247D3}
QPushButton#primary:disabled {background:#95A9EC;border-color:#95A9EC}
QPushButton#plain {background:transparent;border:none;color:#536486}
QPushButton#plain:hover {background:#E6EBF6}
QPushButton#small {padding:6px;min-width:21px}
QPushButton#tab {border:none;background:transparent;color:#64738D;padding:7px 13px}
QPushButton#tab:checked {background:#E3EAFF;color:#2348C6}
QProgressBar {background:#E9EEF7;border:0;border-radius:3px;max-height:6px}
QProgressBar::chunk {background:#4265F7;border-radius:3px}
QScrollBar:vertical {background:transparent;width:8px}
QScrollBar::handle:vertical {background:#CDD6E7;border-radius:4px;min-height:30px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QToolTip {background:#172644;color:white;padding:5px}
"""
muted='color:#61708C;font-size:13px'
strong='font-size:18px;font-weight:700'
art="""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 208 117">
<defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="#91b2fc"/><stop offset="1" stop-color="#fbe4d6"/></linearGradient>
<clipPath id="box"><rect width="208" height="117" rx="11"/></clipPath></defs>
<g clip-path="url(#box)"><rect width="208" height="117" fill="url(#sky)"/>
<circle cx="154" cy="33" r="17" fill="#fff3d3"/>
<path fill="#889bf0" d="M0 70L35 35L70 67L103 44L148 78L208 36V117H0Z"/>
<path fill="#536ed6" d="M0 46L52 69L74 62L122 89L172 55L208 71V117H0Z"/>
<path fill="#3047a6" d="M0 74Q48 61 93 94Q151 102 208 67V117H0Z"/>
<path fill="#162c77" d="M0 103Q71 112 138 93L208 83V117H0Z"/>
<circle cx="104" cy="58" r="22" fill="#fff" opacity=".94"/><path d="M99 49L113 58L99 67Z" fill="#3254da"/></g></svg>"""
class QualityBox(QComboBox):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setStyleSheet('QComboBox { color:#234DB6; } QComboBox:disabled {color:#58709A;}')
        menu=QListView(self)
        self.setView(menu)
        menu.setStyleSheet("""
            QListView { background:#FFFFFF; color:#234DB6; border:1px solid #CDD9F1;
                        outline:none; padding:3px; selection-background-color:#DFEAFF;
                        selection-color:#163C9C; }
            QListView::item { background:#FFFFFF; color:#234DB6; padding:5px 8px;
                              min-height:20px; border-radius:4px; }
            QListView::item:hover { background:#EFF4FF; }
            QListView::item:selected { background:#DFEAFF; color:#163C9C; }
        """)
        self.setMaxVisibleItems(12)

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.isEnabled():
            paint=QPainter(self)
            paint.setRenderHint(QPainter.Antialiasing)
            paint.setPen(QPen(QColor('#536486'),1.6))
            x,y=self.width()-17,self.height()//2
            paint.drawPolyline(QPolygon([QPoint(x-4,y-2),QPoint(x,y+2),QPoint(x+4,y-2)]))
            paint.end()

def playlist_id(text):
    try:
        u=urlsplit(text.strip())
        host=u.hostname or ''
        if u.scheme in ('http','https') and (host in ('youtu.be','youtube.com') or host.endswith('.youtube.com')):
            key=parse_qs(u.query).get('list',[''])[0]
            if re.fullmatch(r'[A-Za-z0-9_-]{2,150}',key):return key
    except ValueError:pass

def load_playlist(token,key):
    try:
        args=[x for x in common if x!='--no-playlist']+session_args()+[
            '--flat-playlist','--yes-playlist','--dump-single-json','--',
            'https://www.youtube.com/playlist?list='+key]
        r=subprocess.run(args,capture_output=True,timeout=240,**options)
        if r.returncode:
            raise ValueError(r.stderr.strip().split('ERROR:')[-1].strip() or 'Could not open playlist.')
        data=json.loads(r.stdout)
        rows=[]
        for i,video in enumerate(data.get('entries') or [],1):
            v=video or {}
            vid=v.get('id') or ''
            name=v.get('title') or 'Unavailable video'
            reason=''
            if not re.fullmatch('[a-zA-Z0-9_-]{11}',vid) or name.lower() in ('[private video]','[deleted video]','unavailable video','[unavailable video]'):
                reason='Unavailable'
            elif v.get('live_status') in ('is_live','is_upcoming'):
                reason='Live or upcoming'
            seconds=int(v.get('duration') or 0)
            mins,secs=divmod(seconds,60)
            length=(f'{mins//60}:{mins%60:02}:{secs:02}' if mins>=60 else f'{mins}:{secs:02}') if seconds else ''
            rows.append((vid,name,reason,length))
        if not rows:raise ValueError('This playlist is empty or unavailable to your account.')
        events.put(('playlist',token,data.get('title') or 'YouTube playlist',rows))
    except Exception as exc:events.put(('error',token,str(exc)))

def playlist_thumbnail(target,index,key):
    image=None
    try:
        with urlopen('https://i.ytimg.com/vi/'+key+'/mqdefault.jpg',timeout=7) as response:
            with Image.open(BytesIO(response.read(2000000))) as raw:
                image=ImageOps.fit(raw.convert('RGB'),(192,108)).tobytes()
    except Exception:pass
    target.put((index,image))

def batch_format(q):
    if q=='Best audio':return 'original'
    if q=='MP3':return 'mp3'
    if q=='Best video':return 'bv+ba/b'
    n=int(q[:-1])
    # Restrict the shorter side, including portrait videos.
    return '/'.join(f'bv[{dimension}<={n}]+ba/b[{dimension}<={n}]' for dimension in ('height','width'))

def draw_tick(painter,x,y,state):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    filled=state!=Qt.Unchecked
    painter.setPen(QPen(QColor(blue if filled else '#91A2BC'),1.4))
    painter.setBrush(QColor(blue if filled else '#FFFFFF'))
    painter.drawRoundedRect(QRectF(x+1,y+1,16,16),4,4)
    if filled:
        painter.setPen(QPen(QColor('white'),2))
        if state==Qt.PartiallyChecked:painter.drawLine(x+5,y+9,x+13,y+9)
        else:painter.drawPolyline(QPolygon([QPoint(x+4,y+9),QPoint(x+8,y+13),QPoint(x+14,y+5)]))
    painter.restore()

class SelectBox(QCheckBox):
    def paintEvent(self,event):
        p=QPainter(self)
        draw_tick(p,0,(self.height()-18)//2,self.checkState())
        p.setPen(QColor('#1B2842'))
        p.drawText(self.rect().adjusted(24,0,0,0),Qt.AlignLeft|Qt.AlignVCenter,self.text())
    def nextCheckState(self):
        self.setCheckState(Qt.Unchecked if self.checkState()==Qt.Checked else Qt.Checked)

class PlaylistDialog(QDialog):
    def __init__(self,parent,title,entries):
        super().__init__(parent)
        self.setWindowTitle('Choose playlist videos')
        self.setWindowModality(Qt.WindowModal)
        self.entries=entries;self.images=queue.Queue();self.requested=set();self.busy=0
        self.resize(min(815,parent.width()),min(688,parent.screen().availableGeometry().height()-58))
        self.setMinimumSize(644,440)
        self.setStyleSheet('QDialog {background:#F4F6FB} QListWidget {background:white;border:1px solid #DDE4F2;border-radius:12px;outline:0;padding:4px} QListWidget::item {padding:5px;border-bottom:1px solid #EEF1F7} QListWidget::item:hover {background:#EFF4FF} QCheckBox {font-weight:600} QCheckBox::indicator,QListWidget::indicator {width:18px;height:18px}')
        layout=box(False,11,19);self.setLayout(layout)
        heading=label(title,strong);heading.setToolTip(title)
        heading.setText(heading.fontMetrics().elidedText(title,Qt.ElideRight,self.width()-60))
        layout.addWidget(heading)
        top=box();layout.addLayout(top)
        self.all=SelectBox('Select all');self.all.setTristate(True)
        self.all.clicked.connect(self.select_all);top.addWidget(self.all)
        self.count=label('',muted);top.addWidget(self.count);top.addStretch()
        if video_id(parent.link.text()):
            top.addWidget(button('Just this video',self.single,None,'plain'))
        self.list=QListWidget()
        self.list.setIconSize(QSize(96,54));self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setTextElideMode(Qt.ElideRight)
        layout.addWidget(self.list,1)
        self.available=[]
        placeholder=QIcon(parent.art)
        for i,(key,name,reason,length) in enumerate(entries):
            item=QListWidgetItem(placeholder,f'  {i+1}.  {name}')
            item.setSizeHint(QSize(1,70));item.setToolTip(name)
            item.setData(Qt.UserRole,reason or length)
            if reason:
                item.setFlags(Qt.NoItemFlags)
            else:
                item.setFlags(Qt.ItemIsEnabled|Qt.ItemIsUserCheckable|Qt.ItemIsSelectable)
                item.setCheckState(Qt.Unchecked)
                self.available.append(i)
            self.list.addItem(item)
        self.list.setItemDelegate(PlaylistDelegate(self.list))
        self.list.itemChanged.connect(self.update_count)
        bottom=box();layout.addLayout(bottom)
        bottom.addWidget(label('Quality','font-weight:600'))
        self.quality=QualityBox();self.quality.setMinimumWidth(148)
        self.quality.addItems(['Best video','4320p','2160p','1440p','1080p','720p','480p','360p','240p','144p','Best audio','MP3'])
        self.quality.setCurrentText('1080p')
        bottom.addWidget(self.quality);bottom.addStretch()
        bottom.addWidget(button('Cancel',self.reject))
        self.submit=button('Download',self.accept,'save','primary')
        bottom.addWidget(self.submit)
        self.note=label('',muted);self.note.setWordWrap(True);layout.addWidget(self.note)
        self.quality.currentTextChanged.connect(self.explain)
        self.explain();self.update_count()
        self.loader=QTimer(self);self.loader.timeout.connect(self.load_visible);self.loader.start(110)
        self.finished.connect(lambda _:self.loader.stop())
    def explain(self):
        q=self.quality.currentText()
        self.note.setText({'Best audio':'Highest-quality audio only, kept in its original format. No video or MP3 conversion.',
                           'MP3':'Audio only, converted to MP3 for compatibility.',
                           'Best video':'Highest available resolution with audio for each video.'}.get(q,
                           'Each video uses '+q+' with audio, or the next lower resolution if needed.'))
    def single(self):
        key=video_id(self.parent().link.text())
        self.reject()
        if key:self.parent().link.setText(url(key));self.parent().check()
    def selected(self):
        return [self.entries[i] for i in self.available if self.list.item(i).checkState()==Qt.Checked]
    def select_all(self):
        with QSignalBlocker(self.list):
            for i in self.available:self.list.item(i).setCheckState(self.all.checkState())
        self.update_count()
    def update_count(self,*args):
        n=len(self.selected());total=len(self.available);missing=len(self.entries)-total
        self.all.setEnabled(total>0)
        self.all.setCheckState(Qt.Unchecked if not n else Qt.Checked if n==total else Qt.PartiallyChecked)
        self.count.setText(f'{n} of {total} selected'+(f'   ·   {missing} unavailable' if missing else ''))
        self.submit.setText(f'Download {n}' if n else 'Download')
        self.submit.setEnabled(n>0)
    def load_visible(self):
        while not self.images.empty():
            i,data=self.images.get();self.busy-=1
            if data:
                p=QPixmap.fromImage(QImage(data,192,108,576,QImage.Format_RGB888).copy())
                p.setDevicePixelRatio(2)
                with QSignalBlocker(self.list):self.list.item(i).setIcon(QIcon(p))
        first=max(0,self.list.indexAt(QPoint(8,8)).row())
        for i in range(first,min(len(self.entries),first+self.list.height()//70+4)):
            if self.busy>=5:break
            key,_,reason,_=self.entries[i]
            if reason or i in self.requested:continue
            self.requested.add(i);self.busy+=1
            async_call(playlist_thumbnail,self.images,i,key)

class PlaylistDelegate(QStyledItemDelegate):
    def editorEvent(self,event,model,option,index):
        if not (index.flags() & Qt.ItemIsUserCheckable):return False
        if ((event.type()==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton and option.rect.contains(event.pos()))
            or (event.type()==QEvent.KeyPress and event.key() in (Qt.Key_Space,Qt.Key_Select))):
            checked=index.data(Qt.CheckStateRole)==Qt.Checked.value
            return model.setData(index,Qt.Unchecked.value if checked else Qt.Checked.value,Qt.CheckStateRole)
        return False
    def paint(self,painter,option,index):
        painter.save()
        r=option.rect
        y=r.top()+r.height()//2
        checked=index.data(Qt.CheckStateRole)==Qt.Checked.value
        if checked or option.state & QStyle.State_MouseOver:
            painter.fillRect(r,QColor('#EFF4FF' if checked else '#F6F8FC'))
        if index.flags() & Qt.ItemIsUserCheckable:
            draw_tick(painter,r.left()+8,y-9,Qt.Checked if checked else Qt.Unchecked)
        index.data(Qt.DecorationRole).paint(painter,QRect(r.left()+37,y-27,96,54))
        tag=index.data(Qt.UserRole) or ''
        painter.setPen(QColor('#64748B'))
        painter.drawText(r.adjusted(0,0,-11,0),Qt.AlignRight|Qt.AlignVCenter,tag)
        painter.setPen(QColor('#1B2842'))
        textrect=r.adjusted(141,0,-option.fontMetrics.horizontalAdvance(tag)-24,0)
        painter.drawText(textrect,Qt.AlignLeft|Qt.AlignVCenter,option.fontMetrics.elidedText(index.data(),Qt.ElideRight,textrect.width()))
        painter.setPen(QColor('#E9EFF8'))
        painter.drawLine(r.bottomLeft(),r.bottomRight())
        painter.restore()

class AboutDialog(QDialog):
    PHONE='+918271271774'

    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('About COOL Downloader')
        self.setWindowFlag(Qt.WindowContextHelpButtonHint,False)
        self.setMinimumWidth(420)
        content=box(False,16,22)
        self.setLayout(content)
        heading=box(True,14)
        logo=label('')
        logo.setPixmap(parent.windowIcon().pixmap(QSize(54,54),self.devicePixelRatioF()))
        heading.addWidget(logo)
        identity=box(False,2)
        identity.addWidget(label('COOL Downloader','font-size:21px;font-weight:700;color:#254CD8'))
        identity.addWidget(label('Version '+maint.VERSION+'   ·   Windows x64',muted))
        heading.addLayout(identity,1)
        content.addLayout(heading)
        card=QFrame()
        card.setObjectName('card')
        details=box(False,6,18)
        card.setLayout(details)
        details.addWidget(label('Designed and developed by',muted))
        details.addWidget(label('Anand Kumar',strong))
        details.addSpacing(7)
        details.addWidget(label('Contact',muted))
        phone=box()
        number=label(self.PHONE,'font-size:17px;font-weight:600')
        number.setTextInteractionFlags(Qt.TextSelectableByMouse)
        phone.addWidget(number,1)
        self.copy=button('Copy number',self.copy_number,None,'soft')
        phone.addWidget(self.copy)
        details.addLayout(phone)
        content.addWidget(card)
        actions=box()
        actions.addWidget(button('View on GitHub',lambda:QDesktopServices.openUrl(QUrl('https://github.com/'+maint.REPO)),None,'plain'))
        actions.addStretch()
        close=button('Close',self.accept,None,'primary')
        close.setDefault(True)
        actions.addWidget(close)
        content.addLayout(actions)

    def copy_number(self):
        QApplication.clipboard().setText(self.PHONE)
        self.copy.setText('Copied')
        QTimer.singleShot(1600,self.copy,self.reset_copy)

    def reset_copy(self):
        self.copy.setText('Copy number')

class Window(QWidget):
    def __init__(self,testing=False):
        super().__init__()
        self.setObjectName('window');self.setWindowTitle('COOL Downloader')
        self.setWindowIcon(QIcon(str(install/'COOL Downloader.ico')));self.setStyleSheet(style)
        self.resize(944,735);self.setMinimumSize(790,590)
        self.testing=testing
        self.updating=self.installing=self.probing=False
        self.last_error_check=0
        self.update_events=queue.Queue()
        self.token=0;self.session=0;self.login=None;self.state='checking'
        self.current=None;self.live={};self.rows={};self.view=0
        try:
            self.config=json.loads(db.read_text(encoding='utf8')) if db.exists() else {}
        except (OSError,ValueError):
            backup=db.with_name('queue-damaged-'+uuid.uuid4().hex+'.json')
            db.rename(backup)
            self.config={}
            QMessageBox.warning(self,'Queue recovery','The queue could not be read. A backup was saved at '+str(backup))
        self.directory=self.config.get('folder',str(Path.home()/'Downloads'))
        self.limit=self.config.get('limit',3)
        self.jobs=self.config.get('jobs',[])
        for j in self.jobs:
            if j['state'] not in ('Saved','Paused','Failed','Cancelled'):j['state']='Queued'
        layout=box(False,0);self.setLayout(layout)
        header=QFrame();header.setObjectName('header');layout.addWidget(header)
        top=box();top.setContentsMargins(26,15,26,15);header.setLayout(top)
        mark=label('')
        mark.setFixedSize(39,39);mark.setAlignment(Qt.AlignCenter);mark.setPixmap(self.windowIcon().pixmap(QSize(39,39),self.devicePixelRatioF()))
        top.addWidget(mark)
        brand=box(True,5)
        brand.addWidget(label('COOL','color:#254CD8;font-weight:900;font-size:22px;letter-spacing:-0.6px'))
        brand.addWidget(label('Downloader','font-weight:650;font-size:21px;letter-spacing:-0.6px'))
        top.addLayout(brand)
        self.updates=button('Check updates',self.update_check,'retry','plain','Check for updates or repair installed files')
        top.addWidget(self.updates)
        top.addWidget(button('About',lambda:AboutDialog(self).exec(),None,'plain','Version and developer contact'))
        top.addStretch()
        self.account=button('Checking…',self.sign_in,'user','plain')
        top.addWidget(self.account)
        self.folder_button=button('Open folder',lambda:open_dir(self.directory),'folder','','Open folder')
        self.folder_button.setAccessibleName('Open folder')
        top.addWidget(self.folder_button)
        top.addWidget(button('',self.settings,'settings','','Settings'))
        body=box(False,14);body.setContentsMargins(26,20,26,18);layout.addLayout(body,1)
        card=QFrame();card.setObjectName('card');body.addWidget(card)
        form=box(False,14,20);card.setLayout(form)
        form.addWidget(label('New download',strong))
        line=box();form.addLayout(line)
        self.link=QLineEdit();self.link.setPlaceholderText('Paste a YouTube video, Shorts or playlist link')
        self.auto_list=QTimer(self);self.auto_list.setSingleShot(True);self.auto_list.timeout.connect(self.check)
        self.link.addAction(icon('link'),QLineEdit.LeadingPosition);self.link.setClearButtonEnabled(True)
        self.link.returnPressed.connect(self.check);self.link.textChanged.connect(self.changed)
        line.addWidget(self.link,1)
        line.addWidget(button('Paste',self.paste,'paste'))
        self.lookup=button('Check video',self.check,None,'soft');line.addWidget(self.lookup)
        mid=box(True,19);form.addLayout(mid)
        self.preview=label('');self.preview.setFixedSize(208,117);mid.addWidget(self.preview)
        self.art=svg(art,208,117);self.preview.setPixmap(self.art)
        choices=box(False,7);mid.addLayout(choices,1)
        self.title=label('Choose a video to get started','font-size:16px;font-weight:650')
        self.title.setWordWrap(True);self.title.setMaximumHeight(46)
        self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        choices.addWidget(self.title)
        self.hint=label('Check a link to see the available qualities.',muted)
        self.hint.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        choices.addWidget(self.hint);choices.addStretch()
        controls=box(True,6);choices.addLayout(controls)
        self.modes=QButtonGroup(self)
        for idx,(name,symbol) in enumerate([('Video','video'),('Audio','audio')]):
            b=button(name,self.mode,symbol);b.setCheckable(True);self.modes.addButton(b,idx)
            controls.addWidget(b);b.setChecked(idx==0)
        self.quality=QualityBox();self.quality.setMinimumWidth(100);controls.addWidget(self.quality)
        self.quality.setPlaceholderText('Quality');self.quality.setEnabled(False)
        controls.addStretch()
        self.add_btn=button('Download',self.add,'save','primary');self.add_btn.setEnabled(False);controls.addWidget(self.add_btn)
        bottom=box();form.addLayout(bottom)
        bottom.addWidget(label('Save to',muted))
        self.path=label('',muted);self.path.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        bottom.addWidget(self.path,1);self.update_path()
        bottom.addWidget(button('Change',self.browse,None,'plain'))
        tabs=box();body.addLayout(tabs)
        tabs.addWidget(label('Downloads',strong));tabs.addSpacing(5)
        self.tabs=QButtonGroup(self)
        for i,name in enumerate(['Queue','History']):
            b=button(name,lambda i=i:self.switch(i),None,'tab');b.setCheckable(True)
            self.tabs.addButton(b,i);tabs.addWidget(b);b.setChecked(i==0)
        tabs.addStretch()
        self.bulk=button('Pause all',self.bulk_action,'pause','plain');tabs.addWidget(self.bulk)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rows=QWidget();rows.setObjectName('rows');self.stack=box(False,9);rows.setLayout(self.stack)
        self.scroll.setWidget(rows);body.addWidget(self.scroll,1)
        footer=box();body.addLayout(footer)
        self.message=label('Auto-resume is on. Partial downloads are kept after interruptions.',muted)
        self.message.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        footer.addWidget(self.message,1)
        self.count=label('',muted);footer.addWidget(self.count)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick)
        self.probe_timer=QTimer(self);self.probe_timer.setSingleShot(True);self.probe_timer.timeout.connect(self.verify)
        self.rebuild()
        if not testing:
            self.timer.start(200);self.verify()
            QTimer.singleShot(4500,lambda:self.update_check('daily'))
            self.daily=QTimer(self);self.daily.timeout.connect(lambda:self.update_check('daily'));self.daily.start(3600000)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'folder_button'):
            self.folder_button.setText('' if event.size().width()<895 else 'Open folder')

    def update_check(self,mode='manual'):
        if self.updating:
            if mode=='manual':self.message.setText('An update check is already running.')
            return
        now=time.time()
        if mode in ('daily','error'):
            wait=86400 if mode=='daily' else 1800
            if 0<=now-self.config.get('last_check',0)<wait and mode=='daily':return
            if mode=='error' and now-self.last_error_check<wait:return
            if mode=='error':self.last_error_check=now
        self.updating=True
        self.manual=mode in ('manual','repair')
        self.updates.setText('Checking…')
        if self.manual:self.message.setText('Checking GitHub, yt-dlp and EJS…' if mode=='manual' else 'Verifying installed files…')
        self.update_worker('checked',maint.scan,mode=='repair')
    def update_worker(self,kind,fn,*args):
        def work():
            try:self.update_events.put((kind,fn(*args)))
            except Exception as e:self.update_events.put(('failed',str(e)[:270]))
        async_call(work)
    def update_idle(self):
        self.updating=False;self.installing=False
        self.updates.setText('Check updates')
    def show_results(self,plan):
        if not plan['issues']:
            self.config['last_check']=time.time();self.persist()
        available=bool(plan['app'] or plan['wheels'] or plan['native'])
        if not self.manual and not available:
            self.update_idle();return
        if not self.manual and (self.isMinimized() or self.login or QApplication.activeModalWidget()):
            self.update_idle();self.updates.setText('Updates available');return
        box=QMessageBox(self)
        box.setWindowTitle('Updates and repair')
        box.setTextFormat(Qt.PlainText)
        box.setText('Updates or repairs available' if available else 'Check incomplete' if plan['issues'] else 'Repair needed' if plan['faults'] else 'Verified and up to date')
        notes=plan['lines']+plan['issues']
        if plan['faults']:
            notes+=['Missing or changed: '+', '.join(plan['faults']),'Run the latest full installer to restore bundled tools. Your media stays in place.']
        notes+=['', 'Bundled components · newer upstream versions require compatibility testing']+plan['catalog']
        box.setInformativeText(chr(10).join(notes))
        download=box.addButton('Download and stage' if plan['app'] or plan['wheels'] else 'Stage repairs',QMessageBox.AcceptRole) if available else None
        repair=box.addButton('Repair scan',QMessageBox.ActionRole) if not plan['deep'] else None
        later=box.addButton('Close',QMessageBox.RejectRole)
        box.setDefaultButton(later)
        box.exec()
        if download and box.clickedButton()==download:
            self.manual=True;self.updates.setText('Downloading…')
            self.update_worker('ready',maint.prepare,plan)
        elif repair and box.clickedButton()==repair:
            self.update_idle();self.update_check('repair')
        else:
            self.message.setText('Update check finished.' if not plan['issues'] else 'Some checks could not finish. Try again later.')
            self.update_idle()
    def process_update(self):
        if self.update_events.empty():return
        kind,data=self.update_events.get()
        if kind=='failed':
            self.setEnabled(True);self.update_idle();self.message.setText('Maintenance failed. Retry from Check updates.')
            if self.manual or self.isVisible():QMessageBox.warning(self,'Update failed',data)
        elif kind=='checked':self.show_results(data)
        elif kind=='ready':
            self.updates.setText('Ready')
            self.installing=True
            if self.live or self.login or self.probing or not self.lookup.isEnabled() or QApplication.activeModalWidget():
                self.update_events.put((kind,data))
                self.message.setText('Update ready. Waiting for active jobs and account checks to finish.')
                return
            answer=QMessageBox.question(self,'Install verified files','Install the downloaded updates and restart COOL Downloader? Your queue and settings will be kept.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if answer!=QMessageBox.Yes:
                maint.shutil.rmtree(data[0],ignore_errors=True)
                self.update_idle();self.message.setText('Installation cancelled. Staged files removed.');return
            self.persist();self.setEnabled(False);self.updates.setText('Installing…')
            self.update_worker('installed',maint.apply,data)
        elif kind=='installed':
            self.persist()
            self.timer.stop()
            self.server.close()
            subprocess.Popen([str(install/'COOL Downloader.exe')],cwd=install)
            QApplication.quit()

    def update_path(self):
        self.path.setText(self.path.fontMetrics().elidedText(self.directory,Qt.ElideMiddle,490))
        self.path.setToolTip(self.directory)
    def persist(self):
        try:
            root.mkdir(parents=True,exist_ok=True)
            tmp=db.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(folder=self.directory,limit=self.limit,jobs=self.jobs,last_check=self.config.get('last_check',0))),encoding='utf8')
            tmp.replace(db)
        except OSError:
            self.message.setText('Cannot save queue. Check available disk space and permissions.')
    def settings(self):
        n,ok=QInputDialog.getInt(self,'Download settings','Simultaneous downloads',self.limit,1,6)
        if ok:self.limit=n;self.persist()
    def browse(self):
        path=QFileDialog.getExistingDirectory(self,'Save downloads to',self.directory)
        if path:self.directory=str(Path(path));self.update_path();self.persist()
    def verify(self):
        if self.installing or self.probing:return
        self.probing=True
        self.session+=1
        async_call(verify_session,self.session)
    def status(self,state):
        self.state=state
        self.account.setText(dict(yes='Signed in',no='Sign in to YouTube',expired='Sign in again',unknown='Retry check',checking='Checking…')[state])
        self.account.setIcon(icon('check','#078764') if state=='yes' else icon('user'))
        self.account.setStyleSheet('color:#08795A;background:#E8F8F2' if state=='yes' else '')
        self.account.setToolTip('Manage your YouTube session' if state=='yes' else 'YouTube account')
        if state=='expired':
            self.session+=1;self.probe_timer.stop()
            self.message.setText('Sign in again, then retry the affected download.')
        elif not self.testing:self.probe_timer.start(12000 if self.login else 60000 if state=='unknown' else 600000)
    def sign_in(self):
        if self.state=='unknown':self.verify();return
        if self.login:return
        try:
            profile.mkdir(parents=True,exist_ok=True)
            prefs=profile/'user.js'
            if not prefs.exists():prefs.write_text('user_pref("signon.rememberSignons", false);')
            target='https://www.youtube.com/' if self.state=='yes' else 'https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F'
            self.login=subprocess.Popen([str(browser),'-no-remote','-profile',str(profile),target])
            self.status('checking')
            self.message.setText('Finish signing in, then close the Firefox window.')
        except OSError as e:QMessageBox.warning(self,'Sign in',str(e))
    def changed(self):
        self.auto_list.stop()
        playlist=playlist_id(self.link.text())
        self.lookup.setText('Load playlist' if playlist else 'Check video')
        if playlist:self.auto_list.start(550)
        self.token+=1;self.current=None;self.preview.setPixmap(self.art)
        self.title.setText('Check the video to continue' if self.link.text() else 'Choose a video to get started')
        self.title.setToolTip('');self.hint.setText('Check a link to see the available qualities.')
        self.lookup.setEnabled(True);self.mode()
    def paste(self):
        self.link.setText(QApplication.clipboard().text().strip());self.check()
    def check(self):
        if not self.lookup.isEnabled():return
        self.changed();key=video_id(self.link.text())
        self.auto_list.stop()
        playlist=playlist_id(self.link.text())
        if playlist:
            self.title.setText('Loading playlist…')
            self.hint.setText('Fetching the video list. Large playlists may take a moment.')
            self.lookup.setEnabled(False)
            async_call(load_playlist,self.token,playlist)
            return
        if not key:self.title.setText('Enter a YouTube video, Shorts or playlist link.');return
        self.title.setText('Checking video…');self.hint.setText('Fetching title and available formats')
        self.lookup.setEnabled(False)
        async_call(thumbnail,self.token,key);async_call(inspect_video,self.token,key)
    def mode(self):
        self.quality.clear()
        audio=self.modes.checkedId()==1
        if audio:self.quality.addItem('MP3')
        elif self.current:
            self.quality.addItems(list(self.current[2]))
            self.quality.setCurrentIndex(max(0,self.quality.findText('1080p')))
        self.quality.setEnabled(bool(self.current) and not audio)
        self.add_btn.setEnabled(bool(self.current))
        if self.current:self.hint.setText('MP3 audio only' if audio else 'Video with audio')
    def show_playlist(self,title,entries):
        self.title.setText(title);self.title.setToolTip(title)
        self.hint.setText(f'{len(entries)} entries  ·  Click Load playlist to choose videos.')
        dialog=PlaylistDialog(self,title,entries)
        dialog.accepted.connect(lambda:self.add_playlist(dialog.selected(),dialog.quality.currentText()))
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.open()
    def add_playlist(self,entries,q):
        existing={j['key'] for j in self.jobs if j['quality']==q and j['directory']==self.directory
                  and j['state'] not in ('Saved','Cancelled')}
        batch=[]
        for key,name,reason,length in entries:
            if reason or key in existing:continue
            existing.add(key)
            batch.append(dict(id=uuid.uuid4().hex,key=key,name=name,quality=q,fmt=batch_format(q),
                         directory=self.directory,state='Queued',pct=0,attempt=0,info='',error=''))
        skipped=len(entries)-len(batch)
        self.jobs[:0]=batch[::-1]
        self.persist();self.switch(0)
        if batch:self.link.clear();self.link.setFocus()
        self.message.setText(f'Added {len(batch)} to the queue in playlist order.'+(f' Skipped {skipped} duplicates.' if skipped else ''))
    def add(self):
        if not self.current:return
        key,name,choices=self.current;q=self.quality.currentText()
        if any(j['key']==key and j['quality']==q and j['directory']==self.directory and j['state'] not in ('Cancelled','Saved') for j in self.jobs):
            self.message.setText('Already in the queue. Resume or retry the existing download.');self.switch(0);return
        self.jobs.insert(0,dict(id=uuid.uuid4().hex,key=key,name=name,quality=q,fmt='mp3' if q=='MP3' else choices[q],
            directory=self.directory,state='Queued',pct=0,attempt=0,info='',error=''))
        self.persist();self.link.clear();self.link.setFocus();self.switch(0)
        self.message.setText('Added to queue. You can paste another link.')
    def switch(self,i):
        self.view=i;self.tabs.button(i).setChecked(True);self.rebuild()
    def rebuild(self):
        self.rows={}
        while self.stack.count():
            w=self.stack.takeAt(0).widget()
            if w:w.hide();w.deleteLater()
        count=0
        for j in self.jobs:
            history=j['state'] in ('Saved','Cancelled')
            if not history:count+=1
            if history!=bool(self.view):continue
            row=QFrame();row.setObjectName('card');self.stack.addWidget(row)
            h=box(True,12,13);row.setLayout(h)
            badge=label(j['quality'].replace('Best ','Best\n'),'color:#284BC2;background:#EDF2FF;border-radius:10px;font-weight:700;font-size:13px')
            badge.setFixedSize(65,47);badge.setAlignment(Qt.AlignCenter);h.addWidget(badge)
            v=box(False,4);h.addLayout(v,1)
            name=label(j['name'],'font-weight:600');name.setToolTip(j['name'])
            info=label('',muted)
            for x in [name,info]:x.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);v.addWidget(x)
            bar=QProgressBar();bar.setTextVisible(False);bar.setFixedHeight(6);v.addWidget(bar)
            btns=box(True,6);h.addLayout(btns)
            self.rows[j['id']]=[info,bar,btns,None]
            self.render(j)
        self.tabs.button(0).setText(f'Queue  {count}')
        self.tabs.button(1).setText(f'History  {len(self.jobs)-count}')
        if not self.rows:
            empty=QFrame();empty.setObjectName('card');self.stack.addWidget(empty,1)
            v=box(False,4);empty.setLayout(v);v.addStretch()
            pic=label('');pic.setPixmap(icon('list',blue).pixmap(25,25))
            for w in [pic,label('No downloads yet' if not self.view else 'No history yet','font-weight:600;font-size:16px'),
                      label('Your active and waiting downloads will appear here.' if not self.view else 'Completed and cancelled downloads appear here.',muted)]:
                w.setAlignment(Qt.AlignCenter);v.addWidget(w)
            v.addStretch()
        else:self.stack.addStretch()
        self.update_bulk()
    def update_bulk(self):
        running=any(j['state'] in ('Queued','Downloading','Waiting') for j in self.jobs)
        self.bulk.setVisible(bool(self.rows) and (self.view==1 or running or any(j['state']=='Paused' for j in self.jobs)))
        self.bulk.setText('Clear history' if self.view else 'Pause all' if running else 'Resume all')
        self.bulk.setIcon(icon('close' if self.view else 'pause' if running else 'play'))
    def bulk_action(self):
        if self.view:
            if QMessageBox.question(self,'Clear history','Clear history entries? Your files will stay on disk.')==QMessageBox.Yes:
                self.jobs=[j for j in self.jobs if j['state'] not in ('Saved','Cancelled')]
                self.persist();self.rebuild()
            return
        pause=self.bulk.text()=='Pause all'
        for j in self.jobs:
            if pause and j['state'] in ('Queued','Waiting','Downloading'):self.stop(j,'Paused')
            elif not pause and j['state']=='Paused':self.resume(j)
    def render(self,j):
        row=self.rows.get(j['id'])
        if not row:return
        info,bar,buttons,old=row
        state=j['state'];text=state
        if state=='Waiting':text='Retrying in '+str(max(1,int(j['due']-time.time()+1)))+'s  ·  '+j['info']
        elif state=='Downloading':text=j['info'] or 'Connecting…'
        elif state=='Failed':text='Failed  ·  '+j['error']
        elif state=='Saved':text='Saved  ·  '+j['directory']
        elif state=='Paused':text=f"Paused  ·  {j['pct']}%"
        elif state=='Cancelled':text='Cancelled  ·  Partial files kept'
        info.setToolTip(j.get('error') or text)
        info.setText(info.fontMetrics().elidedText(text,Qt.ElideRight,max(300,info.width()-4)))
        bar.setValue(j['pct']);bar.setVisible(state not in ('Saved','Cancelled','Failed'))
        if state==old:return
        row[3]=state
        info.setStyleSheet(muted+(';color:#BB3A35' if state=='Failed' else ';color:#08795A' if state=='Saved' else ''))
        while buttons.count():
            oldbutton=buttons.takeAt(0).widget()
            oldbutton.hide();oldbutton.deleteLater()
        def action(sym,tip,fn):buttons.addWidget(button('',fn,sym,'small',tip))
        if state=='Saved':
            action('folder','Open folder',lambda:open_dir(j['directory']))
            action('play','Play file',lambda:self.play(j))
        elif state in ('Finishing','Stopping','Cancelled'):pass
        else:
            if state in ('Paused','Failed','Waiting'):
                action('play' if state=='Paused' else 'retry','Resume' if state=='Paused' else 'Retry now',lambda:self.resume(j))
            if state in ('Queued','Waiting','Downloading'):action('pause','Pause',lambda:self.stop(j,'Paused'))
            if state=='Failed':action('list','Show details',lambda:QMessageBox.information(self,'Download failed',j['error']))
            action('close','Cancel and keep partial files',lambda:self.stop(j,'Cancelled'))
    def play(self,j):
        p=Path(j.get('file',''))
        if p.is_file() and p.suffix.lower() in ('.mp4','.webm','.mkv','.mp3','.mov','.m4a','.3gp','.opus','.ogg','.aac','.flac'):os.startfile(str(p))
        else:open_dir(j['directory'])
    def transition(self,j,state):
        j['state']=state
        self.persist()
        if state in ('Saved','Cancelled'):self.rebuild()
        else:self.render(j);self.update_bulk()
    def resume(self,j):
        if j['id'] in self.live:return
        j.update(attempt=0,error='',info='')
        self.transition(j,'Queued')
    def stop(self,j,target):
        process=self.live.get(j['id'])
        if process:
            if j['state'] in ('Finishing','Stopping'):return
            process.target=target
            self.transition(j,'Stopping')
            process.kill()
        else:self.transition(j,target)
    def begin(self,j):
        p=QProcess(self);self.live[j['id']]=p
        p.setProcessChannelMode(QProcess.MergedChannels)
        e=QProcessEnvironment.systemEnvironment();e.insert('PATH',env['PATH']);p.setProcessEnvironment(e)
        p.buf='';p.target=None;p.error_text='';p.last='';p.part=0
        p.readyReadStandardOutput.connect(lambda:self.read(j,p))
        p.finished.connect(lambda code,status:self.done(j,p,code))
        p.errorOccurred.connect(lambda err:self.done(j,p,1) if err==QProcess.FailedToStart else None)
        j.update(info='Connecting…',error='')
        self.transition(j,'Downloading')
        p.start(str(python),command(j))
    def read(self,j,p,flush=False):
        p.buf+=bytes(p.readAllStandardOutput()).decode('utf8','replace')
        if flush:p.buf+='\n'
        lines=p.buf.split('\n');p.buf=lines.pop()
        for line in lines:
            line=line.strip()
            if not line:continue
            p.last=line
            if line.startswith('ERROR:'):p.error_text=line[6:].strip()
            elif line.startswith('FILE:'):j['file']=line[5:]
            elif line.startswith(('[Merger]','[ExtractAudio]','[Fixup')):
                if not p.target:self.transition(j,'Finishing')
            elif line.startswith('[download] Destination:'):p.part+=1
            elif line.startswith('[download]'):
                match=re.match(r'^\[download\]\s+([\d.]+)%',line)
                if match:
                    j['pct']=int(float(match[1]))
                    j['info']=('Audio  ·  ' if p.part>1 else '')+' '.join(line[10:].split())
                elif 'Resuming' in line:j['info']='Resuming partial download…'
            elif 'Retrying' in line:j['info']='Reconnecting…'
        self.render(j)
    def done(self,j,p,code):
        if self.live.get(j['id']) is not p:return
        self.read(j,p,True)
        del self.live[j['id']]
        p.deleteLater()
        if p.target:self.transition(j,p.target);return
        if code==0:
            j.update(pct=100,info='',error='')
            self.transition(j,'Saved')
            self.message.setText('Saved. Open History to play your file or find its folder.')
            return
        err=re.sub(r'https?://\S+','[URL]',p.error_text or p.last or 'Could not run yt-dlp.')
        if transient(err) or ('HTTP Error 403' in err and j['attempt']<2):
            j['attempt']+=1
            delay=min(60,3*2**min(5,j['attempt']-1))
            if '429' in err:delay=max(120,delay)
            j.update(due=time.time()+delay,info='Connection interrupted',error=err)
            self.transition(j,'Waiting')
        else:
            if needs_login(err):self.status('expired')
            j['error']=readable_error(err)
            self.transition(j,'Failed')
            self.update_check('error')
    def tick(self):
        self.process_update()
        if self.installing and not self.isEnabled():return
        if self.login and self.login.poll() is not None:
            self.login=None;self.verify()
            self.message.setText('Checking your YouTube session…')
            if video_id(self.link.text()) or playlist_id(self.link.text()):self.check()
        while not events.empty():
            kind,token,*args=events.get()
            if kind=='session':
                self.probing=False
                if token==self.session:
                    state=args[0]
                    self.status('expired' if state=='no' and self.state=='yes' else state)
                    if self.message.text()=='Checking your YouTube session…':self.message.setText(self.account.text())
            elif token==self.token:
                if kind=='thumbnail':
                    if args[0] is not None:
                        img=args[0].convert('RGB')
                        pix=QPixmap.fromImage(QImage(img.tobytes(),img.width,img.height,img.width*3,QImage.Format_RGB888).copy())
                        pix.setDevicePixelRatio(2);self.preview.setPixmap(pix)
                else:
                    self.lookup.setEnabled(True)
                    if kind=='playlist':
                        self.show_playlist(*args)
                    elif kind=='found':
                        self.current=args;self.title.setText(args[1]);self.title.setToolTip(args[1]);self.mode()
                    else:
                        err=args[0]
                        self.update_check('error')
                        if needs_login(err):self.status('expired')
                        self.title.setText(readable_error(err)[:105]);self.title.setToolTip(err)
                        self.hint.setText('Click Check video to try again.')
        for j in reversed(self.jobs):
            if j['state']=='Waiting':
                if time.time()>=j['due']:self.transition(j,'Queued')
                else:self.render(j)
            if j['state']=='Queued' and len(self.live)<self.limit and not self.installing:self.begin(j)
        self.count.setText(f'{len(self.live)} of {self.limit} slots in use')
    def closeEvent(self,event):
        if self.installing or (self.updating and self.updates.text()=='Downloading…'):
            event.ignore();self.message.setText('Finish the update prompt before closing.');return
        if any(j['state'] in ('Queued','Downloading','Finishing','Stopping','Waiting') for j in self.jobs):
            self.message.setText('Downloads are active. Pause all before closing to exit.')
            event.ignore();self.showMinimized()
        else:self.persist();event.accept()

def light_theme(app):
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle('Fusion')
    palette=app.palette()
    for role,color in {
        QPalette.Window:'#F4F6FB',QPalette.WindowText:'#1B2842',
        QPalette.Base:'#FFFFFF',QPalette.AlternateBase:'#F4F6FB',
        QPalette.Text:'#1B2842',QPalette.Button:'#FFFFFF',
        QPalette.ButtonText:'#1B2842',QPalette.PlaceholderText:'#61708C',
        QPalette.Highlight:'#DFEAFF',QPalette.HighlightedText:'#163C9C',
    }.items():
        palette.setColor(role,QColor(color))
    app.setPalette(palette)

def main():
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('COOL.Downloader.Desktop')
    app=QApplication(sys.argv);app.setApplicationName('COOL Downloader');app.setApplicationVersion(maint.VERSION);light_theme(app)
    root.mkdir(parents=True,exist_ok=True)
    server=QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    name='VideoSaver-'+os.environ.get('USERNAME','local')
    socket=QLocalSocket();socket.connectToServer(name)
    if socket.waitForConnected(350):return
    if not server.listen(name):return
    w=Window();w.server=server
    def activate():
        conn=server.nextPendingConnection()
        if conn:conn.deleteLater()
        w.showNormal();w.raise_();w.activateWindow()
    server.newConnection.connect(activate)
    area=app.primaryScreen().availableGeometry()
    w.resize(min(944,area.width()-35),min(735,area.height()-48))
    w.show()
    app.exec()
if __name__=='__main__':main()

