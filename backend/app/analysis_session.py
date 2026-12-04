"""Connect the Windows recognition core and its hint overlay to the Tauri panel."""
import dataclasses
import queue
import tkinter as tk
from pathlib import Path

import chess
from app import HOTKEYS, LICENSE_CHECK_MS, mine_score
from activation_gate import current_status, view as activation_view
from service import PROTECTED
from core.analyzer import Analyzer
from core.config import user_dir
from core.engine import find_engines
from core.human import maia_elo_value
from core.i18n import translate
from win import widgets, winapi
from panel_board import BoardSource, PanelBoard
from hint_quality import quality_icon
from move_quality import classify_moves, hint_candidates
from quality_analysis import QualityWorker, ReviewRequest
from win.hotkeys import Hotkeys
from win.overlay import Overlay, premove_caption
from win.selector import select_region


class ActivationRequired(Exception):
    def __init__(self, status):
        self.status = status


class AnalysisSession:
    def __init__(self, config, source, release):
        self.cfg = config
        self.paused = False
        self.arrow = self.live = self.turn = None
        self.arrow_key = None
        self.cfg.move_quality_marks = ()
        self.quality_position = self.quality_job = None
        self.quality_labels = {}
        self.quality_worker = None
        self.evaluation_error = self.status = ''
        self.events = queue.SimpleQueue()
        self.save_job = None
        self.license = current_status()
        if self.license is not None and not self.license.ok:
            raise ActivationRequired(self.license)
        self.activation = None
        winapi.precise_timers()
        self.root = tk.Tk()
        # Tk owns the existing click-through hints and selector only. Never map its root.
        self.root.withdraw()
        widgets.init(self.root)
        self.overlay = Overlay(self.root, self.cfg, on_capture_mask=self.capture_mask)
        self.panel_board = PanelBoard(self.root)
        self.hints_enabled = self.overlay.visible
        self.internal_hints = False
        cache = user_dir() / 'pieces'
        cache.mkdir(parents=True, exist_ok=True)
        engines = find_engines(None if PROTECTED else self.cfg.engine_path, release)
        if PROTECTED:
            engine_dir=(release/'engine').resolve()
            engines=[path for path in engines if Path(path).resolve().parent==engine_dir]
            if not engines:
                raise RuntimeError('The signed Stockfish engine is missing.')
        self.quality_engines = engines
        self.analyzer = Analyzer(lambda: BoardSource(self.overlay, self.panel_board), engines or None, self.post,
                                 self.cfg, [source / 'assets' / 'pieces', cache], cache)
        # The bound game-window capture excludes our separate overlay HWND.
        self.analyzer.overlay_in_capture = False
        self.hotkeys = Hotkeys(HOTKEYS, lambda key: self.post('hotkey', key))
        if self.license is not None:
            self.root.after(LICENSE_CHECK_MS, self.check_license)

    def t(self, text):
        return translate(text, self.cfg.language)

    def check_license(self):
        self.license = current_status()
        if self.license is not None and not self.license.ok:
            self.activation = activation_view(self.license)
            self.stop_quality_worker()
            self.analyzer.stop()
            self.overlay.set_visible(False)
            return
        self.root.after(LICENSE_CHECK_MS, self.check_license)

    def capture_mask(self, rect, mask, excluded):
        if hasattr(self, 'analyzer'):
            self.analyzer.overlay_in_capture = False
            self.analyzer.set_overlay_mask(rect, mask)

    def post(self, kind, value=None):
        # Capture provenance on the producer thread; the tracker can advance
        # before Tk drains its queue, even when screen coordinates stay fixed.
        key = getattr(getattr(self, 'analyzer', None), 'key', None)
        self.events.put((kind, value, key))

    def save(self):
        self.cfg.save()
        self.save_job = None

    def save_soon(self):
        if self.save_job is None:
            self.save_job = self.root.after(800, self.save)

    def stop_quality_worker(self):
        if self.quality_worker is not None:
            self.quality_worker.shutdown()
            self.quality_worker = None
        self.quality_job = None
        self.quality_labels.clear()
        self.cfg.move_quality_marks = ()

    def update_move_quality(self, review=None):
        marks = ()
        arrow = self.arrow
        job = None
        enabled = self.cfg.show_move_quality and self.hints_enabled and not self.paused
        if (enabled and arrow and not arrow.premove_on and self.quality_position
                and self.quality_position[0] == self.arrow_key == self.analyzer.key
                and arrow.white_bottom == self.analyzer.tracker.white_bottom and arrow.rect == self.analyzer.rect):
            key, board = self.quality_position
            arrow = dataclasses.replace(arrow, lines=arrow.lines[:self.cfg.arrows])
            candidates = dict(hint_candidates(board, arrow))
            moves = tuple(sorted(candidates.values(), key=chess.Move.uci))
            job = ReviewRequest(key, board.fen(), moves)
            if job == self.quality_job:
                job = self.quality_job
            if review is not None or job is not self.quality_job:
                # Book and forced moves are known immediately. Engine grades are
                # committed once per legal move, after the dedicated review finishes.
                for rank, _, kind in classify_moves(board, arrow, review, self.analyzer.human.book):
                    self.quality_labels.setdefault(candidates[rank], kind)
            marks = tuple((rank, move.to_square, self.quality_labels[move])
                          for rank, move in candidates.items() if move in self.quality_labels)
            if job is not self.quality_job:
                if self.quality_engines and len(marks) < len(moves):
                    if self.quality_worker is None:
                        self.quality_worker = QualityWorker(self.quality_engines,
                            lambda request, result: self.post('quality', (request, result)))
                        self.quality_worker.start()
                    self.quality_worker.review(job, board)
                elif self.quality_worker:
                    self.quality_worker.cancel()
        elif self.quality_job is not None:
            if self.quality_worker:
                self.quality_worker.cancel()
        self.quality_job = job
        changed = marks != self.cfg.move_quality_marks
        self.cfg.move_quality_marks = marks
        return changed

    def configure(self, options):
        changed = {k: v for k, v in options.items() if getattr(self.cfg, k) != v}
        if not changed:
            return
        for k, v in changed.items():
            setattr(self.cfg, k, v)
        if 'move_mode' in changed:
            self.arrow = self.live = None
            self.evaluation_error = ''
            self.overlay.show_arrow(None)
        if 'show_in_capture' in changed:
            self.overlay.set_capture_visible(self.cfg.show_in_capture)
        if 'arrow_alpha' in changed:
            self.overlay.set_alpha(self.cfg.arrow_alpha)
        if 'show_move_quality' in changed and not self.cfg.show_move_quality:
            self.stop_quality_worker()
        if changed.keys() & {'show_move_quality', 'arrows', 'move_mode'}:
            self.update_move_quality()
        self.overlay.refresh()
        if changed.keys() != {'show_move_quality'}:
            self.analyzer.command('options')
        self.save_soon()

    def route_board(self, internal, active, hwnd):
        self.panel_board.hwnd = hwnd
        entering = active and not self.panel_board.active
        self.panel_board.active = active
        self.internal_hints = internal
        self.overlay.set_visible(self.hints_enabled and not internal)
        if entering:
            self.root.update_idletasks()
            with self.overlay.capture_lock:
                self.overlay.board_captures.clear()

    def action(self, name):
        if self.activation is not None:
            return
        if name == 'pause':
            self.paused = not self.paused
            self.analyzer.command('pause' if self.paused else 'resume')
            if self.update_move_quality():
                self.overlay.refresh()
        elif name in ('hint', 'hide'):
            self.hints_enabled = not self.hints_enabled
            if self.update_move_quality():
                self.overlay.refresh()
            self.overlay.set_visible(self.hints_enabled and not self.internal_hints)
        elif name == 'select':
            def selected(rect):
                if rect is not None:
                    def bind_selection():
                        self.panel_board.selection_request = rect
                        self.analyzer.command('select', rect)
                    self.root.after(150, bind_selection)
            select_region(self.root, selected, language=self.cfg.language)
        elif name in ('white', 'black'):
            if self.turn is not None and not self.paused:
                self.analyzer.command('turn', (self.turn.key, name == 'white'))
        elif name in ('find', 'flip', 'calibrate', 'reset', 'diag'):
            if name == 'find':
                self.panel_board.selection_request = 'find'
            self.analyzer.command(name)
        else:
            raise ValueError('Неизвестная команда доски')

    def event(self, kind, value, position_key=None):
        if kind == 'arrow':
            self.arrow = value
            self.arrow_key = position_key if value is not None else None
            self.update_move_quality()
            self.overlay.show_arrow(value)
        elif kind == 'live':
            self.live = value
            self.evaluation_error = ''
        elif kind == 'quality':
            job, result = value
            if (self.cfg.show_move_quality and job is self.quality_job and job.key == self.analyzer.key
                    and result.final and result.key == job.key and result.fen == job.fen):
                if self.update_move_quality(result):
                    self.overlay.refresh()
        elif kind == 'position':
            # Tracker publication precedes engine work, including live-off and
            # unresolved-turn positions. Never retain the previous move here.
            self.arrow = self.live = self.turn = None
            self.arrow_key = None
            position = position_key, chess.Board(value[0])
            if position != self.quality_position:
                self.quality_labels.clear()
            self.quality_position = position
            if self.update_move_quality():
                self.overlay.refresh()
            self.evaluation_error = ''
        elif kind == 'board':
            self.overlay.place(value)
            if value is None:
                self.arrow = self.live = self.turn = None
                self.quality_position = None
                self.quality_labels.clear()
                self.update_move_quality()
                self.evaluation_error = ''
            else:
                self.save_soon()
        elif kind == 'turn':
            self.turn = value
        elif kind == 'evaluation_error':
            self.evaluation_error = value
        elif kind == 'status':
            self.status = str(value)
        elif kind == 'pieceset':
            self.overlay.set_pieceset(self.analyzer.hint_pieceset)
            self.save_soon()
        elif kind == 'hotkey':
            self.action(value)

    def pump(self):
        latest = {}
        while not self.events.empty():
            kind, value, position_key = self.events.get()
            if kind in ('arrow', 'live'):
                latest[kind] = value, position_key
                continue
            for key, item in latest.items():
                self.event(key, *item)
            latest.clear()
            self.event(kind, value, position_key)
        for key, item in latest.items():
            self.event(key, *item)
        self.overlay.refresh_capture_hint()
        self.root.after(10, self.pump)

    def move_details(self, a):
        labels = a.labels or []
        lines = a.lines[1:self.cfg.arrows]
        if a.premove_on:
            detail = {'recapture': 'Сработает только на взятие', 'forced': 'Единственный легальный ход соперника'}
            return (self.t('Премув') + ' · ' + premove_caption(a, self.cfg.language, full=True),
                    self.t(detail.get(a.premove_kind, 'Условный ответ · ждём ход соперника')))
        if a.human:
            info = ''
            if a.human_model == 'maia':
                info = f'Maia-3 · Lichess ≈{maia_elo_value(a.human_target):.0f}'
                if labels:
                    info += ' · ' + labels[0]
            elif a.human_model == 'book':
                if 0 < a.book_observations < 20:
                    info = self.t('Мало примеров') + f' ({a.book_observations})'
            else:
                info = self.t({'recapture': 'Ответное взятие', 'stockfish-fallback':
                               'Stockfish · Maia недоступна'}.get(a.human_model, 'эвристика'))
            alternatives = [f'{i+1}. {line[2]} ' + (labels[i] if i < len(labels) else '')
                            for i, line in enumerate(lines, 1)]
            if a.human_model == 'book' and a.opening_name:
                alternatives.insert(0, a.opening_name)
            return info, ' · '.join(alternatives)
        if lines and a.mine:
            choices = [f'{line[2]} ' + (labels[i] if i < len(labels) else mine_score(line[3], a.white_bottom))
                       for i, line in enumerate(lines, 1)]
            return self.t('или ' + ', '.join(choices)), ''
        return self.t(('глубина ' if a.mine else 'лучший ход соперника · глубина ') + str(a.depth)), ''

    def snapshot(self):
        current = self.panel_board.is_current(self)
        tracker = self.analyzer.tracker
        tracked_fen = tracker.board.fen() if current and tracker.board is not None else None
        white_bottom = bool(tracker.white_bottom) if tracker.white_bottom is not None else True
        a, live = (self.arrow, self.live) if current else (None, None)
        if live is not None and (live.fen != tracked_fen or live.key != self.analyzer.key):
            live = None
        arrow_key = getattr(self, 'arrow_key', None)
        if a is not None and (a.white_bottom != white_bottom or a.rect != self.analyzer.rect
                              or (arrow_key is not None and arrow_key != self.analyzer.key)):
            a = None
        turn = self.turn if current and self.turn is not None and self.turn.fen == tracked_fen else None
        move = score = info = alternatives = ''
        depth = live.depth if live else a.depth if a else None
        evaluation = self.t(self.evaluation_error) if self.evaluation_error and not self.paused and current else ''
        if live and live.cp is not None:
            cp = live.cp if live.white_bottom else -live.cp
            leader = 'Равная позиция' if abs(cp) < 50 else 'Лучше белые' if cp > 0 else 'Лучше чёрные'
            evaluation = self.t('Позиция') + ': ' + live.score + ' · ' + self.t(leader)
        if self.paused:
            move = self.t('пауза')
        elif live and live.done and not live.lines:
            board = chess.Board(live.fen)
            outcome = board.outcome()
            if outcome:
                result = 'Ничья' if outcome.winner is None else 'Победа' if outcome.winner == live.white_bottom else 'Поражение'
                move, score, info = self.t(result), outcome.result().replace('1/2-1/2', '½-½'), self.t('партия окончена')
        elif turn is not None:
            info = self.t('Определяю очередь — жду ход')
        elif a:
            move = a.san if a.mine else f'({a.san})'
            score = mine_score(a.score, a.white_bottom) if a.score else next(iter(a.labels), '')
            if (not a.human and live and live.mine == a.mine and live.depth > a.depth and
                    live.lines and live.lines[0].sans[:1] == [a.san]):
                score = live.score
                a = dataclasses.replace(a, depth=live.depth)
            info, alternatives = self.move_details(a)
        grade = next((kind for rank, square, kind in getattr(self.cfg, 'move_quality_marks', ())
                      if rank == 0 and a and a.to_sq == square and self.hints_enabled and not self.paused), None)
        return dict(status=self.t(self.status), move=move, score=score, info=info,
                    moveQuality=grade, moveQualityIcon=quality_icon(grade) if grade else None,
                    alternatives=alternatives, evaluation=evaluation, paused=self.paused,
                    hint=self.hints_enabled, turn=turn is not None,
                    licensed=bool(self.license and self.license.ok),
                    licenseExpiry=self.license.expiry.isoformat() if self.license and self.license.ok and self.license.expiry else None,
                    fen=tracked_fen, arrow=dataclasses.asdict(a) if a else None,
                    depth=depth, white_bottom=white_bottom)

    def run(self):
        self.hotkeys.start()
        self.analyzer.start()
        self.root.after(0, self.pump)
        try:
            self.root.mainloop()
        finally:
            self.stop_quality_worker()
            self.hotkeys.stop()
            self.analyzer.stop()
            self.analyzer.join(timeout=3)
            self.cfg.save()
            self.root.destroy()
