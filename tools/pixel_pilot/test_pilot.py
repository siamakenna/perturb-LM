import numpy as np
import pytest
from PIL import Image, PngImagePlugin
from search import fields, pixels, rank, score


def test_blind(tmp_path):
    x, _ = fields(21, 2)
    x = x[:, 0].astype(np.uint8)
    outputs = []
    for i in (0, 1):
        path = tmp_path / f"plate-{i}.png"
        meta = PngImagePlugin.PngInfo()
        meta.add_text("gene", f"example-{i}")
        Image.fromarray(x[0]).save(path, pnginfo=meta)
        outputs.append(rank(pixels(path), x[1:]))
    assert outputs[0] == outputs[1]
    with pytest.raises(ValueError, match="duplicate"):
        rank(x[0], x)
    with pytest.raises(ValueError, match="dimensions"):
        rank(x[0], x[1:, :-1])
    with pytest.raises(ValueError):
        rank(np.zeros_like(x[0]), x[1:])


def test_ties_and_missing():
    assert score(np.ones((2, 2)), np.array([0, 1]), np.array([1, 2])) == {
        "eligible": 1,
        "unsupported": 1,
        "top1": 0.5,
        "mAP": 0.5,
    }
