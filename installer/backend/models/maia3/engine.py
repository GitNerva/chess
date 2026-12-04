# SPDX-License-Identifier: AGPL-3.0-only
"""Standalone CSSLab Maia 3 23M move predictor for ONNX Runtime.

Read one JSON request per line with FENs in chronological order and both Elo
ratings. Return a JSON object mapping legal UCI moves to their probabilities.
The board encoding and policy vocabulary follow CSSLab/maia3 at 1e13597.
"""
import json
import sys
from pathlib import Path

import chess
import numpy as np
import onnxruntime as ort


HISTORY = 8


def tokenize(board):
    if board.turn == chess.BLACK:
        board = board.mirror()
    tokens = np.zeros((64, 12), dtype=np.float32)
    for square, piece in board.piece_map().items():
        tokens[square, piece.piece_type - 1 + (0 if piece.color else 6)] = 1
    return tokens


def move_index(move, turn):
    start, end = move.from_square, move.to_square
    if turn == chess.BLACK:
        start, end = chess.square_mirror(start), chess.square_mirror(end)
    if move.promotion:
        promotion_order = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT)
        return 4096 + 32 * chess.square_file(start) + 4 * chess.square_file(end) + promotion_order.index(move.promotion)
    return 64 * start + end


def session(path):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    options.log_severity_level = 3
    return ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])


def policy(model, fens, elo_self, elo_oppo):
    boards = [chess.Board(fen) for fen in fens[-HISTORY:]]
    board = boards[-1]
    moves = list(board.legal_moves)
    if not moves:
        return {}
    history = [tokenize(previous) for previous in boards]
    history = [history[0]] * (HISTORY - len(history)) + history
    output, = model.run(['policy'], {
        'tokens': np.concatenate(history, axis=1)[None],
        'elo_self': np.array([elo_self], dtype=np.int64),
        'elo_oppo': np.array([elo_oppo], dtype=np.int64),
    })
    if output.shape != (1, 4352):
        raise ValueError(f'Unexpected Maia 3 policy shape {output.shape}')
    logits = output[0, [move_index(move, board.turn) for move in moves]].astype(np.float64)
    if not np.all(np.isfinite(logits)):
        raise ValueError('Non-finite Maia 3 policy')
    probabilities = np.exp(logits - logits.max())
    probabilities /= probabilities.sum()
    return {move.uci(): float(value) for move, value in zip(moves, probabilities)}


def main():
    model = session(Path(sys.argv[1]))
    for line in sys.stdin:
        try:
            result = {'policy': policy(model, **json.loads(line))}
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            result = {'error': str(exc)}
        print(json.dumps(result, allow_nan=False), flush=True)


if __name__ == '__main__':
    main()
