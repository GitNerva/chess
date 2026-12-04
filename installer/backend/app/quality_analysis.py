"""A cancellable, optional Stockfish review of the moves actually being shown."""
from dataclasses import dataclass
import time

import chess
import chess.engine
from core.engine import EngineResult, EngineWorker


@dataclass(frozen=True)
class ReviewRequest:
    key: int
    fen: str
    moves: tuple


class QualityWorker(EngineWorker):
    def __init__(self, paths, publish):
        # Reuse the main worker's UCI lifecycle, CPU fallback and cancellation.
        super().__init__(paths, lambda result: None, threads=1, hash_mb=16)
        self.name = 'hint-quality'
        self.publish = publish
        self.request = None
        self.ticket = 0

    def review(self, request, board):
        with self._cv:
            self.ticket += 1
            self.request = request
            super().submit(self.ticket, board)

    def _review_lines(self, board, roots, count, depth, seconds):
        limit = chess.engine.Limit(depth=depth, time=seconds)
        if self._superseded():
            return 0, []
        with self.engine.analysis(board, limit, root_moves=roots, multipv=count) as search:
            with self._cv:
                self._analysis = search
            try:
                iteration, complete = {}, (0, [])
                for info in search:
                    if self._superseded():
                        break
                    current = info.get('depth', 0)
                    if not current or not info.get('pv') or 'score' not in info:
                        continue
                    if info.get('upperbound') or info.get('lowerbound'):
                        continue
                    rank = info.get('multipv', 1)
                    iteration[rank] = info
                    # A time limit may interrupt the last depth halfway through.
                    if rank == count and all(iteration.get(i, {}).get('depth') == current for i in range(1, count+1)):
                        lines = self._lines(board, iteration)
                        if len(lines) == count:
                            complete = current, lines
                return complete
            finally:
                with self._cv:
                    self._analysis = None

    def _analyse(self, ticket, board):
        with self._cv:
            if ticket != self.ticket:
                return
            job = self.request
        started = time.monotonic()
        count = min(3, board.legal_moves.count())
        if not count:
            return
        depth, lines = self._review_lines(board, None, count, 18, 3.0)
        if self._superseded() or not lines:
            return
        # A Maia suggestion may not occur in Stockfish's top three. Restrict
        # only this second search; the comparison still uses the global best.
        missing = [move for move in job.moves if all(move != line.move for line in lines)]
        if missing:
            extra_depth, extra = self._review_lines(board, missing, len(missing), depth, 1.8)
            if extra:
                lines = lines + extra
                depth = min(depth, extra_depth)
        if not self._superseded():
            best = lines[0]
            self.publish(job, EngineResult(job.key, job.fen, best.move, best.san, best.score,
                depth, True, round((time.monotonic()-started)*1000), best.pv, lines=lines, settled=True))
