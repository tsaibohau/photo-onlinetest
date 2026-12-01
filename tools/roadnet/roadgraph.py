# P3: turn a road area into a road network (crossings + road pieces) and draw it over the picture. Local only.
# Usage:
#   python tools/roadnet/roadgraph.py <outDir> <source> [--image pic.jpg] [--mode roads|walk|free] [--min-score 0.2]
# <source> is one of:
#   a mask picture (white = road), e.g. from sam3_roads.py
#   <stem>.json from review_prep.py or predict_json.py (the model's answers)
#   <stem>.answers.json from the keyboard review (the person's answers)
# --mode roads  only the road class (default)
#        walk   road + open areas (plazas, courtyards)
#        free   booth / stall maps: everything inside the map that is not a building, booth, water ... (needs a model .json)
# Writes <stem>_graph.json and <stem>_graph.jpg.
import argparse, json, sys
from pathlib import Path
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cv2
import numpy as np
import roadlib as gl


def stem_of(p):
    n = Path(p).name
    for suf in (".answers.json", ".json"):
        if n.endswith(suf):
            return n[: -len(suf)]
    return Path(p).stem


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("source")
    ap.add_argument("--image")
    ap.add_argument("--mode", default="roads", choices=["roads", "walk", "free"])
    ap.add_argument("--min-score", type=float, default=0.0)
    ap.add_argument("--close", type=int, default=5, help="join gaps up to about this many pixels")
    ap.add_argument("--spur", type=int, default=None, help="drop dead-end whiskers shorter than this (default: 1.5 x road width)")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    stem = stem_of(a.source)

    if a.mode == "free":
        mask = gl.free_space_mask(a.source, max(a.min_score, 0.4))
    else:
        mask = gl.load_mask(a.source, gl.ROAD if a.mode == "roads" else gl.WALK_AREA, a.min_score)
    g, cleaned = gl.mask_to_graph(mask, close_px=a.close, spur_px=a.spur)

    crossings = sum(1 for n in g["nodes"] if n["deg"] >= 3)
    ends = sum(1 for n in g["nodes"] if n["deg"] == 1)
    n_comp, _ = cv2.connectedComponents(cleaned, connectivity=8)
    info = {"stem": stem, "mode": a.mode, "w": int(mask.shape[1]), "h": int(mask.shape[0]),
            "crossings": crossings, "dead_ends": ends, "pieces": len(g["edges"]), "separate_networks": n_comp - 1,
            "total_length_px": round(sum(e["len"] for e in g["edges"]), 1)}
    (out / f"{stem}_graph.json").write_text(json.dumps({**info, **g}, ensure_ascii=False), encoding="utf-8")

    if a.image:
        base = gl.read_image(a.image)
        base = cv2.resize(base, (mask.shape[1], mask.shape[0])) if base.shape[:2] != mask.shape else base
        base = cv2.addWeighted(base, 0.45, np.full_like(base, 255), 0.55, 0)
    else:
        base = np.full((*mask.shape, 3), 255, np.uint8)
    tint = base.copy(); tint[cleaned == 1] = (200, 225, 245)
    im = gl.draw_graph(cv2.addWeighted(base, 0.5, tint, 0.5, 0), g)
    cv2.rectangle(im, (0, 0), (im.shape[1], 26), (255, 255, 255), -1)
    cv2.putText(im, f"{stem}  crossings {crossings}  dead ends {ends}  pieces {len(g['edges'])}  networks {n_comp - 1}",
                (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    gl.write_image(out / f"{stem}_graph.jpg", im)
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
