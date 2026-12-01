# Shared helpers for tools/roadnet: load road masks, thin them, turn them into a graph of crossings and road pieces.
# Needs only numpy, opencv-python and Pillow (no scikit-image, no networkx), so it runs in C:\dev\phop-yolo-env as is.
import heapq, json, math
from pathlib import Path

import cv2
import numpy as np

ROAD = {"road"}                                   # classes that are roads
WALK_AREA = {"road", "open"}                      # classes a person can walk on
BLOCKING = {"building", "booth", "lift", "pillar", "seating", "water", "panel"}  # cannot walk through


# ---------------------------------------------------------------- loading masks

def _poly_mask(w, h, polys):
    m = np.zeros((h, w), np.uint8)
    for p in polys:
        if p and len(p) >= 3:
            cv2.fillPoly(m, [np.array(p, np.int32).reshape(-1, 1, 2)], 1)
    return m


def load_mask(path, classes=ROAD, min_score=0.0):
    """A road mask (0/1, HxW) from one of:
       * a PNG/JPG mask: any pixel brighter than 127 counts as road
       * <stem>.json from review_prep.py: the model's items of the given classes (score >= min_score)
       * <stem>.answers.json from the keyboard review: the person's truth (kept, re-labelled and hand-drawn items)
    """
    p = Path(path)
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
        g = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
        return (g > 127).astype(np.uint8)
    if p.name.endswith(".answers.json"):
        return truth_mask(p, classes)
    d = json.loads(p.read_text(encoding="utf-8"))
    polys = [i["poly"] for i in d["items"] if i["cls"] in classes and i.get("score", 1) >= min_score]
    return _poly_mask(d["w"], d["h"], polys)


def truth_mask(answers_path, classes=ROAD):
    """The person's answer: model items marked correct (or re-labelled into these classes) plus items they drew."""
    a_path = Path(answers_path)
    stem = a_path.name[: -len(".answers.json")]
    d = json.loads((a_path.parent / f"{stem}.json").read_text(encoding="utf-8"))
    a = json.loads(a_path.read_text(encoding="utf-8"))
    items = {str(i["id"]): i for i in d["items"]}
    polys = []
    for k, v in a.get("verdicts", {}).items():
        it = items.get(k)
        if not it:
            continue
        cls = it["cls"] if v.get("v") == "ok" else v.get("cls") if v.get("v") != "del" else None
        if cls in classes:
            polys.append(it["poly"])
    for x in a.get("added", []):
        if x.get("cls") in classes:
            polys.append(x.get("poly") or x.get("pts") or x.get("points"))
    return _poly_mask(d["w"], d["h"], polys)


def free_space_mask(review_json, min_score=0.4):
    """For booth / stall maps where walkways are not drawn: inside the map area, everything that is not blocked."""
    d = json.loads(Path(review_json).read_text(encoding="utf-8"))
    w, h = d["w"], d["h"]
    maps = [i["poly"] for i in d["items"] if i["cls"] == "map" and i.get("score", 1) >= min_score]
    area = _poly_mask(w, h, maps) if maps else np.ones((h, w), np.uint8)
    block = _poly_mask(w, h, [i["poly"] for i in d["items"] if i["cls"] in BLOCKING and i.get("score", 1) >= min_score])
    block = cv2.dilate(block, np.ones((5, 5), np.uint8))  # keep a small gap between neighbouring stalls closed
    return (area & (1 - block)).astype(np.uint8)


# ---------------------------------------------------------------- cleaning and thinning

def clean(mask, close_px=5, min_area=150):
    """Join hairline gaps, drop specks."""
    m = mask.astype(np.uint8)
    if close_px > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (close_px, close_px))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    keep = np.zeros(n, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= min_area
    return keep[lab].astype(np.uint8)


def thin(m):
    """Zhang-Suen thinning of a 0/1 mask, vectorised."""
    s = np.pad(m.astype(np.uint8), 1)
    while True:
        changed = False
        for step in (0, 1):
            P2, P3, P4 = s[:-2, 1:-1], s[:-2, 2:], s[1:-1, 2:]
            P5, P6, P7 = s[2:, 2:], s[2:, 1:-1], s[2:, :-2]
            P8, P9 = s[1:-1, :-2], s[:-2, :-2]
            nb = [P2, P3, P4, P5, P6, P7, P8, P9]
            B = sum(x.astype(np.int32) for x in nb)
            seq = nb + [P2]
            A = sum(((seq[i] == 0) & (seq[i + 1] == 1)).astype(np.int32) for i in range(8))
            c = s[1:-1, 1:-1] == 1
            if step == 0:
                cond = (P2 * P4 * P6 == 0) & (P4 * P6 * P8 == 0)
            else:
                cond = (P2 * P4 * P8 == 0) & (P2 * P6 * P8 == 0)
            rm = c & (B >= 2) & (B <= 6) & (A == 1) & cond
            if rm.any():
                s[1:-1, 1:-1][rm] = 0
                changed = True
        if not changed:
            return s[1:-1, 1:-1]


# ---------------------------------------------------------------- skeleton -> graph

_NB = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
_RING = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]  # N, NE, E, SE, S, SW, W, NW


def skeleton_graph(skel, spur_px=12, merge_px=6):
    """Turn a 1-pixel skeleton into {"nodes": [{id,x,y,deg}], "edges": [{a,b,len,pts}]}.
    Nodes are crossings (3+ neighbours) and dead ends; edges follow the skeleton between them.
    Spurs shorter than spur_px (thinning whiskers) are removed; crossings closer than merge_px become one node."""
    sk = skel.astype(np.uint8)
    h, w = sk.shape
    pad = np.pad(sk, 1)
    ring = [pad[1 + dy:h + 1 + dy, 1 + dx:w + 1 + dx] for dy, dx in _RING]
    # crossing number: how many separate branches leave this pixel (a staircase step is still 2, not 3)
    trans = sum(((ring[i] == 0) & (ring[(i + 1) % 8] == 1)).astype(np.int32) for i in range(8))
    count = sum(r.astype(np.int32) for r in ring)
    special = (sk == 1) & ((trans >= 3) | (trans == 1) & (count <= 2) | (count == 1))

    # crossings drawn as small pixel clusters become one node each
    n_lab, lab = cv2.connectedComponents(special.astype(np.uint8), connectivity=8)
    node_of = {}
    nodes = []
    for k in range(1, n_lab):
        ys, xs = np.nonzero(lab == k)
        nid = len(nodes)
        nodes.append({"id": nid, "x": float(xs.mean()), "y": float(ys.mean())})
        for y, x in zip(ys, xs):
            node_of[(y, x)] = nid

    def nbrs(y, x):
        # straight neighbours first, so a staircase line is followed pixel by pixel instead of cutting corners
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            yy, xx = y + dy, x + dx
            if 0 <= yy < h and 0 <= xx < w and sk[yy, xx]:
                yield yy, xx

    edges, visited, direct = [], set(), set()
    for (y0, x0), a in list(node_of.items()):
        for q in nbrs(y0, x0):
            if q in node_of:
                b = node_of[q]
                if b != a and (min(a, b), max(a, b)) not in direct:
                    direct.add((min(a, b), max(a, b)))
                    edges.append({"a": a, "b": b, "pts": [[x0, y0], [q[1], q[0]]]})
                continue
            if q in visited:
                continue
            visited.add(q)
            path, prev, cur, b = [(y0, x0), q], (y0, x0), q, None
            while True:
                cands = [r for r in nbrs(*cur) if r != prev]
                ends = [r for r in cands if r in node_of and not (r == (y0, x0) and len(path) <= 3)]
                if ends:
                    path.append(ends[0])
                    b = node_of[ends[0]]
                    break
                nxt = [r for r in cands if r not in node_of and r not in visited]
                if not nxt:
                    break
                prev, cur = cur, nxt[0]
                visited.add(cur)
                path.append(cur)
            if b is None:  # ran out (should not happen on a clean skeleton): end the piece with a new node
                b = len(nodes)
                nodes.append({"id": b, "x": float(cur[1]), "y": float(cur[0])})
            edges.append({"a": a, "b": b, "pts": [[int(x), int(y)] for y, x in path]})

    # loops that touch no node at all (a ring road drawn alone)
    covered = np.zeros_like(sk)
    for e in edges:
        for x, y in e["pts"]:
            covered[y, x] = 1
    rest = (sk == 1) & (covered == 0) & ~special
    n_r, lab_r = cv2.connectedComponents(rest.astype(np.uint8), connectivity=8)
    for k in range(1, n_r):
        ys, xs = np.nonzero(lab_r == k)
        if len(ys) < spur_px:
            continue
        nid = len(nodes)
        nodes.append({"id": nid, "x": float(xs[0]), "y": float(ys[0])})
        edges.append({"a": nid, "b": nid, "pts": [[int(x), int(y)] for y, x in zip(ys, xs)]})

    for e in edges:
        e["len"] = _plen(e["pts"])
    g = {"nodes": nodes, "edges": edges}
    g = _merge_close(g, merge_px)
    g = _prune_spurs(g, spur_px)
    return _renumber(g)


def _plen(pts):
    return float(sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)))


def _degrees(g):
    d = {n["id"]: 0 for n in g["nodes"]}
    for e in g["edges"]:
        d[e["a"]] += 1
        d[e["b"]] += 1
    return d


def _prune_spurs(g, spur_px):
    for _ in range(3):
        d = _degrees(g)
        drop = [i for i, e in enumerate(g["edges"]) if e["a"] != e["b"] and e["len"] < spur_px and
                ((d[e["a"]] == 1 and d[e["b"]] >= 3) or (d[e["b"]] == 1 and d[e["a"]] >= 3))]
        if not drop:
            break
        g["edges"] = [e for i, e in enumerate(g["edges"]) if i not in set(drop)]
    used = {e["a"] for e in g["edges"]} | {e["b"] for e in g["edges"]}
    g["nodes"] = [n for n in g["nodes"] if n["id"] in used]
    return g


def _merge_close(g, merge_px):
    parent = {n["id"]: n["id"] for n in g["nodes"]}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for e in g["edges"]:
        if e["a"] != e["b"] and e["len"] <= merge_px:
            parent[find(e["a"])] = find(e["b"])
    groups = {}
    for n in g["nodes"]:
        groups.setdefault(find(n["id"]), []).append(n)
    nodes = []
    for root, ns in groups.items():
        nodes.append({"id": root, "x": sum(n["x"] for n in ns) / len(ns), "y": sum(n["y"] for n in ns) / len(ns)})
    edges = []
    for e in g["edges"]:
        a, b = find(e["a"]), find(e["b"])
        if a == b and e["len"] <= merge_px:
            continue
        edges.append({**e, "a": a, "b": b})
    return {"nodes": nodes, "edges": edges}


def _renumber(g):
    ids = {n["id"]: i for i, n in enumerate(g["nodes"])}
    d = _degrees(g)
    nodes = [{"id": ids[n["id"]], "x": round(n["x"], 1), "y": round(n["y"], 1), "deg": d[n["id"]]} for n in g["nodes"]]
    edges = [{"id": i, "a": ids[e["a"]], "b": ids[e["b"]], "len": round(e["len"], 1), "pts": e["pts"]} for i, e in enumerate(g["edges"])]
    return {"nodes": nodes, "edges": edges}


def road_width(m, skel):
    """Typical road width in pixels (twice the distance from the centre line to the edge)."""
    if not skel.any():
        return 0.0
    dt = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, 3)
    return float(2 * np.median(dt[skel == 1]))


def mask_to_graph(mask, close_px=5, min_area=150, spur_px=None, merge_px=None):
    """Mask -> graph. Spur and merge distances default to the road width, so wide and thin roads both come out clean."""
    m = clean(mask, close_px, min_area)
    sk = thin(m)
    wd = road_width(m, sk)
    spur = spur_px if spur_px is not None else max(12, 1.5 * wd)
    merge = merge_px if merge_px is not None else max(6, 1.5 * wd)
    return skeleton_graph(sk, spur, merge), m


def densify(g, step=40):
    """Split every road piece into pieces of about `step` pixels, so points along roads (not only crossings) become nodes.
    Crossings and dead ends keep their deg; the new in-between nodes have deg 2."""
    nodes = [dict(n) for n in g["nodes"]]
    nid = max([n["id"] for n in nodes], default=-1) + 1
    edges = []
    for e in g["edges"]:
        pts = e["pts"]
        if e["len"] <= step * 1.5 or e["a"] == e["b"]:
            edges.append(dict(e)); continue
        k = int(e["len"] // step)
        targets = [e["len"] * i / k for i in range(1, k)]
        acc, cut, ti = 0.0, [0], 0
        for i in range(1, len(pts)):
            acc += math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            while ti < len(targets) and acc >= targets[ti]:
                cut.append(i); ti += 1
        cut.append(len(pts) - 1)
        prev = e["a"]
        for j in range(1, len(cut)):
            seg = pts[cut[j - 1]:cut[j] + 1]
            if j == len(cut) - 1:
                b = e["b"]
            else:
                b = nid; nid += 1
                nodes.append({"id": b, "x": float(seg[-1][0]), "y": float(seg[-1][1]), "deg": 2})
            edges.append({"id": len(edges), "a": prev, "b": b, "len": _plen(seg), "pts": seg})
            prev = b
    for i, e in enumerate(edges):
        e["id"] = i
    return {"nodes": nodes, "edges": edges}


# ---------------------------------------------------------------- shortest paths

def adjacency(g):
    adj = {n["id"]: [] for n in g["nodes"]}
    for e in g["edges"]:
        if e["a"] == e["b"]:
            continue
        adj[e["a"]].append((e["b"], e["len"], e["id"]))
        adj[e["b"]].append((e["a"], e["len"], e["id"]))
    return adj


def dijkstra(adj, src, dst=None):
    dist, prev = {src: 0.0}, {}
    q = [(0.0, src)]
    while q:
        d, u = heapq.heappop(q)
        if d > dist.get(u, 1e18):
            continue
        if u == dst:
            break
        for v, wgt, eid in adj[u]:
            nd = d + wgt
            if nd < dist.get(v, 1e18):
                dist[v], prev[v] = nd, (u, eid)
                heapq.heappush(q, (nd, v))
    return dist, prev


def path_nodes(prev, src, dst):
    if dst != src and dst not in prev:
        return None
    out = [(dst, None)]
    while out[-1][0] != src:
        u, eid = prev[out[-1][0]]
        out[-1] = (out[-1][0], eid)
        out.append((u, None))
    return list(reversed(out))  # [(node, edge used to arrive)]


def nearest_node(g, x, y):
    best, bd = None, 1e18
    for n in g["nodes"]:
        d = (n["x"] - x) ** 2 + (n["y"] - y) ** 2
        if d < bd:
            best, bd = n["id"], d
    return best, math.sqrt(bd)


# ---------------------------------------------------------------- drawing

def draw_graph(base_bgr, g, edge_col=(40, 110, 230), node_col=(0, 0, 200), thick=3):
    im = base_bgr.copy()
    for e in g["edges"]:
        cv2.polylines(im, [np.array(e["pts"], np.int32).reshape(-1, 1, 2)], False, edge_col, thick, cv2.LINE_AA)
    for n in g["nodes"]:
        if n.get("deg") == 2:  # in-between points and bends: not worth a dot
            continue
        r = 6 if n["deg"] >= 3 else 4
        col = node_col if n["deg"] >= 3 else (0, 150, 0)
        cv2.circle(im, (int(n["x"]), int(n["y"])), r, col, -1, cv2.LINE_AA)
    return im


def read_image(path):
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def write_image(path, im):
    ext = Path(path).suffix or ".png"
    ok, buf = cv2.imencode(ext, im, [cv2.IMWRITE_JPEG_QUALITY, 90] if ext.lower() in (".jpg", ".jpeg") else [])
    if ok:
        buf.tofile(str(path))
