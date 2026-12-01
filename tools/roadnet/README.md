# tools/roadnet：路網工具

依 `docs/plans/PhotoPath_完成計畫.md` 的 P1～P5 寫的工具。只在本機用，不部署。
真實地圖只在你的電腦上跑；這些工具不會上傳任何東西。

## 需要的環境

| 工具 | 環境 |
|---|---|
| `roadlib.py`、`roadgraph.py`、`connectivity.py`、`directions.py`、`selftest.py` | 只要 numpy、opencv-python、Pillow。`C:\dev\phop-yolo-env` 本來就有 |
| `predict_json.py` | `C:\dev\phop-yolo-env`（要 rfdetr） |
| `sam3_roads.py` | **另開一個環境** `C:\dev\phop-sam3-env`，安裝步驟寫在檔案開頭。不要裝進 phop-yolo-env |

先確認工具能動（只用合成圖，幾秒鐘）：

```
C:\dev\phop-yolo-env\Scripts\python.exe tools\roadnet\selftest.py C:\dev\phop-yolo-data\roadnet-selftest
```

應該看到：正確答案對自己約 98 分；兩個小缺口仍然 100% 走得通（只是繞路）；少一條斜路會出現「沒抓到」；一條路被切斷會出現「斷掉」；最後印出導航指令。

---

## P1：替第八版打「走不走得通」的分數

mAP 可以有 0.9，路卻斷成一段一段。這個分數只看「從 A 走到 B 走不走得通」：

- 在**正確答案**的路網上，每隔約 40 像素放一個點，隨機挑 300 對點。
- 每一對點檢查：
  - **沒抓到**：其中一點附近（`--tol`，預設 25 像素）沒有預測的路。
  - **斷掉**：兩點都有路，但預測的路網接不起來。
  - **繞遠路**：接得起來，但路線比真的長 1.5 倍以上。
- **走得通%**：接得起來的比例。
- **路網分數**（0～100）：再扣掉繞路的程度，也就是道路研究常用的 APLS 指標的簡化版。

步驟：

```
:: 1. 用第八版產生預測（路的門檻 0.2，跟你判斷最好的設定一樣）
set PHOP_QUERIES=300
C:\dev\phop-yolo-env\Scripts\python.exe tools\roadnet\predict_json.py runs\v8\checkpoint_best_ema.pth C:\dev\phop-yolo-data\roadnet-v8 <校園圖> <嘉義高中圖>

:: 2. 和你在鍵盤檢查介面標好的答案比（<reviewDir> 裡要有 <stem>.json 和 <stem>.answers.json）
C:\dev\phop-yolo-env\Scripts\python.exe tools\roadnet\connectivity.py C:\dev\phop-yolo-data\roadnet-v8-score --batch <reviewDir> C:\dev\phop-yolo-data\roadnet-v8
```

輸出：

- `<stem>_connectivity.jpg`：灰色是正確答案，藍色是預測。紅線是沒抓到，橘線是斷掉，紫線是繞遠路。
- `connectivity.json`：每張圖的分數和平均。

注意：

- 目前只有**校園、嘉義高中**兩張有你的答案（第四版檢查時標的）。答案裡如果沒有標路，那張的分數沒有意義。
- `.answers.json` 裡手畫項目的座標欄位，我是依 `review_stats.py` 推測的（`poly`／`pts`／`points` 都接受）。如果分數怪怪的，先看 `<stem>_connectivity.jpg` 的灰線是不是你畫的路。
- 也可以直接拿兩張遮罩圖比：`connectivity.py <outDir> 真實.png 預測.png --image 原圖.jpg`

---

## P2：SAM 3 零訓練試做

```
C:\dev\phop-sam3-env\Scripts\python.exe tools\roadnet\sam3_roads.py C:\dev\phop-yolo-data\roadnet-sam3 <圖> [<圖>...] --prompts "road,path,walkway"
```

- 產出 `<stem>_sam3_road.png`（路的遮罩）和 `<stem>_sam3_road.jpg`（看圖判斷用，每個提示詞一種顏色）。
- 遮罩可以直接拿去打 P1 的分數，和第八版公平比較：
  `connectivity.py <outDir> <答案.answers.json> <stem>_sam3_road.png --image <原圖>`
- 第一次使用前要先在 Hugging Face 申請 SAM 3 權重並登入（步驟寫在檔案開頭）。
- **授權**：SAM 3 用的是 Meta 自訂的 SAM 授權，不是 Apache-2.0。放進產品前要先讀條文。
- 這支在雲端沒有 GPU，**沒有實際跑過**；程式是照官方 README 和 `sam3_image_processor.py` 寫的。第一次跑如果出錯，把錯誤訊息貼給我。

---

## P3：區域轉路網

```
:: 有畫出路的圖（校園、公園）
python tools\roadnet\roadgraph.py <outDir> <來源> --image <原圖> [--mode roads|walk]

:: 路沒有畫出來的攤位圖：攤位以外的空白取中軸線
python tools\roadnet\roadgraph.py <outDir> <模型的 stem.json> --mode free
```

- `<來源>` 可以是遮罩圖、模型的 `.json`，或你的 `.answers.json`。
- `--mode walk`：路加上開放空間（廣場、中庭）。
- 產出 `<stem>_graph.json`（路口、路段，以及每段的折線）和 `<stem>_graph.jpg`。紅點是路口，綠點是死路。
- 路口太近會自動合併；死路上的短毛刺會自動剪掉。兩個門檻都會依路寬自動調整。

---

## P5：拓撲導航指令（原型）

```
python tools\roadnet\directions.py <stem>_graph.json <起點x> <起點y> <終點x> <終點y> [--landmarks names.json] [--image 原圖 --out route.jpg]
```

- 用「數路口＋左右轉」給指令，例如「直走，在第 2 個路口左轉」，**完全不用公尺**，所以比例不準的示意圖也能用。
- `--landmarks`：`[{"name": "圖書館", "x": 410, "y": 220}]`，例如從 OCR 結果產生。轉彎時會提到附近的地標。
- 起點和終點不在同一個路網上，會直接說「路斷掉了，需要補畫」。
- 目前左右轉是用路口的角度判斷；之後可以改成用岔路的左右順序，比角度更不怕地圖畫歪。

---

## 還沒有的

| 項目 | 狀態 |
|---|---|
| MapBench 當公開考題 | 授權還沒確認，所以沒有寫下載工具 |
| PaddleOCR 和 Tesseract 比較 | 尚未開始 |
| 轉彎錨點定位（P6） | 要先有手機感測器資料，之後再寫 |
