"""Local IPC and preferences for the Tauri panel and its analysis worker."""
import atexit
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
PROTECTED = bool(sys.flags.isolated and Path(sys.executable).name.lower() == 'chessanalyzer.exe')
if PROTECTED:
    RELEASE = Path(sys.executable).resolve().parent
    SOURCE = RELEASE / 'app'
else:
    SNAPSHOT=Path(os.environ['CHESS_GLASS_RELEASE']).resolve()
    SOURCE,RELEASE=SNAPSHOT/'source',SNAPSHOT/'ChessAnalyzer'
    sys.path.insert(0,str(SOURCE))
from core.config import THEMES
from panel_hints import PanelConfig as Config, register_styles
register_styles()
KEYS=('move_mode maia_model maia_elo move_time arrows show_opponent live_analysis premoves '
      'premove_recaptures show_badges show_move_quality show_ranks animate show_reply hint_style arrow_color '
      'second_color third_color reply_color opponent_arrow_color arrow_alpha hint_theme '
      'premove_color premove_recapture_color premove_forced_color '
      'show_in_capture show_taskbar_icon panel_topmost language').split()
DEFAULT_PROFILE=Path(os.environ['LOCALAPPDATA'])/'ChessAnalyzerGlass'
PROFILE=DEFAULT_PROFILE if PROTECTED else Path(os.environ.get('CHESS_GLASS_PROFILE_DIR',DEFAULT_PROFILE))
PREFS=PROFILE/'panel.json'
def rgb_hex(rgb):return '#'+''.join(f'{int(v):02x}' for v in rgb)
def valid_palette(pair):
    return isinstance(pair,list) and len(pair)==2 and all(
        isinstance(c,str) and re.fullmatch(r'#[a-fA-F0-9]{6}',c) for c in pair)

def same_palette(a,b):
    if not a or not b:return False
    return all(abs(int(x[i:i+2],16)-int(y[i:i+2],16))<=5
               for x,y in zip(a,b) for i in (1,3,5))

def checked(raw):
    cfg=Config()
    for k in KEYS:
        default=getattr(cfg,k);v=raw.get(k)
        if type(v) is type(default) or type(default) is float and type(v) is int:setattr(cfg,k,v)
    cfg.sanitize()
    return {k:getattr(cfg,k) for k in KEYS}
class Service:
    def __init__(self):
        self.lock=threading.RLock();self.live=None
        cfg=Config.load()
        self.base={k:getattr(cfg,k) for k in KEYS}
        self.base['language']='en'
        try:self.saved=json.loads(PREFS.read_text(encoding='utf8'))
        except (ValueError,OSError):self.saved={}
        if not isinstance(self.saved,dict):self.saved={}
        self.preferences=checked({**self.base,**{k:self.saved[k] for k in KEYS if k in self.saved}})
        self.auto=self.saved.get('auto',True) is True
        self.tone='light' if self.saved.get('tone')=='light' else 'dark'
        self.internal_hints=self.saved.get('internal_hints') is True
        self.board_active=False
        pair=self.saved.get('board_palette')
        self.board_palette=pair if valid_palette(pair) else None
        atexit.register(self.close)
    def store(self):
        PREFS.parent.mkdir(parents=True,exist_ok=True)
        tmp=PREFS.with_suffix('.'+str(os.getpid())+'.tmp')
        tmp.write_text(json.dumps(self.saved,ensure_ascii=False),encoding='utf8')
        tmp.replace(PREFS)
    def close(self):
        with self.lock:
            if self.live:
                try:self.live.stdin.close();self.live.wait(timeout=5)
                except (OSError,subprocess.TimeoutExpired):self.live.kill();self.live.wait()
                self.live=None
    def talk(self, r):
        self.live.stdin.write(json.dumps(r)+'\n');self.live.stdin.flush()
        line=self.live.stdout.readline()
        if not line:raise RuntimeError('Модуль Windows завершил работу')
        out=json.loads(line)
        if 'error' in out:raise RuntimeError(out['error'])
        if out.get('activation') is not None:
            self.close()
            return out
        pair=out.get('palette')
        if valid_palette(pair):
            # Never replace a measured colour with the previous theme. Keep
            # memory fresh even in manual mode; only disk writes use hysteresis.
            self.board_palette=pair
            if self.auto and not same_palette(self.saved.get('board_palette'),pair):
                self.saved['board_palette']=pair
                self.store()
        return out
    def dispatch(self,r):
        with self.lock:
            op=r['op']
            if op=='initial':
                from activation_gate import required
                return dict(**self.preferences,auto=self.auto,tone=self.tone,board_palette=self.board_palette,
                            internalHints=self.internal_hints,activation=required(r.get('showActivation') is True))
            if op=='activation_status':
                from activation_gate import required
                return required(True)
            if op=='activate':
                from activation_gate import submit
                if not isinstance(r.get('key'),str) or len(r['key'])>4096:raise ValueError('Invalid license key')
                return submit(r['key'])
            if op=='appearance':
                self.auto=r['auto'] is True;self.tone='light' if r['tone']=='light' else 'dark'
                self.saved.update(auto=self.auto,tone=self.tone);self.store()
                if self.live and self.live.poll() is None:self.talk(dict(op='palette',enabled=self.auto))
                return True
            if op=='pref':
                changes={k:v for k,v in r['changes'].items() if k in KEYS}
                self.preferences=checked({**self.preferences,**changes})
                self.saved.update({k:self.preferences[k] for k in changes});self.store()
                if self.live and self.live.poll() is None:self.talk(dict(op='config',prefs=self.preferences))
                return True
            if op=='board':
                self.board_active=r.get('active') is True
                internal=self.board_active or r.get('internal') is True
                if self.internal_hints!=internal:
                    self.internal_hints=internal;self.saved['internal_hints']=internal;self.store()
                if self.live and self.live.poll() is None:
                    self.talk(dict(op='board',active=self.board_active,internal=internal,hwnd=r.get('hwnd',0)))
                return True
            if op=='start':
                if not self.live or self.live.poll() is not None:
                    args=[sys.executable,'--panel-live'] if PROTECTED else [sys.executable,'-u',str(ROOT/'desktop/live.py')]
                    self.live=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf-8',creationflags=subprocess.CREATE_NO_WINDOW)
                    return self.talk(dict(op='start',prefs=self.preferences,enabled=self.auto,
                                          internal=self.internal_hints,active=self.board_active,hwnd=r.get('hwnd',0)))
                return self.talk(dict(op='poll'))
            if not self.live or self.live.poll() is not None:raise RuntimeError('Распознавание остановлено')
            if op not in ('action','poll','stop'):raise ValueError('Неизвестная команда')
            out=self.talk(r)
            if op=='stop':self.close()
            return out
def protocol():
    service=Service()
    for line in sys.stdin:
        try:out={'ok':service.dispatch(json.loads(line))}
        except Exception as e:out={'error':str(e)}
        print(json.dumps(out,ensure_ascii=True),flush=True)
if __name__=='__main__':protocol()
