# Chess Analyzer — reverse-engineered snapshot

Working copy and reverse-engineering notes for a Windows chess analysis application.
The tree contains both the extracted application sources and the full packaged
distribution (runtime, engines and neural-network models).

## Layout

| Path | Contents |
| --- | --- |
| `ChessAnalyzer.exe` | Original launcher executable |
| `backend/` | Extracted Python application (`app/`, `tools/`) plus `SECURITY-MANIFEST.txt`, a SHA-256 manifest of the distribution |
| `frontend/` | Overlay UI: board rendering, hints panel, controls, settings (HTML/CSS/JS) |
| `installer/` | Packaged build: `backend/` (app + embedded CPython runtime), Stockfish engines, Maia3 models |

### `backend/app`

Python modules for the analysis pipeline and UI bridge:

- `activation_gate.py`, `service.py`, `live.py` — startup, licensing and service wiring
- `analysis_session.py`, `quality_analysis.py`, `move_quality.py`, `hint_quality.py` — analysis logic
- `game_window.py`, `panel_board.py`, `panel_hints.py` — window and panel integration
- `core/` — compiled extensions (`.pyd`, CPython 3.12 x86-64) and Python stubs
- `win/`, `assets/` — platform helpers and resources

### `installer/backend`

- `runtime/` — embedded CPython 3.12 distribution with `numpy`, `onnxruntime`, `opencv`, …
- `engine/` — Stockfish builds (`avx2`, `sse41-popcnt`) and GPLv3 license
- `models/` — Maia3 ONNX models (`maia3-5m.onnx`, `maia3-23m.onnx`) and export scripts

## Notes

- Targets Windows x86-64; the bundled runtime is CPython 3.12.
- Several binaries exceed GitHub's 50 MB recommendation (largest ~92 MB). They are
  stored directly in the repository, not via Git LFS, so clones are large.
- `backend/SECURITY-MANIFEST.txt` lists the expected SHA-256 of each distributed file
  and can be used to verify the snapshot.
- This repository is a research/reference snapshot. Review the licenses of the bundled
  third-party components (Stockfish: GPLv3; Maia3: see `installer/backend/models/maia3/`)
  before redistributing.
