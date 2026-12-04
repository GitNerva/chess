"""IPC for the Tauri panel's local analysis session."""
import json, os, queue, sys, threading, time
from service import SOURCE, RELEASE, PROFILE, PROTECTED, checked, rgb_hex
os.environ['CHESS_ANALYZER_HOME']=str(RELEASE)
from win import dpi
dpi.enable()
if PROTECTED:
    from _bootstrap import configure_native_threads
else:
    from main import configure_native_threads
configure_native_threads()
from analysis_session import AnalysisSession, ActivationRequired
from activation_gate import view as activation_view
from panel_hints import PanelConfig as Config, install_geometry
install_geometry()

def run():
    # Keep the preview's preferences separate from the bot build.
    path=PROFILE/'runtime-config.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    existing=Config.load()
    Config.path=staticmethod(lambda:path)
    if not path.exists():existing.save()
    app=AnalysisSession(Config.load(), SOURCE, RELEASE)
    commands=queue.Queue()
    def read_input():
        for line in sys.stdin: commands.put(json.loads(line))
        commands.put({'op':'stop'})
    threading.Thread(target=read_input,daemon=True).start()
    def snapshot():
        r=app.analyzer.rect
        # The semantic board samples the capture already used by recognition.
        # Keep the detected colour cache current in manual mode too. The UI
        # applies it only in Auto, so switching back can use today's frame.
        palette=app.panel_board.sample_palette(app)
        return dict(**app.snapshot(), rect=bool(r), palette=palette)
    def handle(r):
        if app.activation is not None:return dict(activation=app.activation)
        op=r['op']
        if op in ('start','palette'):app.panel_board.refresh_palette()
        if op in ('start','config'):
            app.configure(checked(r['prefs']))
        if op in ('start','board'):
            app.route_board(r.get('internal') is True, r.get('active') is True, int(r.get('hwnd',0)))
        if op=='action':
            app.action(r.get('name'))
        board=None
        if op=='poll' and app.panel_board.active and r.get('board') is True:
            import cv2, tkinter
            try:
                board=app.panel_board.picture(app,r.get('havePieces'),r.get('haveHint'),r.get('haveSurface'))
            except (OSError, ValueError, cv2.error, tkinter.TclError):
                board={'state':'unavailable','hintKey':None}
        out=snapshot()
        if board is not None:out['board']=board
        return out
    def pump():
        while not commands.empty():
            req=commands.get_nowait()
            if req['op']=='stop':
                print('{}',flush=True); app.root.quit();return
            try:out=handle(req)
            except Exception as e:out={'error':str(e)}
            print(json.dumps(out,ensure_ascii=True,default=str),flush=True)
        app.root.after(35,pump)
    app.root.after(0,pump);app.run()
def entrypoint():
    try:run()
    except ActivationRequired as e:print(json.dumps({'activation':activation_view(e.status)}),flush=True)
    except Exception as e:print(json.dumps({'error':str(e)}),flush=True)

if __name__=='__main__':entrypoint()
