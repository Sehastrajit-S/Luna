"""Depth of a camera frame: Depth Anything V2 Small (ONNX, on the server's CPU, about 2 seconds)."""
from __future__ import annotations

import io

from server.config import DATA_DIR

DEPTH_MODEL = DATA_DIR / "models" / "depth" / "depth_anything_v2_small.onnx"
DEPTH_SIZE = (644, 364)          # width, height: multiples of 14 (the model's patch), 16:9
_MEAN, _STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
_depth_session = None


def _depth_model():
    global _depth_session
    if _depth_session is None:
        import onnxruntime as ort

        _depth_session = ort.InferenceSession(str(DEPTH_MODEL), providers=["CPUExecutionProvider"])
    return _depth_session


def depth_map(frame: bytes):
    """Relative inverse depth (larger = nearer) at DEPTH_SIZE, as a float32 array."""
    import numpy as np
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(frame))).convert("RGB").resize(DEPTH_SIZE, Image.Resampling.BICUBIC)
    x = (np.asarray(img, dtype=np.float32) / 255.0 - np.array(_MEAN, np.float32)) / np.array(_STD, np.float32)
    x = x.transpose(2, 0, 1)[None]
    model = _depth_model()
    return model.run(None, {model.get_inputs()[0].name: x})[0][0]
