"""Extra board hint geometry for the Windows panel's overlay and recognition mask."""
import math
import re
from contextvars import ContextVar
from dataclasses import dataclass
from core import arrows
from core.config import Config as CoreConfig
from hint_quality import NativeQualityIcons, draw_quality_marks, extend_quality_mask, quality_key

PREMOVE_DEFAULTS = {'premove_color':'#a855f7', 'premove_recapture_color':'#14b8a6',
                    'premove_forced_color':'#38bdf8'}


@dataclass
class PanelConfig(CoreConfig):
    # Inherited load/save use dataclass fields, including these, with both the
    # source core and the preserved protected native Config implementation.
    premove_color: str = '#a855f7'
    premove_recapture_color: str = '#14b8a6'
    premove_forced_color: str = '#38bdf8'
    show_move_quality: bool = False

    def sanitize(self):
        super().sanitize()
        if type(self.show_move_quality) is not bool:
            self.show_move_quality = False
        for name, default in PREMOVE_DEFAULTS.items():
            value = getattr(self, name)
            setattr(self, name, value.lower() if isinstance(value,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',value) else default)


def premove_color(config, arrow):
    field = {'recapture':'premove_recapture_color', 'forced':'premove_forced_color'}.get(
        getattr(arrow,'premove_kind','forecast'), 'premove_color')
    value = getattr(config, field, PREMOVE_DEFAULTS[field])
    return value if isinstance(value,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',value) else PREMOVE_DEFAULTS[field]


def premove_colors_key(config):
    return tuple(getattr(config, name, value) for name,value in PREMOVE_DEFAULTS.items())


_render_config = ContextVar('panel_hint_render_config', default=None)


def install_colors():
    """Adapt the native renderer without replacing its geometry or safety masks."""
    from win import overlay
    if getattr(overlay, '_panel_premove_colors', False):
        return
    original_render = overlay.render
    original_condition = overlay._draw_ghost_condition
    original_premove = overlay._premove_color
    original_colors = overlay.hint_colors
    original_refresh = overlay.Overlay.refresh
    original_redraw = overlay.Overlay._redraw
    original_raise = overlay.Overlay._raise
    original_place = overlay.Overlay.place

    def with_config(function, canvas, arrow, size, config, *args, **kwargs):
        token = _render_config.set(config)
        try:
            return function(canvas, arrow, size, config, *args, **kwargs)
        finally:
            _render_config.reset(token)

    def render(canvas, arrow, size, config, *args, **kwargs):
        mask = with_config(original_render, canvas, arrow, size, config, *args, **kwargs)
        # Ghost uses the condition hook below, including the layered-sprite fast path.
        if getattr(config,'hint_style','arrow') != 'ghost':
            progress = args[1] if len(args)>1 else kwargs.get('progress',1)
            tag = args[2] if len(args)>2 else kwargs.get('tag',overlay.TAG)
            boxes = draw_quality_marks(canvas,arrow,size,config,tag,progress)
            extend_quality_mask(mask,boxes,size)
        return mask

    def ghost_condition(canvas, mask, arrow, size, config, *args, **kwargs):
        token = _render_config.set(config)
        try:
            result = original_condition(canvas, mask, arrow, size, config, *args, **kwargs)
            tag = args[0] if args else kwargs.get('tag',overlay.TAG)
            boxes = draw_quality_marks(canvas,arrow,size,config,tag)
            extend_quality_mask(mask,boxes,size)
            return result
        finally:
            _render_config.reset(token)

    def conditional_color(arrow):
        config = _render_config.get()
        return premove_color(config, arrow) if config is not None else original_premove(arrow)

    def colors(config, arrow):
        result = original_colors(config, arrow)
        if arrow is not None and getattr(arrow,'premove_on',''):
            # Native external overlay caches already include hint_colors().
            result[0] = premove_color(config, arrow)
        return result

    def refresh(self):
        key = premove_colors_key(self.cfg), quality_key(self.cfg)
        if key != getattr(self,'_panel_premove_colors_key',None):
            # The layered ghost fast path has its own narrower cache key.
            self._rendered_key = None
            self._panel_premove_colors_key = key
        return original_refresh(self)

    def redraw(self):
        key = quality_key(self.cfg)
        layers = getattr(self.canvas, '_quality_layers', None)
        if layers is None and key[0] and overlay.winapi.IS_WIN and getattr(self, 'win', None) and self.hwnd:
            layers = self.canvas._quality_layers = NativeQualityIcons()
            self._rendered_key = None
        if key != getattr(self,'_panel_quality_key',None):
            # A late engine/classification update can keep the same arrow signature.
            self._rendered_key = None
            self._panel_quality_key = key
        result = original_redraw(self)
        if layers is not None:
            visible = key[0] and self.visible and self.rect is not None and self._arrow is not None
            layers.present(self, layers.placements if visible else ())
        return result

    def place(self, rect):
        layers = getattr(self.canvas, '_quality_layers', None)
        if rect is None and layers is not None:
            layers.placements.clear()
            layers.present(self, ())
        return original_place(self, rect)

    def raise_layers(self, force=False):
        original_raise(self, force)
        layers = getattr(self.canvas, '_quality_layers', None)
        if layers is not None:
            stack = self._topmost_t, self._ghost_key
            if stack != getattr(self, '_panel_quality_stack', None):
                layers.raise_visible()
                self._panel_quality_stack = stack

    overlay.render = render
    overlay._draw_ghost_condition = ghost_condition
    overlay._premove_color = conditional_color
    overlay.hint_colors = colors
    overlay.Overlay.refresh = refresh
    overlay.Overlay._redraw = redraw
    overlay.Overlay.place = place
    overlay.Overlay._raise = raise_layers
    overlay._panel_premove_colors = True

NAMES = {'arc': 'Дуга', 'chevrons': 'Шевроны', 'trail': 'След'}
original_shapes = arrows.hint_shapes


def register_styles():
    for key, label in NAMES.items():
        if key not in arrows.STYLES:
            arrows.STYLES.append(key)
        arrows.STYLE_NAMES[key] = label


def hint_shapes(from_sq, to_sq, size, white_bottom, style='arrow', rank=0, progress=1.0):
    if style not in NAMES:
        return original_shapes(from_sq, to_sq, size, white_bottom, style, rank, progress)
    x, y = arrows.square_center(from_sq, size, white_bottom)
    tx, ty = arrows.square_center(to_sq, size, white_bottom)
    length = math.hypot(tx-x, ty-y)
    if length < 1 or progress <= 0:
        return []
    cell = size / 8
    ux, uy = (tx-x)/length, (ty-y)/length
    scale = 1 if rank == 0 else .74
    progress = min(progress, 1.0)
    def point(distance, offset=0):
        return (x + ux*distance - uy*offset, y + uy*distance + ux*offset)
    def disc(cx, cy, radius, stroke=0):
        return ('oval', cx-radius, cy-radius, cx+radius, cy+radius, stroke)
    def chevron(distance, extent):
        return ('poly', [point(distance+d*extent, n*extent) for d,n in
                         [(-.56,-.67),(.27,0),(-.56,.67),(-.85,.46),(-.26,0),(-.85,-.46)]])
    shapes = [disc(x,y,.105*cell*scale,max(1.5,.035*cell*scale))]
    start, end = .17*cell, length-.2*cell
    if style == 'arc':
        bow = min(length*.19, cell*.52)
        path = [point(start+(end-start)*t, 4*bow*t*(1-t))
                for t in (progress*i/24 for i in range(25))]
        shapes.append(('line',path,max(2,.053*cell*scale)))
        # The break faces the incoming stroke, keeping the destination piece visible.
        angle = math.atan2(-uy,-ux)
        ring = [(tx+.22*cell*math.cos(a),ty+.22*cell*math.sin(a)) for a in
                (angle+.35+(2*math.pi-.7)*i/30 for i in range(31))]
        if progress>.64:
            n = max(2,round(31*(progress-.64)/.36))
            shapes.append(('line',ring[:n],max(2,.052*cell*scale)))
    elif style == 'chevrons':
        count = max(2,min(6,round(length/(cell*.70))))
        for i in range(count):
            portion=(i+1)/count
            reveal=min(1,max(0,(progress*count-i)*1.25))
            if reveal:
                shapes.append(chevron(start+(length-start)*portion,cell*(.16+.19*portion)*scale*reveal))
    else:
        count = max(3,min(16,round((end-start)/(.28*cell))))
        for i in range(count):
            t=(i+.5)/count
            if t<=progress:
                shapes.append(disc(*point(start+(end-start)*t),cell*(.024+.037*t)*scale))
        if progress>.68:
            d=cell*.18*min(1,(progress-.68)/.32)*scale
            shapes.append(('line',[point(length-d),point(length,d),point(length+d),
                                   point(length,-d),point(length-d)],max(2,.044*cell*scale)))
    return shapes


def install_geometry():
    # Both the release overlay and its fallback recognition mask use this provider.
    from win import overlay
    arrows.hint_shapes = overlay.hint_shapes = hint_shapes
    install_colors()
