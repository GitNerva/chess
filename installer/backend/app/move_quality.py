"""Conservative local move labels, backed by exact book rows or fresh engine PVs.

classify_moves(board, arrow, live, book=None) returns (rank, destination, kind).
The caller must supply its current confirmed board/arrow and reject obsolete
worker request_ids. EngineResult/Line CP is white POV; LiveInfo/LiveLine CP is
white_bottom POV. The first three engine lines are global MultiPV; subsequent
lines may evaluate specifically requested Maia recommendations. Probabilities
are never evaluations. No engine is started here, and no network is accessed.

The labels are transparent local heuristics, not a site's proprietary grading.
Book defaults to the shared readonly core.book.OpeningBook. Pass an existing
analyzer.human.book to reuse it, or False to disable book labels in a test.
"""
from __future__ import annotations

from functools import lru_cache
import math
from numbers import Real

import chess
import chess.engine

MIN_DEPTH = 12
SPECIAL_DEPTH = 18
GREAT_GAP_CP = 120
SACRIFICE_CP = 200
VALUES = {chess.PAWN:100, chess.KNIGHT:300, chess.BISHOP:300,
          chess.ROOK:500, chess.QUEEN:900, chess.KING:0}


@lru_cache(maxsize=1)
def _default_book():
    from core.book import OpeningBook
    return OpeningBook()


def _book_moves(board, book):
    if book is False:
        return frozenset()
    try:
        book = _default_book() if book is None else book
        # Use the same two parts of the opening book as OpeningBook.lookup:
        # named theory and recorded continuations in positions with >=5 samples.
        # The lookup's three displayed suggestions are only a shortlist.
        rows = book._rows(board.epd())
        empirical = sum(sum(counts) for _, counts, _ in rows) >= 5
        return frozenset(uci for uci, counts, curated in rows
                         if curated or (empirical and any(counts)))
    except Exception:
        # An optional missing/corrupt local book cannot turn into a fake label.
        return frozenset()


def _legal_move(board, source, destination, san='', move=None):
    try:
        if san:
            result = board.parse_san(san)
        elif isinstance(move, chess.Move):
            result = move
        else:
            piece = board.piece_at(source)
            if piece is None or (piece.piece_type == chess.PAWN and chess.square_rank(destination) in (0,7)):
                return None  # The promotion choice is not encoded by from/to.
            result = chess.Move(source, destination)
        if result.from_square != source or result.to_square != destination:
            return None
        return result if result in board.legal_moves else None
    except (ValueError, TypeError, IndexError):
        return None


def hint_candidates(board, arrow):
    moves, seen = [], set()
    lines = getattr(arrow,'lines',()) or ()
    main = _legal_move(board, getattr(arrow,'from_sq',-1), getattr(arrow,'to_sq',-1), getattr(arrow,'san',''))
    if not lines and main is not None:
        return [(0,main)]
    for rank,row in enumerate(lines):
        if not isinstance(row,(tuple,list)) or len(row) < 3:
            continue
        move = _legal_move(board, row[0], row[1], row[2])
        if move is not None and move not in seen:
            moves.append((rank,move));seen.add(move)
    return moves


def _number(value):
    return isinstance(value, Real) and not isinstance(value,bool) and math.isfinite(value)


def _fresh(board, arrow, live):
    if live is None or getattr(live,'fen',None) != board.fen() or getattr(live,'error',''):
        return False
    if not _number(getattr(live,'depth',None)) or live.depth < MIN_DEPTH:
        return False
    if not any(getattr(live,name,False) for name in ('settled','done','final')):
        return False
    source = getattr(live,'source','') or getattr(live,'hint_source','')
    if source not in ('','stockfish','stockfish-fallback'):
        return False
    if getattr(live,'human_policy',None):
        return False
    if getattr(arrow,'human',False) and source != 'stockfish' and getattr(arrow,'human_model','') not in ('stockfish-fallback',):
        # A Human-mode LiveInfo without an explicit Stockfish source may carry
        # a model ranking. EngineResult with real Line PVs is separately typed.
        if not all(hasattr(line,'move') and hasattr(line,'pv') for line in getattr(live,'lines',())):
            return False
    arrow_key = getattr(arrow,'key',getattr(arrow,'_panel_position_key',None))
    return arrow_key is None or arrow_key == getattr(live,'key',None)


def _evaluations(board, live):
    sign = 1 if board.turn == chess.WHITE else -1
    rows = []
    for line in getattr(live,'lines',()) or ():
        cp = getattr(line,'cp',None)
        if not _number(cp):
            rows.append(None);continue
        copy = board.copy(stack=False)
        pv = []
        engine_line = hasattr(line,'move') and hasattr(line,'pv')
        sequence = (getattr(line,'pv',()) or (line.move,)) if engine_line else getattr(line,'sans',())
        if not isinstance(sequence,(tuple,list)) or not sequence:
            rows.append(None);continue
        try:
            for item in sequence[:12]:
                move = item if isinstance(item,chess.Move) else copy.parse_san(item)
                if move not in copy.legal_moves:
                    raise ValueError('Illegal PV')
                pv.append(move);copy.push(move)
            if engine_line and pv[0] != line.move:
                raise ValueError('PV root differs from evaluated move')
            if not engine_line:
                white_bottom = getattr(live,'white_bottom',None)
                if not isinstance(white_bottom,bool):
                    raise ValueError('Missing evaluation POV')
                cp *= 1 if white_bottom else -1
            rows.append((pv[0], float(cp)*sign, tuple(pv)))
        except (ValueError,TypeError,IndexError):
            rows.append(None)
    return rows


def _material(board, color):
    return sum(value*(len(board.pieces(piece,color))-len(board.pieces(piece,not color)))
               for piece,value in VALUES.items())


def _expectation(cp, ply):
    # Pin an explicitly supported public Stockfish WDL model and use the same
    # root ply for every variation. A 100cp loss in a draw is not a 100cp loss
    # in an already overwhelmingly won game.
    return chess.engine.Cp(round(cp)).wdl(model='sf16',ply=ply).expectation()


def _sacrifice(board, move, pv):
    """Prove a material concession in the actual legal engine continuation.

    Merely landing on an attacked square does not qualify. Track the actual
    moved piece until it is taken (within six plies): >=2 pawns conceded then,
    with >=1 pawn still conceded through two own continuations. A winning exchange or an
    immediately recovered piece is not classified as a sacrifice.
    """
    piece = board.piece_at(move.from_square)
    if piece is None or VALUES[piece.piece_type] < 300 or len(pv) < 3 or pv[0] != move:
        return False
    color = board.turn
    baseline = _material(board,color)
    copy = board.copy(stack=False)
    tracked, taken, continuations = move.from_square, False, 0
    for index, step in enumerate(pv):
        if step not in copy.legal_moves:
            return False
        mover = copy.turn
        accepted = False
        if not taken and mover != color and step.to_square == tracked and copy.is_capture(step):
            if index >= 6:
                return False
            taken = True
            accepted = True
        elif not taken and mover == color and step.from_square == tracked:
            tracked = step.to_square
        copy.push(step)
        if accepted and _material(copy,color)-baseline > -SACRIFICE_CP:
            return False
        if taken and mover == color:
            continuations += 1
            if _material(copy,color)-baseline > -100:
                return False
            if copy.is_checkmate():
                return True  # A proven mating finish is stronger than waiting two moves.
    return taken and continuations >= 2 and _material(copy,color)-baseline <= -100


def classify_moves(board, arrow, live, book=None):
    """Return (original zero-based rank, destination, kind) with evidence only."""
    if not isinstance(board,chess.Board) or not board.is_valid() or board.is_game_over(claim_draw=False) or arrow is None:
        return ()
    if getattr(arrow,'premove_on',''):
        return ()  # Its hypothetical future board/PV is absent from this API.
    candidates = hint_candidates(board,arrow)
    if not candidates:
        return ()
    theory = _book_moves(board,book)
    rows = _evaluations(board,live) if _fresh(board,arrow,live) else []
    first = rows[0] if rows else None
    scores = {}
    for row in rows:
        if row is not None:
            scores.setdefault(row[0],row)
    global_rows = rows[:3]
    global_valid = (len(global_rows)==3 and all(row is not None for row in global_rows)
                    and len({row[0] for row in global_rows})==3
                    and global_rows[0][1]>=global_rows[1][1]>=global_rows[2][1])
    legal_count = board.legal_moves.count()
    output = []
    for rank,move in candidates:
        kind = None
        if move.uci() in theory:
            kind = 'book'
        elif legal_count == 1:
            kind = 'forced'
        elif first is not None and move in scores:
            _, value, pv = scores[move]
            best = first[1]
            best_expectation = _expectation(best,board.ply())
            second_expectation = _expectation(global_rows[1][1],board.ply()) if global_valid else None
            if (global_valid and getattr(live,'depth',0)>=SPECIAL_DEPTH and move==first[0]
                    and value>=0 and global_rows[1][1]<300 and second_expectation<.90
                    and _sacrifice(board,move,pv)):
                kind = 'brilliant'
            elif abs(value) >= 9000 or abs(best) >= 9000:
                kind = 'best' if move == first[0] else None
            else:
                loss = max(0.0,best_expectation-_expectation(value,board.ply()))
                if (global_valid and getattr(live,'depth',0)>=SPECIAL_DEPTH and move==first[0]
                      and best>=-50 and best-global_rows[1][1]>=GREAT_GAP_CP
                      and best_expectation-second_expectation>=.10):
                    kind = 'great'
                elif move==first[0] or value==best:
                    kind = 'best'
                else:
                    kind = next(label for limit,label in ((.02,'excellent'),(.05,'good'),
                                (.10,'inaccuracy'),(.20,'mistake'),(float('inf'),'blunder')) if loss<=limit)
        if kind is not None:
            output.append((rank,move.to_square,kind))
    return tuple(output)
