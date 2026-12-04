"""Original move-quality PNG assets shared by panel, native Canvas and SVG."""
import base64
from collections import OrderedDict
from functools import lru_cache
import math
from pathlib import Path

KINDS = ('book','brilliant','great','best','excellent','good',
         'inaccuracy','mistake','blunder','forced')
ASSETS = Path(__file__).resolve().parent / 'quality_assets'


@lru_cache(maxsize=16)
def _original_png(kind):
    if kind not in KINDS:
        return b''
    try:
        data = (ASSETS / (kind+'.png')).read_bytes()
        return data if data.startswith(b'\x89PNG\r\n\x1a\n') else b''
    except OSError:
        return b''


@lru_cache(maxsize=16)
def quality_icon(kind):
    """Original canonical PNG data URI, with no GUI or image-library dependency."""
    data = _original_png(kind)
    return 'data:image/png;base64,'+base64.b64encode(data).decode('ascii') if data else ''


@lru_cache(maxsize=192)
def icon_png(kind, size):
    """Scale the original with premultiplied alpha; cv2 is already in the runtime."""
    data = _original_png(kind)
    if not data:
        return b''
    import cv2
    import numpy as np
    side = max(1,min(512,int(size)))
    image = cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_UNCHANGED)
    if image is None or image.ndim!=3 or image.shape[2]!=4:
        return b''
    if image.shape[:2] == (side,side):
        return data
    source = image.astype(np.float32)
    alpha = source[:,:,3:4]/255
    premultiplied = np.concatenate((source[:,:,:3]*alpha,alpha),axis=2)
    small = cv2.resize(premultiplied,(side,side),interpolation=cv2.INTER_AREA)
    a = np.clip(small[:,:,3:4],0,1)
    rgb = np.zeros_like(small[:,:,:3])
    np.divide(small[:,:,:3],a,out=rgb,where=a>0)
    rgba = np.clip(np.rint(np.concatenate((rgb,a*255),axis=2)),0,255).astype(np.uint8)
    ok,png = cv2.imencode('.png',rgba)
    return png.tobytes() if ok else b''


def _photo(canvas,kind,side):
    cache = getattr(canvas,'_quality_photo_cache',None)
    if cache is None:
        cache = canvas._quality_photo_cache = OrderedDict()
    key = kind,side
    if key not in cache:
        import tkinter as tk
        data = icon_png(kind,side)
        if not data:
            return None
        cache[key] = tk.PhotoImage(master=canvas,data=base64.b64encode(data),format='png')
        if len(cache)>96:
            cache.popitem(last=False)
    cache.move_to_end(key)
    return cache[key]


@lru_cache(maxsize=96)
def _native_pixels(kind, side, opacity):
    import cv2
    import numpy as np
    data = icon_png(kind, side)
    if not data:
        return None
    pixels = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    alpha = pixels[:, :, 3:4].astype(np.float32) * (opacity / 255)
    pixels[:, :, :3] = np.rint(pixels[:, :, :3] * (alpha / 255))
    pixels[:, :, 3:4] = np.rint(alpha)
    return pixels


class NativeQualityIcons:
    """Small click-through Windows surfaces with per-pixel alpha, one per hint."""
    def __init__(self):
        self.placements = []
        self.windows = []
        self.keys = []

    def present(self, overlay, placements):
        from win import winapi
        import tkinter as tk
        for i in range(len(placements), len(self.keys)):
            if self.keys[i] is not None:
                winapi.hide_sprite(self.windows[i][1])
                self.keys[i] = None
        if not placements:
            return
        opacity = round(float(overlay.win.attributes('-alpha')) * 255)
        for i, (kind, left, top, side) in enumerate(placements):
            x, y = overlay.rect.x + left, overlay.rect.y + top
            key = kind, x, y, side, opacity, overlay.cfg.show_in_capture
            if i == len(self.windows):
                win = tk.Toplevel(overlay.root)
                win.withdraw()
                win.overrideredirect(True)
                hwnd = winapi.root_hwnd(win)
                winapi.make_click_through(hwnd)
                self.windows.append((win, hwnd))
                self.keys.append(None)
            if self.keys[i] == key:
                continue
            hwnd = self.windows[i][1]
            pixels = _native_pixels(kind, side, opacity)
            if pixels is None:
                winapi.hide_sprite(hwnd)
            else:
                winapi.set_capture_visible(hwnd, overlay.cfg.show_in_capture)
                winapi.show_alpha_sprite(hwnd, x, y, pixels)
            self.keys[i] = key

    def raise_visible(self):
        from win import winapi
        for (_, hwnd), key in zip(self.windows, self.keys):
            if key is not None:
                winapi.raise_overlay(hwnd)


def quality_key(config):
    if not getattr(config,'show_move_quality',False):
        return False, ()
    marks={}
    values=getattr(config,'move_quality_marks',()) or ()
    if not isinstance(values,(tuple,list)):
        return True,()
    for item in values:
        if isinstance(item,(tuple,list)) and len(item)==3:
            rank,square,kind=item
            if (type(rank) is int and 0<=rank<3 and type(square) is int and 0<=square<64
                    and isinstance(kind,str) and kind in KINDS and rank not in marks):
                marks[rank]=(rank,square,kind)
    return True,tuple(marks[rank] for rank in sorted(marks))


def _intersects(a,b,gap=1):
    return a[0]<b[2]+gap and a[2]>b[0]-gap and a[1]<b[3]+gap and a[3]>b[1]-gap


def draw_quality_marks(canvas,arrow,size,config,tag,progress=1):
    """Draw by arrow tips and return conservative bounds for recognition masking."""
    canvas._quality_active_photos=[]
    native = getattr(canvas, '_quality_layers', None)
    if native is not None:
        native.placements.clear()
    enabled,marks=quality_key(config)
    if not enabled or not marks or arrow is None or size<=0 or progress<.999:
        return []
    from core.arrows import square_center
    ghost=getattr(config,'hint_style','arrow')=='ghost'
    count=1 if ghost else max(1,min(3,int(getattr(config,'arrows',1))))
    visible={0:arrow.to_sq} if ghost else {rank:t for _,t,rank in arrow.all_hints(count,bool(getattr(config,'show_reply',False))) if rank<count}
    occupied=[canvas.bbox(item) for item in canvas.find_withtag(tag+':badge')]
    occupied=[box for box in occupied if box]
    boxes=[]
    cell=size/8
    radius=min(16,max(6,cell*.17))
    # Screen coordinates: keep the icon above the piece for either orientation.
    # When the score occupies the top-right corner, try the other top corner.
    offsets=((.34,-.34),(-.34,-.34),(0,-.34),(.67,-.25),(-.67,-.25),
             (.25,-.67),(-.25,-.67),(.68,-.68),(-.68,-.68))
    for rank,square,kind in marks:
        if visible.get(rank)!=square:
            continue
        tx,ty=square_center(square,size,arrow.white_bottom)
        candidates=[]
        for dx,dy in offsets:
            cx=min(size-radius-1,max(radius+1,tx+dx*cell))
            cy=min(size-radius-1,max(radius+1,ty+dy*cell))
            box=(cx-radius,cy-radius,cx+radius,cy+radius)
            if not any(_intersects(box,old) for old in occupied+boxes):
                candidates.append((cx,cy,box));break
        if not candidates:
            # Dense promotion stacks can fill the destination. Search the nearest
            # free neighbouring patch; never paint over score/rank pills.
            for dy in (-1,0,1):
                for dx in (-1,0,1):
                    cx=min(size-radius-1,max(radius+1,tx+dx*cell))
                    cy=min(size-radius-1,max(radius+1,ty+dy*cell))
                    box=(cx-radius,cy-radius,cx+radius,cy+radius)
                    if not any(_intersects(box,old) for old in occupied+boxes):
                        candidates.append((cx,cy,box))
        if not candidates:
            continue
        cx,cy,box=min(candidates,key=lambda p:(p[0]-tx)**2+(p[1]-ty)**2)
        side=max(1,round(radius*2))
        if native is not None:
            native.placements.append((kind, round(cx-side/2), round(cy-side/2), side))
            boxes.append(box)
            continue
        photo=_photo(canvas,kind,side)
        if photo is None:
            continue
        canvas.create_image(cx-side/2,cy-side/2,image=photo,anchor='nw',
                            tags=(tag,tag+':quality',tag+':quality:'+kind))
        canvas._quality_active_photos.append(photo)
        boxes.append(box)
    return boxes


def extend_quality_mask(mask,boxes,size):
    if mask is None or not boxes:
        return mask
    import cv2
    grow=max(3,math.ceil(size/192*2))
    for x,y,r,b in boxes:
        cv2.rectangle(mask,(max(0,math.floor(x)-grow),max(0,math.floor(y)-grow)),
                      (min(mask.shape[1]-1,math.ceil(r)+grow),min(mask.shape[0]-1,math.ceil(b)+grow)),1,-1)
    return mask
