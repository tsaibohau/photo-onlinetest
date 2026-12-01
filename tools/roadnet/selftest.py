# Check that tools/roadnet works on this computer, using made-up maps only (no real pictures needed).
# Usage: python tools/roadnet/selftest.py <outDir>
# Expect: truth vs truth about 98 points; two small gaps still 100% reachable (detours only);
#         a missing diagonal road gives "沒抓到"; a cut single road gives "斷掉"; directions print a route.
import json, subprocess, sys
from pathlib import Path
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")
import cv2
import numpy as np

HERE = Path(__file__).resolve().parent


def make(out):
    W, H = 900, 640
    t = np.zeros((H, W), np.uint8)
    for x in (120, 420, 760): cv2.line(t, (x, 80), (x, 580), 1, 16)
    for y in (100, 330, 560): cv2.line(t, (120, y), (760, y), 1, 16)
    cv2.ellipse(t, (590, 330), (170, 120), 0, 180, 360, 1, 14)
    cv2.line(t, (420, 330), (760, 560), 1, 12)
    p = t.copy()
    cv2.rectangle(p, (260, 90), (275, 110), 0, -1)
    cv2.rectangle(p, (410, 430), (430, 445), 0, -1)
    pm = p.copy(); cv2.line(pm, (420, 330), (760, 560), 0, 14)
    line_t = np.zeros((400, 800), np.uint8); cv2.line(line_t, (50, 200), (750, 200), 1, 14); cv2.line(line_t, (400, 200), (400, 380), 1, 14)
    line_p = line_t.copy(); cv2.rectangle(line_p, (230, 185), (260, 215), 0, -1)
    for name, m in (("truth", t), ("pred_gaps", p), ("pred_missing", pm), ("line_truth", line_t), ("line_cut", line_p)):
        cv2.imwrite(str(out / f"{name}.png"), m * 255)
    img = np.full((H, W, 3), 235, np.uint8); img[t == 1] = (180, 200, 215)
    for x, y in [(200, 180), (520, 180), (200, 420), (560, 450)]:
        cv2.rectangle(img, (x, y), (x + 120, y + 90), (150, 120, 90), -1)
    cv2.imwrite(str(out / "map.png"), img)
    items = [{"id": 0, "cls": "map", "score": 0.9, "poly": [[20, 20], [880, 20], [880, 620], [20, 620]]}]
    for r in range(3):
        for c in range(5):
            x, y = 70 + c * 160, 70 + r * 180
            items.append({"id": len(items), "cls": "booth", "score": 0.8, "poly": [[x, y], [x + 110, y], [x + 110, y + 120], [x, y + 120]]})
    (out / "booths.json").write_text(json.dumps({"stem": "booths", "w": W, "h": H, "items": items}), encoding="utf-8")


def run(*args):
    r = subprocess.run([sys.executable, str(HERE / args[0]), *map(str, args[1:])], capture_output=True, text=True, encoding="utf-8")
    print(r.stdout.strip() or r.stderr.strip())


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "roadnet-selftest"); out.mkdir(parents=True, exist_ok=True)
    make(out)
    print("== 路網：校園型 =="); run("roadgraph.py", out, out / "truth.png", "--image", out / "map.png")
    print("== 路網：攤位圖（空白取中軸線） =="); run("roadgraph.py", out, out / "booths.json", "--mode", "free")
    for name in ("truth", "pred_gaps", "pred_missing"):
        print(f"== 連通性：正確答案 vs {name} =="); run("connectivity.py", out / name, out / "truth.png", out / f"{name}.png", "--image", out / "map.png")
    print("== 連通性：一條路被切斷 =="); run("connectivity.py", out / "line", out / "line_truth.png", out / "line_cut.png")
    print("== 導航指令 =="); run("directions.py", out / "truth_graph.json", 120, 330, 760, 100, "--image", out / "map.png", "--out", out / "route.jpg")
    print(f"結果圖在 {out}")


if __name__ == "__main__":
    main()
