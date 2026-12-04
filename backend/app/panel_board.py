"""Publish confirmed chess state and cached artwork, never screen pictures."""
import base64
import ctypes
from ctypes import wintypes
import hashlib
import threading
import time
import tkinter as tk
from xml.etree import ElementTree as ET

import cv2
import numpy as np
from core.board import SYMBOLS, screen_to_square
from game_window import GameWindow
from win.overlay import hint_signature, _labels
from panel_hints import premove_colors_key
from hint_quality import quality_key


class BoardSource:
    def __init__(self, overlay, panel):
        self.overlay = overlay
        self.panel = panel
        self.game = GameWindow()

    def screen(self):
        selected = getattr(self.panel, 'selection_request', None)
        self.panel.selection_request = None
        if selected == 'find':
            self.game.reset()
            selected = None
        return self.game.screen(self.panel.hwnd, selected)

    def grab(self, rect):
        image = self.game.grab(rect)
        self.panel.observe_frame(rect, image, window=True)
        if image is not None:
            with self.overlay.capture_lock:
                captures = self.overlay.board_captures
                captures.pop(rect, None)
                captures[rect] = image
                if len(captures) > 2:del captures[next(iter(captures))]
        return image

    def dragging(self, rect):
        return self.game.dragging(rect)

    def close(self):
        self.panel.observe_frame(None, None)
        self.game.close()


def encoded(mime, data):
    return 'data:' + mime + ';base64,' + base64.b64encode(data).decode('ascii')


def overlay_svg(canvas, arrow, config, pieceset, size):
    # Use the same Tk drawing calls and label metrics as the external overlay.
    from win.overlay import render
    render(canvas, arrow, size, config, False, pieceset=pieceset)
    return canvas_svg(canvas, size)


def canvas_svg(canvas, size):
    """Serialize the real Canvas primitives, including shared quality icons."""
    svg = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', viewBox=f'0 0 {size} {size}')
    for item in canvas.find_all():
        kind = canvas.type(item)
        coords = canvas.coords(item)
        option = lambda name: canvas.itemcget(item, name)
        if kind == 'image':
            image = option('image')
            raw = canvas.tk.call(image, 'data', '-format', 'png')
            ET.SubElement(svg, 'image', x=str(coords[0]), y=str(coords[1]),
                          width=str(canvas.tk.call('image', 'width', image)),
                          height=str(canvas.tk.call('image', 'height', image)),
                          href=encoded('image/png', raw if isinstance(raw, bytes) else base64.b64decode(raw)))
        elif kind == 'text':
            font = option('font')
            ascent = canvas.tk.getint(canvas.tk.call('font', 'metrics', font, '-ascent'))
            size_value = int(canvas.tk.call('font', 'actual', font, '-size'))
            px = canvas.winfo_pixels(f'{size_value}p') if size_value > 0 else -size_value
            ET.SubElement(svg, 'text', x=str(coords[0]), y=str(coords[1]+ascent),
                          fill=option('fill'), attrib={'text-anchor':'middle', 'font-family':'Segoe UI, sans-serif',
                          'font-size':str(px), 'font-weight':str(canvas.tk.call('font', 'actual', font, '-weight'))}).text = option('text')
        else:
            if kind in ('polygon', 'line'):
                node = ET.SubElement(svg, 'polyline' if kind == 'line' else 'polygon',
                                     points=' '.join(f'{x:g},{y:g}' for x,y in zip(coords[::2],coords[1::2])))
            elif kind in ('oval', 'rectangle'):
                x,y,r,b = coords
                node = (ET.SubElement(svg, 'ellipse', cx=str((x+r)/2), cy=str((y+b)/2), rx=str((r-x)/2), ry=str((b-y)/2))
                        if kind=='oval' else ET.SubElement(svg, 'rect', x=str(x), y=str(y), width=str(r-x), height=str(b-y)))
            else:
                continue
            node.set('fill', 'none' if kind=='line' else option('fill') or 'none')
            node.set('stroke', (option('fill') if kind=='line' else option('outline')) or 'none')
            node.set('stroke-width', option('width'))
            if kind=='line':
                node.set('stroke-linejoin','round')
                node.set('stroke-linecap','round')
                if option('dash'):
                    node.set('stroke-dasharray',option('dash'))
    return encoded('image/svg+xml', ET.tostring(svg, encoding='utf-8'))


class PanelBoard:
    size = 416
    fresh_seconds = 1.25
    sample_seconds = .25
    style_seconds = 1.5

    def __init__(self, root):
        self.active = False
        self.hwnd = 0
        self.canvas = tk.Canvas(root)
        self.hint_key = self.hint = self._hint_signature = None
        self._lock = threading.Lock()
        self._frame = self._frame_rect = None
        self._frame_time = 0.0
        self._covered = False
        self._window_source = False
        self._sample_time = -float('inf')
        self._style_time = -float('inf')
        self._palette_time = -float('inf')
        self._palette_valid = False
        self._sample_key = None
        self._quality = 0.0
        self.palette = None
        self.selected_set = None
        self._art_valid = False
        self._templates = {}
        self._assets = {}
        self._pieces_key = None
        self._pieces = None
        self._surface_key = self._tiles = self._surface_sample_key = None
        self.last_position = None
        self.state = 'finding'

    def observe_frame(self, rect, frame, covered=False, window=False):
        """Called by the existing capture source; retains its RGB buffer only."""
        with self._lock:
            self._frame_rect, self._frame = rect, frame
            self._frame_time = time.monotonic() if frame is not None else 0.0
            self._covered = covered
            self._window_source = window
            if frame is None:
                self._sample_time = -float('inf')
                self._sample_key = None
                self._quality = 0.0
                self._palette_time = -float('inf')
                self._palette_valid = False

    def _input(self, app):
        rect = app.analyzer.rect
        with self._lock:
            frame, captured, stamp, covered, window_source = self._frame, self._frame_rect, self._frame_time, self._covered, self._window_source
        if not window_source and rect is not None and self.covers(rect):
            return 'covered', None
        if covered:
            return 'covered', None
        if rect is None or frame is None or captured != rect or time.monotonic()-stamp > self.fresh_seconds:
            return 'finding', None
        return 'ready', frame

    def is_current(self, app, visual=True):
        state, frame = self._input(app)
        analyzer = app.analyzer
        tracker = analyzer.tracker
        return bool(state == 'ready' and tracker.board is not None and tracker.white_bottom is not None
                    and not getattr(analyzer, '_suppress', False)
                    and not getattr(analyzer, 'not_board', 0)
                    and not getattr(analyzer, 'uncertain_runs', 0)
                    and getattr(analyzer, '_capture_failed_since', None) is None
                    and getattr(analyzer, 'done_sig', None) is not None
                    and (not visual or self._sample_key is None or (self._quality >= .70 and self._art_valid)))

    def sample_palette(self, app):
        state, frame = self._input(app)
        # Board colours do not depend on turn/placement confidence or engine
        # progress. A website theme change itself can temporarily unset those.
        if state != 'ready':
            return None
        now = time.monotonic()
        if now-self._palette_time >= .35:
            self._palette_time = now
            _, _, _, palette, quality = self._background(self._sample(frame))
            self._palette_valid = quality >= .70
            if quality >= .70:
                self.palette = palette
        return self.palette if self._palette_valid else None

    def refresh_palette(self):
        self._palette_time = -float('inf')

    @staticmethod
    def _sample(frame, side=12):
        """Read ~9K existing pixels by indexing; no resize, copy or image hash."""
        h, w = frame.shape[:2]
        if h < 16 or w < 16 or frame.ndim != 3 or frame.shape[2] != 3:
            raise ValueError('Invalid board RGB frame')
        fraction = (np.arange(side)+.5)/side
        rows = np.minimum(h-1, ((np.arange(8)[:, None]+fraction)*h/8).astype(int))
        cols = np.minimum(w-1, ((np.arange(8)[:, None]+fraction)*w/8).astype(int))
        return frame[rows[:, None, :, None], cols[None, :, None, :]].reshape(64, side, side, 3)

    @staticmethod
    def _background(cells):
        side = cells.shape[1]
        ring = np.zeros((side, side), bool)
        ring[0] = ring[-1] = True
        ring[:, 0] = ring[:, -1] = True
        bg = np.median(cells[:, ring], axis=1)
        parity = (np.arange(64)//8+np.arange(64)%8)%2
        colors = np.stack([np.median(bg[parity == p], axis=0) for p in (0, 1)])
        distance = np.abs(bg-colors[parity]).sum(axis=1)
        quality = float(np.mean(distance < 45))
        if np.abs(colors[0]-colors[1]).sum() < 29:
            quality = 0.0
        for p in (0, 1):
            matched = ((parity == p) & (distance < 45)).reshape(8, 8)
            if not matched.any(axis=0).all() or not matched.any(axis=1).all():
                quality *= .72
        palette = ['#'+''.join(f'{int(round(v)):02x}' for v in color) for color in colors]
        return bg, parity, colors, palette, quality

    @staticmethod
    def _symbols(board, white_bottom):
        return [board.piece_at(screen_to_square(i//8, i%8, white_bottom)) for i in range(64)]

    def _template(self, pieceset, side):
        images = []
        for symbol in SYMBOLS:
            image = pieceset.images[symbol]
            h, w = image.shape[:2]
            rows = np.minimum(h-1, ((np.arange(side)+.5)*h/side).astype(int))
            cols = np.minimum(w-1, ((np.arange(side)+.5)*w/side).astype(int))
            images.append(image[rows[:, None], cols[None, :]])
        sampled = np.stack(images)
        token = hashlib.blake2s(sampled.tobytes(), digest_size=12).hexdigest()
        key = (id(pieceset), token)
        if key not in self._templates:
            rgba = sampled.astype(np.float32)
            alpha = rgba[..., 3:4]/255.0
            self._templates[key] = (rgba[..., :3]*alpha, alpha)
            if len(self._templates) > 160:
                self._templates.pop(next(iter(self._templates)))
        return key, self._templates[key]

    def _choose_art(self, analyzer, cells, bg, symbols):
        occupied = [i for i, piece in enumerate(symbols) if piece is not None]
        if not occupied:
            return None
        indices = [SYMBOLS.index(symbols[i].symbol()) for i in occupied]
        actual = cells[occupied].astype(np.float32)
        background = bg[occupied, None, None, :]
        candidates = []
        for pieceset in (self.selected_set, analyzer.hint_pieceset, analyzer.pieceset, *getattr(analyzer, 'sets', ())):
            if pieceset is not None and all(pieceset is not item for item in candidates):
                candidates.append(pieceset)
        best, best_score, best_key = None, float('inf'), None
        for pieceset in candidates:
            key, (premultiplied, alpha) = self._template(pieceset, cells.shape[1])
            expected = premultiplied[indices]+background*(1-alpha[indices])
            error = np.abs(actual-expected).mean(axis=(1, 2, 3))
            score = float(np.mean(np.minimum(error, 64)))
            if score < best_score:
                best, best_score, best_key = pieceset, score, key
            if score < 4.0:
                break
        # Unrecognised art must not be advertised as a confirmed visual board.
        return (best, best_key) if best is not None and best_score < 28 else None

    def _piece_assets(self, pieceset, key):
        if key not in self._assets:
            digest = hashlib.blake2s(digest_size=16)
            result = {}
            for symbol in SYMBOLS:
                rgba = pieceset.images[symbol]
                if rgba.ndim != 3 or rgba.shape[2] != 4:
                    raise ValueError('Piece artwork must be actual RGBA')
                digest.update(symbol.encode()+str(rgba.shape).encode()+rgba.tobytes())
                ok, png = cv2.imencode('.png', cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA),
                                        [cv2.IMWRITE_PNG_COMPRESSION, 3])
                if not ok:
                    raise ValueError('Could not encode piece artwork')
                result[symbol] = encoded('image/png', png)
            self._assets[key] = (digest.hexdigest(), result)
            if len(self._assets) > 4:
                self._assets.pop(next(iter(self._assets)))
        self._pieces_key, self._pieces = self._assets[key]

    def _surfaces(self, frame, cells, bg, parity, colors, symbols):
        quiet = []
        for p in (0, 1):
            indices = [i for i, piece in enumerate(symbols) if piece is None and parity[i] == p
                       and 0 < i//8 < 7 and 0 < i%8 < 7 and np.abs(bg[i]-colors[p]).sum() < 24]
            if len(indices) < 3:
                self._surface_key = self._tiles = self._surface_sample_key = None
                return
            quiet.append(indices[:8])
        samples = [np.median(cells[indices].astype(np.float32), axis=0) for indices in quiet]
        variation = [float(np.abs(sample-colors[p]).mean()) for p, sample in enumerate(samples)]
        if max(variation) < 3.0:
            self._surface_key = self._tiles = self._surface_sample_key = None
            return
        # Quantisation avoids re-encoding from sub-pixel/antialiasing noise.
        sample_key = hashlib.blake2s(np.rint(np.stack(samples)/4).astype(np.uint8).tobytes(), digest_size=12).hexdigest()
        if sample_key == self._surface_sample_key:
            return
        height, width = frame.shape[:2]
        side = min(96, height//8, width//8)
        tiles, payloads = [], []
        for indices in quiet:
            layers = []
            for index in indices:
                y0, x0 = int(index//8*height/8), int(index%8*width/8)
                crop = frame[y0:int((index//8+1)*height/8), x0:int((index%8+1)*width/8)]
                rows = np.minimum(crop.shape[0]-1, ((np.arange(side)+.5)*crop.shape[0]/side).astype(int))
                cols = np.minimum(crop.shape[1]-1, ((np.arange(side)+.5)*crop.shape[1]/side).astype(int))
                layers.append(crop[rows[:, None], cols[None, :]])
            tile = np.median(np.stack(layers), axis=0).astype(np.uint8)
            ok, data = cv2.imencode('.png', cv2.cvtColor(tile, cv2.COLOR_RGB2BGR))
            if not ok:
                raise ValueError('Could not encode board surface')
            payloads.append(data.tobytes())
            tiles.append(encoded('image/png', data))
        self._surface_key = hashlib.blake2s(b''.join(payloads), digest_size=16).hexdigest()
        self._surface_sample_key, self._tiles = sample_key, tiles

    def bounds(self):
        if self.active and self.hwnd:
            hwnd = wintypes.HWND(self.hwnd)
            user = ctypes.windll.user32
            box = wintypes.RECT()
            if user.IsWindowVisible(hwnd) and not user.IsIconic(hwnd) and user.GetWindowRect(hwnd, ctypes.byref(box)):
                return box.left,box.top,box.right,box.bottom
        return None

    def covers(self, rect):
        b = self.bounds()
        return bool(b and rect.x < b[2] and rect.y < b[3] and rect.x+rect.w > b[0] and rect.y+rect.h > b[1])

    def picture(self, app, have_pieces=None, have_hint=None, have_surface=None):
        state, frame = self._input(app)
        if state != 'ready' or not self.is_current(app, visual=False):
            self.state = state if state != 'ready' else 'finding'
            return {'state': self.state, 'hintKey': None}
        tracker = app.analyzer.tracker
        board, white_bottom = tracker.board.copy(stack=False), bool(tracker.white_bottom)
        placement = board.board_fen()
        now = time.monotonic()
        changed_position = (placement, white_bottom) != self.last_position
        if now-self._sample_time >= self.sample_seconds or changed_position:
            cells = self._sample(frame)
            sample_key = cells.tobytes()  # ~27KB, never a whole-frame hash/copy
            self._sample_time = now
            if sample_key != self._sample_key or changed_position or now-self._style_time >= self.style_seconds:
                bg, parity, colors, palette, self._quality = self._background(cells)
                self._sample_key = sample_key
                if self._quality < .70:
                    self.state = 'finding'
                    return {'state': 'finding', 'hintKey': None}
                self.palette = palette
                self._palette_time = now
                self._palette_valid = True
                symbols = self._symbols(board, white_bottom)
                if now-self._style_time >= self.style_seconds or changed_position or self.selected_set is None:
                    self._style_time = now
                    chosen = self._choose_art(app.analyzer, cells, bg, symbols)
                    if chosen is None:
                        self._art_valid = False
                        self.state = 'finding'
                        return {'state': 'finding', 'hintKey': None}
                    self.selected_set, key = chosen
                    self._piece_assets(self.selected_set, key)
                    self._art_valid = True
                self._surfaces(frame, cells, bg, parity, colors, symbols)
        if self._quality < .70 or not self._art_valid or self._pieces_key is None:
            return {'state': 'finding', 'hintKey': None}
        self.last_position = placement, white_bottom
        self.state = 'ready'
        result = dict(state='ready', placement=placement, whiteBottom=white_bottom,
                      palette=self.palette, piecesKey=self._pieces_key, surfaceKey=self._surface_key)
        if have_pieces != self._pieces_key:
            result['pieces'] = self._pieces
        if self._surface_key is not None and have_surface != self._surface_key:
            result['tiles'] = self._tiles
        arrow = app.arrow if app.hints_enabled and not app.paused and self.is_current(app) else None
        arrow_key = getattr(app, 'arrow_key', None)
        if arrow is not None and (arrow.white_bottom != white_bottom or arrow.rect != app.analyzer.rect
                                  or (arrow_key is not None and arrow_key != app.analyzer.key)):
            arrow = None
        cfg = app.cfg
        labels = tuple(_labels(arrow, cfg.arrows)) if arrow and (cfg.show_badges or arrow.human_model in ('maia','book')) else ()
        key = (hint_signature(cfg, arrow), labels,
               cfg.hint_style, cfg.arrows, cfg.show_reply, cfg.show_badges, cfg.show_ranks,
               cfg.arrow_color, cfg.second_color, cfg.third_color, cfg.reply_color, cfg.opponent_arrow_color,
               cfg.language, self._pieces_key, cfg.arrow_alpha, premove_colors_key(cfg), quality_key(cfg))
        if key != self._hint_signature:
            self.hint = overlay_svg(self.canvas, arrow, cfg, self.selected_set, self.size) if arrow else None
            self.hint_key = hashlib.blake2s(self.hint.encode(), digest_size=16).hexdigest() if self.hint else None
            self._hint_signature = key
        result['hintKey'] = self.hint_key
        if self.hint_key is not None and have_hint != self.hint_key:
            result['hint'] = self.hint
        return result
