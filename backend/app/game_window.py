"""Read pixels from the game window's own client area on the analyser thread."""
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import PureWindowsPath
import time

import cv2
import numpy as np


user=C.WinDLL('user32',use_last_error=True)
gdi=C.WinDLL('gdi32',use_last_error=True)
kernel=C.WinDLL('kernel32',use_last_error=True)
enum_callback=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)

def api(dll,name,result,*args):
    fn=getattr(dll,name)
    fn.restype=result
    fn.argtypes=args
    return fn

enumerate_windows=api(user,'EnumWindows',W.BOOL,enum_callback,W.LPARAM)
client_rect=api(user,'GetClientRect',W.BOOL,W.HWND,C.POINTER(W.RECT))
client_origin=api(user,'ClientToScreen',W.BOOL,W.HWND,C.POINTER(W.POINT))
window_pid=api(user,'GetWindowThreadProcessId',W.DWORD,W.HWND,C.POINTER(W.DWORD))
is_visible=api(user,'IsWindowVisible',W.BOOL,W.HWND)
is_minimized=api(user,'IsIconic',W.BOOL,W.HWND)
is_hung=api(user,'IsHungAppWindow',W.BOOL,W.HWND)
window_title=api(user,'GetWindowTextW',C.c_int,W.HWND,W.LPWSTR,C.c_int)
foreground=api(user,'GetForegroundWindow',W.HWND)
cursor_position=api(user,'GetCursorPos',W.BOOL,C.POINTER(W.POINT))
key_state=api(user,'GetAsyncKeyState',C.c_short,C.c_int)
at_point=api(user,'WindowFromPoint',W.HWND,W.POINT)
ancestor=api(user,'GetAncestor',W.HWND,W.UINT)
print_window=api(user,'PrintWindow',W.BOOL,W.HWND,W.HDC,W.UINT)
open_process=api(kernel,'OpenProcess',W.HANDLE,W.DWORD,W.BOOL,W.DWORD)
image_name=api(kernel,'QueryFullProcessImageNameW',W.BOOL,W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD))
close_handle=api(kernel,'CloseHandle',W.BOOL,W.HANDLE)
make_dc=api(gdi,'CreateCompatibleDC',W.HDC,W.HDC)
free_dc=api(gdi,'DeleteDC',W.BOOL,W.HDC)
select=api(gdi,'SelectObject',W.HANDLE,W.HDC,W.HANDLE)
free_object=api(gdi,'DeleteObject',W.BOOL,W.HANDLE)
flush=api(gdi,'GdiFlush',W.BOOL)

class BitmapHeader(C.Structure):
    _fields_=[('size',W.DWORD),('width',W.LONG),('height',W.LONG),('planes',W.WORD),
              ('bits',W.WORD),('compression',W.DWORD),('bytes',W.DWORD),('xppm',W.LONG),
              ('yppm',W.LONG),('colors',W.DWORD),('important',W.DWORD)]

make_bitmap=api(gdi,'CreateDIBSection',W.HANDLE,W.HDC,C.POINTER(BitmapHeader),W.UINT,
                C.POINTER(C.c_void_p),W.HANDLE,W.DWORD)

def process_id(hwnd):
    pid=W.DWORD()
    window_pid(hwnd,C.byref(pid))
    return pid.value

def executable(pid):
    process=open_process(0x1000,False,pid)
    if not process:return ''
    try:
        name=C.create_unicode_buffer(1024)
        length=W.DWORD(len(name))
        return PureWindowsPath(name.value).name.lower() if image_name(process,0,name,C.byref(length)) else ''
    finally:close_handle(process)

def geometry(hwnd):
    bounds=W.RECT();point=W.POINT()
    if not client_rect(hwnd,C.byref(bounds)) or not client_origin(hwnd,C.byref(point)):
        return None
    if bounds.right<96 or bounds.bottom<96 or bounds.right*bounds.bottom>36000000:
        return None
    return point.x,point.y,bounds.right,bounds.bottom

BROWSERS={'chrome.exe','msedge.exe','firefox.exe','brave.exe','opera.exe','vivaldi.exe','browser.exe','waterfox.exe','librewolf.exe'}

def candidates(panel_hwnd,region=None):
    choices=[];front=foreground();own_pid=os.getpid()
    @enum_callback
    def visit(hwnd,_):
        if hwnd==panel_hwnd or not is_visible(hwnd) or is_minimized(hwnd):return True
        pid=process_id(hwnd)
        if not pid or pid==own_pid:return True
        box=geometry(hwnd)
        if not box:return True
        title=C.create_unicode_buffer(512)
        if not window_title(hwnd,title,len(title)) and not region:return True
        app=executable(pid)
        if app in ('chessanalyzer.exe','chessanalyzer-glass.exe','explorer.exe','codex.exe') or title.value.casefold()=='chessanalyzer':return True
        chess_title=any(word in title.value.casefold() for word in ('chess','шахмат','lichess'))
        if region:
            cx,cy=region.x+region.w//2,region.y+region.h//2
            if not(box[0]<=cx<box[0]+box[2] and box[1]<=cy<box[1]+box[3]):return True
        if chess_title or (app in BROWSERS and hwnd==front) or region:
            choices.append((not chess_title,app not in BROWSERS,hwnd!=front,hwnd,pid))
        return True
    enumerate_windows(visit,0)
    choices.sort(key=lambda item:item[:3])
    return [(item[3],item[4]) for item in choices]


class GameWindow:
    def __init__(self):
        self.target=None
        self.locked=False
        self.discovery_box=None
        self.next_candidate=0
        self.dc=make_dc(None)
        self.bitmap=self.original=self.buffer=None
        self.size=None
        self.last_render=0
        self.button_down=self.board_drag=False

    def reset(self):
        self.target=None
        self.locked=False
        self.discovery_box=None
        self.last_render=0
        self.next_candidate=0

    def release_bitmap(self):
        self.buffer=None
        if self.bitmap:
            select(self.dc,self.original);free_object(self.bitmap)
        self.bitmap=self.size=None

    def close(self):
        self.release_bitmap()
        if self.dc:free_dc(self.dc);self.dc=None

    def bitmap_for(self,width,height):
        if self.size==(width,height):return True
        self.release_bitmap()
        if not self.dc:return False
        info=BitmapHeader(C.sizeof(BitmapHeader),width,-height,1,32)
        bits=C.c_void_p()
        self.bitmap=make_bitmap(self.dc,C.byref(info),0,C.byref(bits),None,0)
        if not self.bitmap:return False
        self.original=select(self.dc,self.bitmap)
        self.buffer=np.ctypeslib.as_array((C.c_uint8*(width*height*4)).from_address(bits.value)).reshape(height,width,4)
        self.size=(width,height)
        return True

    def read(self,rect=None):
        if not self.target:return None
        hwnd,pid=self.target
        if process_id(hwnd)!=pid:
            self.reset()
            return None
        if not is_visible(hwnd) or is_minimized(hwnd) or is_hung(hwnd):return None
        box=geometry(hwnd)
        if not box or (rect is not None and self.discovery_box and box!=self.discovery_box):return None
        x,y,w,h=box
        now=time.monotonic()
        if not self.bitmap_for(w,h):return None
        if now-self.last_render>=.04 or rect is None:
            # PW_CLIENTONLY | PW_RENDERFULLCONTENT. This DC contains one window only,
            # including when another application covers it. Never fall back to the desktop DC.
            # Some GPU surfaces acknowledge a paint without supplying any pixels.
            # Clear the backing store so that cannot replay a previous position.
            self.buffer.fill(0)
            if not print_window(hwnd,self.dc,3):return None
            flush();self.last_render=time.monotonic()
        if rect is None:
            self.discovery_box=box
            return cv2.cvtColor(self.buffer,cv2.COLOR_BGRA2RGB),x,y
        left,top=rect.x-x,rect.y-y
        right,bottom=left+rect.w,top+rect.h
        if left<0 or top<0 or right>w or bottom>h:return None
        return cv2.cvtColor(self.buffer[top:bottom,left:right],cv2.COLOR_BGRA2RGB)

    def screen(self,panel_hwnd,selected=None):
        if selected:self.reset()
        if self.target and process_id(self.target[0])!=self.target[1]:self.reset()
        if not self.locked:
            eligible=candidates(panel_hwnd,selected)
            self.target=eligible[self.next_candidate%len(eligible)] if eligible else None
            self.next_candidate+=1
            self.last_render=0
        image=self.read()
        if image is not None:return image
        return np.zeros((96,96,3),np.uint8),0,0

    def grab(self,rect):
        image=self.read(rect)
        if image is not None:self.locked=True
        return image

    def dragging(self,rect):
        down=key_state(1)<0
        if down and not self.button_down:
            p=W.POINT()
            self.board_drag=bool(self.target and cursor_position(C.byref(p)) and
                rect.x<=p.x<rect.x+rect.w and rect.y<=p.y<rect.y+rect.h and
                ancestor(at_point(p),2)==self.target[0])
        self.button_down=down
        return down and self.board_drag
