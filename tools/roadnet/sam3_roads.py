# P2: ask SAM 3 for roads with words, no training. Local only (needs an NVIDIA GPU, CUDA 12.6+).
# SAM 3 needs its own Python 3.12 environment; do not install it into C:\dev\phop-yolo-env (it pins its own torch):
#   python -m venv C:\dev\phop-sam3-env
#   C:\dev\phop-sam3-env\Scripts\pip install torch==2.10.0 torchvision --index-url https://download.pytorch.org/whl/cu128
#   git clone https://github.com/facebookresearch/sam3.git C:\dev\sam3 && C:\dev\phop-sam3-env\Scripts\pip install -e C:\dev\sam3
#   C:\dev\phop-sam3-env\Scripts\pip install opencv-python
#   Ask for the weights at https://huggingface.co/facebook/sam3 , then: C:\dev\phop-sam3-env\Scripts\hf auth login
# Licence: SAM 3 uses Meta's own SAM Licence (not Apache-2.0). Read it before putting anything made with it into the product.
#
# Usage:
#   C:\dev\phop-sam3-env\Scripts\python.exe tools\roadnet\sam3_roads.py <outDir> <image> [<image>...]
#       [--prompts "road,path,walkway"] [--threshold 0.4]
# Writes, per picture:
#   <stem>_sam3_road.png   the road mask (white = road), ready for roadgraph.py and connectivity.py
#   <stem>_sam3_road.jpg   the mask over the picture, one colour per prompt, for judging by eye
#   <stem>_sam3_road.json  how many pieces each prompt found
# Other prompts worth trying the same way: "building", "water", "plaza", "tent".
import argparse, json, sys, time
from pathlib import Path
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")
import cv2
import numpy as np
from PIL import Image

COLOURS = [(40, 110, 230), (0, 170, 0), (200, 0, 200), (0, 160, 230), (230, 140, 0)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("images", nargs="+")
    ap.add_argument("--prompts", default="road,path,walkway")
    ap.add_argument("--threshold", type=float, default=0.4)
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    prompts = [p.strip() for p in a.prompts.split(",") if p.strip()]

    from sam3.model_builder import build_sam3_image_model
    from sam3.model.sam3_image_processor import Sam3Processor
    model = build_sam3_image_model()
    proc = Sam3Processor(model, confidence_threshold=a.threshold)

    for path in a.images:
        img = Image.open(path).convert("RGB")
        stem = Path(path).stem
        t0 = time.perf_counter()
        state = proc.set_image(img)
        union = np.zeros((img.height, img.width), np.uint8)
        over = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        over = cv2.addWeighted(over, 0.5, np.full_like(over, 255), 0.5, 0)
        counts = {}
        for k, prompt in enumerate(prompts):
            proc.reset_all_prompts(state)
            state = proc.set_text_prompt(prompt=prompt, state=state)
            masks = state.get("masks")
            n = 0 if masks is None else int(masks.shape[0])
            counts[prompt] = n
            if n:
                m = masks.reshape(n, img.height, img.width).any(0).cpu().numpy().astype(np.uint8)
                union |= m
                col = np.zeros_like(over); col[:] = COLOURS[k % len(COLOURS)]
                over = np.where(m[..., None] == 1, cv2.addWeighted(over, 0.45, col, 0.55, 0), over)
        ms = (time.perf_counter() - t0) * 1000
        cv2.imencode(".png", union * 255)[1].tofile(str(out / f"{stem}_sam3_road.png"))
        y = 20
        for k, prompt in enumerate(prompts):
            cv2.putText(over, f"{prompt}: {counts[prompt]}", (8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, COLOURS[k % len(COLOURS)], 2, cv2.LINE_AA)
            y += 22
        cv2.imencode(".jpg", over, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tofile(str(out / f"{stem}_sam3_road.jpg"))
        (out / f"{stem}_sam3_road.json").write_text(json.dumps({"stem": stem, "prompts": counts, "threshold": a.threshold,
                                                               "ms": round(ms)}, ensure_ascii=False), encoding="utf-8")
        print(stem, counts, f"{ms:.0f} ms")


if __name__ == "__main__":
    main()
