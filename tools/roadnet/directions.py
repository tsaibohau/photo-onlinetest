# P5 prototype: directions the way people give them ("go straight, turn left at the 2nd crossing"), from a road network.
# Uses only who-connects-to-whom and left/right at each crossing, never metres, so it still works on maps not drawn to scale.
# Usage:
#   python tools/roadnet/directions.py <graph.json> <x1> <y1> <x2> <y2> [--landmarks names.json] [--image pic.jpg --out route.jpg]
# <graph.json> comes from roadgraph.py. Points are pixel positions on the picture (start, then destination).
# --landmarks: optional [{"name": "圖書館", "x": 410, "y": 220}, ...] (e.g. from OCR); the nearest one is mentioned at each turn.
import argparse, json, math, sys
from pathlib import Path
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cv2
import roadlib as gl

STRAIGHT, SLIGHT, SHARP = 30, 60, 150  # degrees


def heading(pts, from_end, look=15):
    """Direction of travel along a polyline near one end (unit vector), looking `look` pixels in."""
    seq = pts if not from_end else pts[::-1]
    x0, y0 = seq[0]
    for x, y in seq[1:]:
        if math.hypot(x - x0, y - y0) >= look:
            return (x - x0) / math.hypot(x - x0, y - y0), (y - y0) / math.hypot(x - x0, y - y0)
    x, y = seq[-1]
    d = math.hypot(x - x0, y - y0) or 1
    return (x - x0) / d, (y - y0) / d


def oriented(e, start_node, nodes):
    """Edge points ordered from start_node to the other end."""
    pts = e["pts"]
    sx, sy = nodes[start_node]["x"], nodes[start_node]["y"]
    if math.hypot(pts[0][0] - sx, pts[0][1] - sy) <= math.hypot(pts[-1][0] - sx, pts[-1][1] - sy):
        return pts
    return pts[::-1]


def turn_word(angle):
    a = abs(angle)
    if a < STRAIGHT:
        return "直走"
    side = "右" if angle > 0 else "左"   # picture y grows downwards, so a positive cross product is a right turn
    if a < SLIGHT:
        return f"靠{side}"
    if a < SHARP:
        return f"{side}轉"
    return "迴轉"


def directions(g, start, goal, landmarks=()):
    g = gl.densify(g, 20)  # so start and goal can sit in the middle of a road, not only at crossings
    nodes = {n["id"]: n for n in g["nodes"]}
    edges = {e["id"]: e for e in g["edges"]}
    s, _ = gl.nearest_node(g, *start)
    t, _ = gl.nearest_node(g, *goal)
    _, prev = gl.dijkstra(gl.adjacency(g), s, t)
    path = gl.path_nodes(prev, s, t)
    if path is None:
        return None, ["起點和終點不在同一個路網上（路斷掉了），需要補畫。"], g
    steps, passed = [], 0
    for i in range(1, len(path) - 1):
        node, e_in = path[i]
        e_out = path[i + 1][1]
        a_in = oriented(edges[e_in], path[i - 1][0], nodes)
        a_out = oriented(edges[e_out], node, nodes)
        hx, hy = heading(a_in, from_end=True)
        vx, vy = -hx, -hy  # arriving direction
        ox, oy = heading(a_out, from_end=False)
        ang = math.degrees(math.atan2(vx * oy - vy * ox, vx * ox + vy * oy))
        word = turn_word(ang)
        is_crossing = nodes[node]["deg"] >= 3
        if word == "直走":
            if is_crossing:
                passed += 1
            continue
        if not is_crossing:  # a bend with no other way to go: mention sharp ones, but it is not a crossing
            if word in ("左轉", "右轉", "迴轉"):
                steps.append(f"直走，經過 {passed} 個路口後順著路{word}" if passed else f"順著路{word}")
                passed = 0
            continue
        lm = ""
        if landmarks:
            n = nodes[node]
            near = min(landmarks, key=lambda L: (L["x"] - n["x"]) ** 2 + (L["y"] - n["y"]) ** 2)
            if math.hypot(near["x"] - n["x"], near["y"] - n["y"]) < 120:
                lm = f"（{near['name']}附近）"
        where = f"在第 {passed + 1} 個路口" if passed else "在下一個路口"
        steps.append(f"直走，{where}{word}{lm}" if passed else f"{where}{word}{lm}")
        passed = 0
    steps.append("直走到終點" if not passed else f"直走，經過 {passed} 個路口後到達終點")
    return path, steps, g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph")
    ap.add_argument("coords", nargs=4, type=float)
    ap.add_argument("--landmarks")
    ap.add_argument("--image")
    ap.add_argument("--out")
    a = ap.parse_args()
    g = json.loads(Path(a.graph).read_text(encoding="utf-8"))
    lms = json.loads(Path(a.landmarks).read_text(encoding="utf-8")) if a.landmarks else []
    path, steps, g = directions(g, a.coords[:2], a.coords[2:], lms)
    for i, s in enumerate(steps, 1):
        print(f"{i}. {s}")
    if a.out and path:
        import numpy as np
        base = gl.read_image(a.image) if a.image else np.full((int(max(n["y"] for n in g["nodes"])) + 40, int(max(n["x"] for n in g["nodes"])) + 40, 3), 255, np.uint8)
        im = gl.draw_graph(cv2.addWeighted(base, 0.5, np.full_like(base, 255), 0.5, 0), g, edge_col=(200, 200, 200), node_col=(150, 150, 150))
        edges = {e["id"]: e for e in g["edges"]}
        for _, eid in path:
            if eid is not None:
                cv2.polylines(im, [np.array(edges[eid]["pts"], np.int32).reshape(-1, 1, 2)], False, (0, 0, 230), 4, cv2.LINE_AA)
        for (x, y), c in ((a.coords[:2], (0, 160, 0)), (a.coords[2:], (0, 0, 200))):
            cv2.circle(im, (int(x), int(y)), 9, c, -1, cv2.LINE_AA)
        gl.write_image(a.out, im)


if __name__ == "__main__":
    main()
