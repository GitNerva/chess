"""Export the CSSLab Maia 3 23M move head to ONNX and verify it against PyTorch.

Put the pinned upstream Maia 3 repository on the build Python's import path.
Pass the original checkpoint and the destination ONNX file.
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch
from maia3.models import MAIA3Model
from maia3.uci import parse_args


class PolicyHead(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, tokens, elo_self, elo_oppo):
        return self.model(tokens, elo_self, elo_oppo)[0]


class ExportableRMSNorm(torch.nn.RMSNorm):
    def forward(self, value):
        epsilon = self.eps if self.eps is not None else torch.finfo(value.dtype).eps
        return value * torch.rsqrt(value.square().mean(dim=-1, keepdim=True) + epsilon) * self.weight


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoint', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    with args.checkpoint.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != (
            'bce6cd1af5f0399ac7eed33fabb7a6a2ef6193662c2740f262bf93af7bfb3569'
        ):
            raise ValueError('Checkpoint does not match the pinned CSSLab Maia 3 23M release')

    torch.set_num_threads(2)
    cfg = parse_args(['--model', 'maia3-23m', '--device', 'cpu', '--no-use-amp'])
    model = MAIA3Model(cfg)
    checkpoint = torch.load(args.checkpoint, map_location='cpu', weights_only=True)
    state = checkpoint.get('model_state_dict', checkpoint)
    model.load_state_dict({key.replace('smolgen', 'gab'): value for key, value in state.items()})
    policy = PolicyHead(model).eval()
    export_model = MAIA3Model(cfg).eval()
    export_model.load_state_dict(model.state_dict())
    for layer in export_model.modules():
        if isinstance(layer, torch.nn.RMSNorm):
            layer.__class__ = ExportableRMSNorm
    sample = torch.zeros((1, 64, 12 * cfg.history), dtype=torch.float32)
    rating = torch.tensor([1500], dtype=torch.int64)
    inputs = ('tokens', 'elo_self', 'elo_oppo')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with torch.inference_mode():
        torch.onnx.export(
            PolicyHead(export_model).eval(), (sample, rating, rating), str(args.output),
            input_names=list(inputs), output_names=['policy'], opset_version=17, dynamo=False,
        )
        onnx.checker.check_model(str(args.output))
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        session = ort.InferenceSession(str(args.output), opts, providers=['CPUExecutionProvider'])
        rng = np.random.default_rng(5)
        delta = 0.0
        for self_elo, oppo_elo in ((1000, 1400), (1700, 1700), (2500, 2300)):
            tokens = torch.from_numpy(
                np.eye(13, dtype=np.float32)[rng.integers(0, 13, (1, 64, cfg.history))]
                [..., :12].reshape(sample.shape)
            )
            values = (tokens, torch.tensor([self_elo]), torch.tensor([oppo_elo]))
            expected = policy(*values).numpy()
            actual, = session.run(['policy'], {name: value.numpy() for name, value in zip(inputs, values)})
            np.testing.assert_allclose(actual, expected, atol=1e-4, rtol=1e-4)
            delta = max(delta, float(np.max(np.abs(actual - expected))))
    print(json.dumps({'torch': torch.__version__, 'onnx': onnx.__version__,
                      'onnxruntime': ort.__version__, 'max_logit_difference': delta}))


if __name__ == '__main__':
    main()
