"""Exercise an assembled application with its own Python before distribution.

Run with the portable runtime, for example:
runtime/python.exe verify_release.py --folder ChessAnalyzer --protected --out checks.json
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import platform
import sys


def verify(folder: Path, protected: bool) -> dict:
    folder = folder.resolve()
    if any((folder/'runtime').rglob('rapidocr_onnxruntime*')):
        raise RuntimeError('Removed OCR package is still present in the release')
    app_dir = folder / 'app'
    sys.path.insert(0, str(app_dir))
    os.environ['CHESS_ANALYZER_HOME'] = str(folder)
    import runpy
    startup=runpy.run_path(str(app_dir/'main.py'),run_name='release_startup_check')
    startup['configure_native_threads']()
    imported = []
    paths = [*app_dir.glob('app.*'),
             *(p for name in ('core', 'win') for p in (app_dir / name).glob('*'))]
    for path in sorted(paths):
        if path.suffix not in ('.py', '.pyd', '.so') or path.name == '__init__.py':
            continue
        if protected and path.suffix == '.py':
            raise RuntimeError(f'Uncompiled application module in protected release: {path}')
        name = path.relative_to(app_dir).as_posix().split('.')[0].replace('/', '.')
        module = importlib.import_module(name)
        if Path(module.__file__).resolve() != path.resolve():
            raise RuntimeError(f'Imported a different copy of {name}: {module.__file__}')
        imported.append(name)
    if not {'app', 'core.analyzer', 'core.engine', 'core.maia', 'core.human','core.human_moves'} <= set(imported):
        raise RuntimeError('Application modules are missing')

    import app
    from core import license
    from core.analyzer import _licensed
    if protected:
        # The verifier plays the same bootstrap role as main.py for its integrity check.
        sys.modules['__main__'].__file__ = str(app_dir / 'main.py')
        if not app._LIC_SHA or not app._MAIN_SHA or not app.license_guard():
            raise RuntimeError('Protected release has invalid license/bootstrap integrity pins')
        if _licensed() != license.check().ok:
            raise RuntimeError('Analyzer license gate disagrees with the license module')

    import chess
    import cv2
    import numpy as np
    import onnxruntime as ort
    if cv2.getNumThreads()!=1 or os.environ.get('OPENBLAS_NUM_THREADS')!='1':
        raise RuntimeError('Native runtime thread limits are missing')
    for unused in ('PIL','shapely','shapely.libs','cv2/data'):
        if (folder/'runtime/Lib/site-packages'/unused).exists():
            raise RuntimeError(f'Unused OCR/runtime data still present: {unused}')
    from core.engine import EngineResult,EngineWorker,Line,find_engine
    from core.human import ClockContext, HumanPolicy
    from core.maia import Maia

    board = chess.Board()
    for san in 'e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7'.split():
        board.push_san(san)
    models = []
    for kind in ('blitz', 'rapid'):
        model = Maia(kind=kind)
        if model.path is None or not model.path.resolve().is_relative_to(folder / 'models'):
            raise RuntimeError(f'{kind} model was not loaded from this release')
        session = model._sess()
        calls = []

        class RecordingSession:
            def run(self, outputs, inputs):
                calls.append({k: inputs[k].tolist() for k in ('elo_self', 'elo_oppo')})
                return session.run(outputs, inputs)

        model._session = RecordingSession()
        for elo, bucket in ((1000, 0), (1100, 1), (1700, 7)):
            for seconds in (None, 2, 30, 600):
                model._cache.clear()
                human = HumanPolicy(maia={kind: model})
                policy = human.maia_policy(board, elo, ClockContext(seconds, 0, 0), 0)
                raw = model.policy(board, elo, elo)
                if not policy or calls[-1] != {'elo_self': [bucket], 'elo_oppo': [bucket]}:
                    raise RuntimeError(f'{kind}: selected {elo} was changed at clock={seconds}')
                if set(policy) != set(raw) or any(abs(policy[u] - raw[u]) > 1e-12 for u in raw):
                    raise RuntimeError(f'{kind}: published probabilities differ from the model')
        if set(policy) != {m.uci() for m in board.legal_moves}:
            raise RuntimeError(f'{kind}: incomplete legal policy')
        models.append(kind)

    from core.analyzer import Analyzer
    from core.board import Rect, SYMBOLS, square_to_screen
    from core.config import Config
    from core.pieces import load_set
    from core.recognizer import Recognizer
    from core.position import PositionTracker, PositionUpdate
    from dataclasses import replace
    import tempfile
    skin = load_set(app_dir / 'assets/pieces/lichess_cburnett')
    if skin is None:
        raise RuntimeError('Bundled reference skin is missing')
    premultiplied, alpha = skin.tensors(48, 0)
    image = np.empty((384, 384, 3), np.float32)
    for row in range(8):
        for col in range(8):
            image[row*48:(row+1)*48, col*48:(col+1)*48] = (
                (235, 236, 208) if (row+col) % 2 == 0 else (119, 149, 86))
    for square, piece in chess.Board().piece_map().items():
        row, col = square_to_screen(square, True)
        k = SYMBOLS.index(piece.symbol())
        cell = image[row*48:(row+1)*48, col*48:(col+1)*48]
        cell[:] = premultiplied[k] + (1-alpha[k])*cell
    image = np.clip(image, 0, 255).astype(np.uint8)
    recognizer = Recognizer(skin)
    ordinary = recognizer.read(image)
    prepared = recognizer.read(image, cells=recognizer.cells(image))
    if not ordinary.confident or ordinary.symbols != list('rnbqkbnrpppppppp') + ['']*32 + list('PPPPPPPPRNBQKBNR'):
        raise RuntimeError('Compiled recognizer failed the reference board')
    if ordinary.symbols != prepared.symbols or not np.array_equal(ordinary.extra['cost'], prepared.extra['cost']):
        raise RuntimeError('Prepared recognition changed the matching metric')
    with tempfile.TemporaryDirectory() as tmp:
        analyzer = Analyzer(lambda: None, None, lambda *_: None, Config(download_chesscom=False), [], Path(tmp))
        first = analyzer._read_board(image, None, skin)
        if analyzer._read_board(image.copy(), None, skin) is not first:
            raise RuntimeError('Identical captured frames did not reuse recognition')
        image[0, 0] ^= 1
        if analyzer._read_board(image, None, skin) is first:
            raise RuntimeError('Changed captured frame reused stale recognition')
        events = []
        analyzer.on_event = lambda name, data: events.append((name, data))
        analyzer.tracker.set_orientation(True)
        analyzer.tracker.board = chess.Board('7k/5Q2/6K1/8/8/8/8/8 b - - 0 20')
        analyzer._new_position(PositionUpdate(
            analyzer.tracker.board.copy(), [], 'fresh', True, False))
        if not any(name == 'status' and 'очерёдность' in data for name, data in events):
            raise RuntimeError('Unknown turn was accepted as a terminal result')
        request = analyzer._turn_request
        if request is None:
            raise RuntimeError('Unknown turn has no usable confirmation request')
        analyzer._confirm_turn((request.key, True))
        if analyzer._turn_request is not None or not analyzer.tracker.turn_known or not analyzer.tracker.board.turn:
            raise RuntimeError('Turn confirmation did not select the requested side')
        analyzer.rect = Rect(0, 0, 384, 384)
        mask = np.zeros((384,384),np.uint8)
        mask[10:20,10:20] = 1
        analyzer.set_overlay_mask(analyzer.rect,mask)
        combined = analyzer._ignore_mask(384)
        if combined is None or analyzer._ignore_mask(384) is not combined or not np.array_equal(combined,mask):
            raise RuntimeError('Captured-hint masks changed or were not reused')

    previous = chess.Board()
    for san in ('e4', 'e5', 'Nf3'):
        previous.push_san(san)
    lifted = previous.copy()
    lifted.push_san('Nc6')
    lifted.remove_piece_at(chess.F3)
    symbols, highlights = ['']*64, np.zeros(64, bool)
    for square, piece in lifted.piece_map().items():
        row, col = square_to_screen(square, True)
        symbols[8*row+col] = piece.symbol()
    for square in (chess.B8, chess.C6):
        row, col = square_to_screen(square, True)
        highlights[8*row+col] = True
    tracker = PositionTracker()
    tracker.set_orientation(True)
    tracker.board, tracker.turn_known = previous.copy(), True
    if tracker.update(replace(ordinary, symbols=symbols, highlighted=highlights), force=True) != '':
        raise RuntimeError('Missed move followed by a drag erased a piece')
    if tracker.board.fen() != previous.fen():
        raise RuntimeError('Intermediate drag mutated position history')

    engine_path = find_engine(base=folder)
    from core.human_moves import sampled_moves,guarded_policy,recapture_premove,plausible_forecast
    if load_set(app_dir/'assets/pieces/chesscom_neo') is None:
        raise RuntimeError('Offline Neo skin missing')
    start=chess.Board();frequencies={'e2e4':.8,'d2d4':.2}
    choices={sampled_moves(start,frequencies,seed)[0] for seed in range(128)}
    if len(choices)!=2 or sampled_moves(start,frequencies,10)!=sampled_moves(start,frequencies,10):
        raise RuntimeError('Human probability sampling is missing or unstable')
    rook=chess.Board('4k3/8/8/8/8/8/r7/4K2R w - - 0 1')
    if 'h1h2' in guarded_policy(rook,{'h1h2':.9,'h1h3':.1}):
        raise RuntimeError('Gross rook loss was not rejected')
    inappropriate=chess.Board('r1b1kb1r/ppq2ppp/2n1pn2/2Pp4/8/3BPN2/PPP2PPP/RNBQ1RK1 w kq - 1 7')
    if recapture_premove(inappropriate) is not None:
        raise RuntimeError('Pointless Bxh7 became a premove')
    quiet=chess.Board();quiet.push_san('e4')
    if plausible_forecast(quiet,chess.Move.from_uci('e7e5'),{'e7e5':.2,'c7c5':.19}):
        raise RuntimeError('Unlikely quiet move became a premove')
    with tempfile.TemporaryDirectory() as tmp:
        actual=Analyzer(lambda:None,None,lambda *_:None,Config(move_mode='human'),[],Path(tmp))
        if not actual.human.sampling:raise RuntimeError('Production Analyzer disabled sampling')
        actual.rect=Rect(0,0,480,480);actual.tracker.board=start.copy()
        actual.tracker.set_orientation(True,lock=True);actual.tracker.turn_known=True
        actual._new_position(PositionUpdate(start,[],'moves',True))
        moves=[chess.Move.from_uci(u) for u in frequencies]
        lines=[Line(move,start.san(move),'',[move],None) for move in moves]
        result=EngineResult(actual.key,start.fen(),moves[0],lines[0].san,'',0,True,0,
            [moves[0]],lines,human_policy=frequencies,hint_source='maia')
        for seed in range(16):
            actual.human.book_seed=seed;actual._on_engine(result)
            if actual.arrow is None or (actual.arrow.from_sq,actual.arrow.to_sq)!=(chess.E2,chess.E4):
                raise RuntimeError('Single arrow is not the most probable safe move')
    if engine_path is None:
        raise RuntimeError('No compatible Stockfish executable in the release')
    results = []
    worker = EngineWorker(engine_path, results.append, threads=1, hash_mb=32, move_time=.2)
    worker._open()
    try:
        worker.human_mode = True
        worker.human_policy_fn = lambda _: policy
        worker._analyse(1, board)
        expected = sorted(policy, key=lambda u: (-policy[u], u))[:3]
        if len(results) != 1 or results[0].hint_source != 'maia' or \
                [ln.move.uci() for ln in results[0].lines] != expected:
            raise RuntimeError('Compiled worker changed Maia ranking')
        results.clear()
        worker.human_search_time = .2
        from core.book import OpeningBook
        book = OpeningBook()
        worker.human_book_fn = lambda b: book.lookup(b, 1100, 123)
        worker._analyse(2, chess.Board())
        if not results or results[-1].hint_source != 'book' or not results[-1].opening_name:
            raise RuntimeError('Early opening did not use the offline named book')
        if results[-1].human_policy or results[-1].score:
            raise RuntimeError('Opening book invented Maia probabilities or an engine evaluation')
        book.close()
        results.clear()
        worker.human_mode = False
        worker.multipv = 3
        worker._analyse(3, board)
        published = [r for r in results if r.move is not None and not r.live]
        if not published or len(published[0].lines) != 3 or published[0].depth < worker.settle_depth:
            raise RuntimeError('Best-move mode did not publish three complete, sufficiently deep lines')
        if any(ln.move not in board.legal_moves for r in published for ln in r.lines):
            raise RuntimeError('Best-move mode published an illegal move')
        results.clear()
        def forbidden_book(_):raise RuntimeError('Best mode called the opening book')
        worker.human_book_fn=forbidden_book;worker.multipv=1
        worker._analyse(4,chess.Board())
        if not any(r.move is not None and r.score and r.hint_source not in ('book','maia') for r in results):
            raise RuntimeError('Starting best-move position did not use Stockfish')
    finally:
        worker.engine.quit()

    return {'status': 'PASS', 'protected': protected, 'python': platform.python_version(),
            'python_abi': sys.implementation.cache_tag, 'platform': sys.platform,
            'imported_modules': imported, 'maia_models': models,
            'selected_1700_every_clock': True, 'exact_maia_top3': True,
            'selected_1000_1100_every_clock': True,
            'prepared_recognition_identical': True, 'changed_frame_invalidates_reading': True,
            'unknown_turn_not_declared_draw': True, 'missed_move_drag_preserves_material': True,
            'turn_confirmation': True, 'captured_mask_cache': True,
            'offline_opening_book': True, 'stockfish_best_three': True,
            'clock_ocr_removed': True,
            'production_frequency_sampling':True,'major_piece_guard':True,
            'single_arrow_most_likely':True,
            'plausible_recapture_premoves':True,'offline_neo':True,
            'stockfish_from_first_move':True,
            'native_thread_limits':True,'unused_ocr_dependencies_removed':True,
            'license_integrity': protected,
            'dependencies': {'numpy': np.__version__, 'opencv': cv2.__version__,
                             'onnxruntime': ort.__version__, 'chess': chess.__version__}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--protected', action='store_true')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.folder, args.protected)
    args.out.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print('Release checks: PASS (imports, license pins, both Maia models, Elo, opening, best three)', flush=True)


if __name__ == '__main__':
    main()
