"""Compare Paddle inference vs converted ONNX outputs on random inputs."""
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
import paddle.inference as pi

M = Path(__file__).resolve().parents[2] / "models"
shapes = {"rec": [(1, 3, 48, 320), (1, 3, 48, 800)], "det": [(1, 3, 640, 640), (1, 3, 960, 736)]}
rng = np.random.default_rng(0)
for name in sys.argv[1:] or ["PP-OCRv5_server_rec", "PP-OCRv5_mobile_rec", "PP-OCRv5_server_det", "PP-OCRv5_mobile_det"]:
    src = M / "src" / name
    cfg = pi.Config(str(src / "inference.json"), str(src / "inference.pdiparams"))
    cfg.disable_gpu()
    cfg.disable_glog_info()
    pred = pi.create_predictor(cfg)
    sess = ort.InferenceSession(str(M / f"{name}.onnx"), providers=["CPUExecutionProvider"])
    for shp in shapes["rec" if "rec" in name else "det"]:
        x = rng.uniform(-1, 1, shp).astype(np.float32)
        h = pred.get_input_handle(pred.get_input_names()[0])
        h.reshape(shp)
        h.copy_from_cpu(x)
        pred.run()
        a = pred.get_output_handle(pred.get_output_names()[0]).copy_to_cpu()
        b = sess.run(None, {sess.get_inputs()[0].name: x})[0]
        extra = ""
        if "rec" in name:
            extra = f" argmax agreement {np.mean(a.argmax(-1) == b.argmax(-1)) * 100:.2f}%"
        print(f"{name} {shp} out {a.shape} max|diff| {np.abs(a - b).max():.2e}{extra}")
