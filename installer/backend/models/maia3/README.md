# Maia 3 engines

ChessAnalyzer supports the CSSLab Maia 3 5M and 23M move policies. The engine runs in a
separate process and exchanges JSON lines with the application over pipes.
It uses the same model for blitz and rapid. It takes up to eight positions
from available game history and both player ratings. It runs locally on CPU.

The Maia 3 engine and the model are distributed under GNU AGPL v3. The
upstream source archive and original checkpoint are included here. The
releases are pinned to the following revisions.

- [CSSLab/maia3](https://github.com/CSSLab/maia3/tree/1e13597c42d4858b7cfd7cfdae01e297263364b2)
- [UofTCSSLab/Maia3-5M](https://huggingface.co/UofTCSSLab/Maia3-5M/tree/b6559de2398d7140b985f28fd2c19fb5e47ddabe)
- [UofTCSSLab/Maia3-23M](https://huggingface.co/UofTCSSLab/Maia3-23M/tree/51a0145a8178046f7de23119160b136672deeb2b)

`export_maia3.py` exports the move head and lowers RMSNorm to equivalent
ONNX operators. `engine.py` implements the upstream chess encoding and
legal-move mapping using NumPy and ONNX Runtime.

To reproduce the model, extract the upstream source archive and add its
repository root to `PYTHONPATH`. With PyTorch 2.15.0 CPU, ONNX 1.23.2,
ONNX Runtime 1.32.0 and python-chess installed, run
`python export_maia3.py maia3-23m.pt ../maia3-23m.onnx`.
For 5M, run `python export_maia3_5m.py maia3-5m.pt ../maia3-5m.onnx`.

Daniel Monroe, George Eilender, Philip Chalmers, Zhenwei Tang and Ashton
Anderson. [Chessformer: A Unified Architecture for Chess Modeling](https://openreview.net/forum?id=2ltBRzEHyd).
