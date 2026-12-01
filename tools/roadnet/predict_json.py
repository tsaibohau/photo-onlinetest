# Save the map detector's answers as .json (same format as review_prep.py), with roads kept from a lower score.
# Use it to score v8 (or any version) with connectivity.py. Local only.
# Usage:
#   C:\dev\phop-yolo-env\Scripts\python.exe tools\roadnet\predict_json.py <checkpoint.pth> <outDir> <image> [<image>...]
#       [--road-th 0.2] [--th 0.4]
# Set PHOP_QUERIES=300 as for the other tools (v4 and later).
# The output file name follows review_prep.py, so the keyboard-review answers of the same picture match by name.
import argparse, json, os, re, sys
from pathlib import Path
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")
import cv2
import numpy as np
from PIL import Image
from rfdetr import RFDETRSegNano

CLASSES = ["map", "building", "panel", "text", "icon", "booth", "lift", "pillar", "seating", "road", "open", "water"]


def outline(mask, box):
    if mask is not None:
        cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if cs:
            c = cv2.approxPolyDP(max(cs, key=cv2.contourArea), 1.5, True)
            if len(c) >= 3:
                return [[int(x), int(y)] for [[x, y]] in c]
    x0, y0, x1, y1 = [int(v) for v in box]
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("out")
    ap.add_argument("images", nargs="+")
    ap.add_argument("--th", type=float, default=0.4)
    ap.add_argument("--road-th", type=float, default=0.2)
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    nq = int(os.environ.get("PHOP_QUERIES", "100"))
    model = RFDETRSegNano(pretrain_weights=a.ckpt, resolution=576, **({"num_queries": nq, "num_select": nq} if nq != 100 else {}))
    for path in a.images:
        stem = re.sub(r"[^A-Za-z0-9_-]", "_", Path(path).stem)
        img = Image.open(path).convert("RGB")
        det = model.predict(img, threshold=min(a.th, a.road_th))
        names = det.data.get("class_name") if hasattr(det, "data") else None
        items = []
        for i in range(len(det)):
            cls = str(names[i]) if names is not None else CLASSES[int(det.class_id[i]) - 1]
            sc = float(det.confidence[i])
            if sc < (a.road_th if cls == "road" else a.th):
                continue
            items.append({"id": i, "cls": cls, "score": round(sc, 3), "box": [round(float(v), 1) for v in det.xyxy[i]],
                          "poly": outline(det.mask[i] if det.mask is not None else None, det.xyxy[i])})
        (out / f"{stem}.json").write_text(json.dumps({"stem": stem, "w": img.width, "h": img.height, "model": Path(a.ckpt).parent.name,
                                                      "road_th": a.road_th, "items": items}, ensure_ascii=False), encoding="utf-8")
        print(stem, len(items), "items,", sum(1 for x in items if x["cls"] == "road"), "roads")


if __name__ == "__main__":
    main()
