# P1: score a road network by "can you get from A to B", not by how many pixels overlap. Local only.
# mAP can be 0.9 while roads are broken into pieces; this score drops as soon as a road is cut.
#
# Usage, one picture:
#   python tools/roadnet/connectivity.py <outDir> <truth> <pred> [--image pic.jpg] [--pairs 300] [--tol 25]
# Usage, a whole review folder (every <stem>.answers.json that has a matching <stem>.json in predDir):
#   python tools/roadnet/connectivity.py <outDir> --batch <reviewDir> <predDir> [--image-dir dir]
# <truth> / <pred>: a mask picture, a model .json (review_prep.py / predict_json.py) or a person's .answers.json.
#
# How it scores: pick random pairs of places on the true road network that are connected in truth.
#   * "沒抓到"  one end has no predicted road within --tol pixels
#   * "斷掉"    both ends are on predicted roads, but the predicted network does not join them
#   * "繞遠路"  joined, but the predicted route is much longer than the true one
# 走得通 = joined at all. 路網分數 (0-100) also takes off points for detours (the APLS idea from road-extraction research).
import argparse, json, math, random, sys
from pathlib import Path
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cv2
import numpy as np
import roadlib as gl


def components(g):
    adj = gl.adjacency(g)
    comp, k = {}, 0
    for n in adj:
        if n in comp:
            continue
        stack = [n]; comp[n] = k
        while stack:
            u = stack.pop()
            for v, _, _ in adj[u]:
                if v not in comp:
                    comp[v] = k; stack.append(v)
        k += 1
    return comp


def score_one(truth_mask, pred_mask, pairs=300, tol=25, seed=0, step=40):
    gt0, _ = gl.mask_to_graph(truth_mask)
    gp0, _ = gl.mask_to_graph(pred_mask) if pred_mask.any() else ({"nodes": [], "edges": []}, None)
    # points every `step` pixels along every road, so a missing road is noticed even when both its ends are crossings
    gt, gp = gl.densify(gt0, step), gl.densify(gp0, step / 2)
    rnd = random.Random(seed)
    comp_t = components(gt)
    nodes_t = [n for n in gt["nodes"]]
    adj_t, adj_p = gl.adjacency(gt), gl.adjacency(gp)
    res = {"pairs": 0, "ok": 0, "missed": 0, "broken": 0, "detour": 0, "score_sum": 0.0}
    fails = []
    tries = 0
    cache_t, cache_p = {}, {}
    while res["pairs"] < pairs and tries < pairs * 20 and len(nodes_t) >= 2:
        tries += 1
        a, b = rnd.sample(nodes_t, 2)
        if comp_t[a["id"]] != comp_t[b["id"]]:
            continue
        if a["id"] not in cache_t:
            cache_t[a["id"]] = gl.dijkstra(adj_t, a["id"])[0]
        dt = cache_t[a["id"]].get(b["id"])
        if not dt or dt < 30:
            continue
        res["pairs"] += 1
        pa, da = gl.nearest_node(gp, a["x"], a["y"]) if gp["nodes"] else (None, 1e9)
        pb, db = gl.nearest_node(gp, b["x"], b["y"]) if gp["nodes"] else (None, 1e9)
        if da > tol or db > tol:
            res["missed"] += 1; fails.append((a, b, "missed")); continue
        if pa not in cache_p:
            cache_p[pa] = gl.dijkstra(adj_p, pa)[0]
        dp = cache_p[pa].get(pb)
        if dp is None:
            res["broken"] += 1; fails.append((a, b, "broken")); continue
        dp += da + db
        ratio = dp / dt
        s = max(0.0, 1.0 - abs(1.0 - ratio))
        res["ok"] += 1
        res["score_sum"] += s
        if ratio > 1.5:
            res["detour"] += 1; fails.append((a, b, "detour"))
    n = max(1, res["pairs"])
    summary = {
        "pairs": res["pairs"],
        "走得通%": round(100 * res["ok"] / n, 1),
        "路網分數": round(100 * res["score_sum"] / n, 1),
        "沒抓到": res["missed"], "斷掉": res["broken"], "繞遠路": res["detour"],
        "真實路口": sum(1 for x in gt["nodes"] if x["deg"] >= 3), "預測路口": sum(1 for x in gp["nodes"] if x["deg"] >= 3),
        "真實死路": sum(1 for x in gt["nodes"] if x["deg"] == 1), "預測死路": sum(1 for x in gp["nodes"] if x["deg"] == 1),
        "真實路網數": len(set(comp_t.values())), "預測路網數": len(set(components(gp).values())) if gp["nodes"] else 0,
    }
    summary["真實路口"] = sum(1 for x in gt0["nodes"] if x["deg"] >= 3); summary["預測路口"] = sum(1 for x in gp0["nodes"] if x["deg"] >= 3)
    summary["真實死路"] = sum(1 for x in gt0["nodes"] if x["deg"] == 1); summary["預測死路"] = sum(1 for x in gp0["nodes"] if x["deg"] == 1)
    return summary, gt0, gp0, fails


def draw(base, gt, gp, fails, summary, title):
    im = base.copy()
    im = gl.draw_graph(im, gt, edge_col=(190, 190, 190), node_col=(150, 150, 150), thick=7)
    im = gl.draw_graph(im, gp, edge_col=(220, 110, 30), node_col=(160, 60, 0), thick=2)
    col = {"missed": (0, 0, 230), "broken": (0, 120, 255), "detour": (200, 0, 200)}
    for a, b, why in fails[:40]:
        cv2.line(im, (int(a["x"]), int(a["y"])), (int(b["x"]), int(b["y"])), col[why], 1, cv2.LINE_AA)
        for p in (a, b):
            cv2.circle(im, (int(p["x"]), int(p["y"])), 5, col[why], 2, cv2.LINE_AA)
    cv2.rectangle(im, (0, 0), (im.shape[1], 44), (255, 255, 255), -1)
    cv2.putText(im, title, (6, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    line = f"reach {summary['走得通%']}%  score {summary['路網分數']}  missed {summary['沒抓到']}  broken {summary['斷掉']}  detour {summary['繞遠路']}"
    cv2.putText(im, line + "   (grey=truth, blue=pred, red=missed, orange=broken, purple=detour)", (6, 37),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    return im


def run(out, truth, pred, image=None, pairs=300, tol=25, min_score=0.0):
    tm = gl.load_mask(truth)
    pm = gl.load_mask(pred, min_score=min_score)
    if pm.shape != tm.shape:
        pm = cv2.resize(pm, (tm.shape[1], tm.shape[0]), interpolation=cv2.INTER_NEAREST)
    summary, gt, gp, fails = score_one(tm, pm, pairs, tol)
    stem = Path(truth).name.split(".")[0]
    if image:
        base = gl.read_image(image)
        base = cv2.resize(base, (tm.shape[1], tm.shape[0]))
        base = cv2.addWeighted(base, 0.35, np.full_like(base, 255), 0.65, 0)
    else:
        base = np.full((*tm.shape, 3), 255, np.uint8)
    gl.write_image(Path(out) / f"{stem}_connectivity.jpg", draw(base, gt, gp, fails, summary, f"{stem}: {Path(pred).name}"))
    return stem, summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("truth", nargs="?")
    ap.add_argument("pred", nargs="?")
    ap.add_argument("--batch", nargs=2, metavar=("REVIEW_DIR", "PRED_DIR"))
    ap.add_argument("--image")
    ap.add_argument("--image-dir")
    ap.add_argument("--pairs", type=int, default=300)
    ap.add_argument("--tol", type=int, default=25, help="how far (pixels) a predicted road may be from the true one")
    ap.add_argument("--min-score", type=float, default=0.0, help="ignore predicted roads below this score")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    jobs = []
    if a.batch:
        rv, pdir = Path(a.batch[0]), Path(a.batch[1])
        for f in sorted(rv.glob("*.answers.json")):
            stem = f.name[: -len(".answers.json")]
            p = pdir / f"{stem}.json"
            if p.exists():
                img = None
                for d in [Path(a.image_dir)] if a.image_dir else [rv]:
                    for ext in (".jpg", ".png", ".jpeg"):
                        if (d / f"{stem}{ext}").exists():
                            img = d / f"{stem}{ext}"; break
                jobs.append((f, p, img))
            else:
                print(f"skip {stem}: no {p.name} in {pdir}")
    else:
        if not (a.truth and a.pred):
            ap.error("give <truth> <pred>, or --batch <reviewDir> <predDir>")
        jobs.append((a.truth, a.pred, a.image))
    rows = {}
    for t, p, img in jobs:
        stem, summ = run(out, t, p, img, a.pairs, a.tol, a.min_score)
        rows[stem] = summ
        print(stem, json.dumps(summ, ensure_ascii=False))
    if len(rows) > 1:
        avg = {k: round(sum(r[k] for r in rows.values()) / len(rows), 1) for k in ("走得通%", "路網分數")}
        print("平均", json.dumps(avg, ensure_ascii=False))
        rows["_平均"] = avg
    (out / "connectivity.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
