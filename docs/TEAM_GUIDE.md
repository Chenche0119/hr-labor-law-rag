# 組員操作說明（網頁版 Demo）

照順序做完 1 到 5 步，就能在自己的電腦上使用「企業HR勞動法規查詢AI」。所有東西都從 GitHub 取得，不需要 Google Cloud 或 Dialogflow 權限，也不依賴任何人的電腦。

```
安裝工具 → 下載程式 → 設定金鑰 → 建置資料 → 啟動 → 開瀏覽器使用
```

## 0. 事前準備（只做一次）

| 項目 | 說明 |
|---|---|
| 終端機 | macOS 開「終端機」；Windows 開 PowerShell |
| git | 輸入 `git --version` 有版本號就已安裝；沒有的話到 <https://git-scm.com> 下載 |
| uv | 負責安裝 Python 和所有套件，**不用另外裝 Python**。安裝方式見 <https://docs.astral.sh/uv/getting-started/installation/>；裝完輸入 `uv --version` 確認 |
| Anthropic API 金鑰 | 到 <https://console.anthropic.com> 登入，在 API Keys 建立一把，並設定費用上限。**金鑰是你自己的，每次提問都會花你的額度** |
| 磁碟與記憶體 | 約 5GB 可用空間；建議 8GB 以上記憶體（嵌入模型約 2.3GB，要載入記憶體） |
| 網路 | 第 4 步第一次執行要下載模型和法條 |

## 1. 下載程式

```bash
git clone https://github.com/Chenche0119/hr-labor-law-rag.git
cd hr-labor-law-rag
```

## 2. 安裝套件

```bash
uv sync
```

第一次需要 1 到 3 分鐘，看網路速度。

## 3. 設定金鑰

建立設定檔：

```bash
cp .env.example .env
```

Windows PowerShell 改用：

```powershell
copy .env.example .env
```

用文字編輯器（macOS 的文字編輯、Windows 的記事本都可以）打開專案資料夾裡的 `.env`，把第一行改成你的金鑰：

```
ANTHROPIC_API_KEY=sk-ant-你的金鑰
```

建議在檔案最後加這兩行，回答比較快、費用比較低（不加就用預設的 Opus 4.8 加深度思考，品質最好但每題約 30 秒）：

```
LLM_MODEL=claude-sonnet-5-5
ANSWER_THINKING=0
```

存檔。`.env` 不會被上傳到 GitHub，**不要傳給別人**。

## 4. 建置資料

先下載法規，再建立向量索引：

```bash
uv run python scripts/download_laws.py
uv run python scripts/build_index.py
```

- 第一個指令約 1 分鐘，最後會印出 `Done: 386 articles`（4 部勞工法規加民法的僱傭、承攬、委任條文）。
- 第二個指令第一次要下載嵌入模型（約 2.3GB），可能要幾分鐘。成功時會看到：
  ```
  [OK] laws: 386 items total
  [OK] judgments: 99 items total
  ```
  中間那行 `no book data ... skipping books collection` 是正常的，目前沒有書籍資料。

## 5. 啟動

```bash
uv run python server.py
```

看到 `Running on http://127.0.0.1:5001` 就成功了，這個視窗要保持開著。瀏覽器打開 <http://localhost:5001>。

同時還會看到 `Running on all addresses (0.0.0.0)` 和一行區網 IP，代表同一個網路的其他人也連得到你的伺服器。在家裡自己用沒關係；在共用網路請看第 9 步。

## 6. 怎麼使用

在最下方輸入框打字提問，按 Enter 送出（用注音等輸入法選字時按 Enter 不會誤送出；要換行按 Shift+Enter）。每題約 10 到 30 秒，第一題要載入模型，會久一點。

**可以問的問題**

| 問題 | 會看到什麼 |
|---|---|
| 特休假幾天？ | 直接查詢型。回答依法條，來源只有 📜 法條 |
| 委任與僱傭的區別 | 爭議解釋型。引用民法第528條、勞基法第2條，並附 ⚖️ 判決 |
| 離職後競業禁止約款有效嗎？ | 爭議解釋型。附競業禁止相關判決 |
| 今天天氣如何？ | 被攔下，回覆超出服務範疇 |

**怎麼看回答**

- 回答依序是結論、法條依據、白話說明。
- 回答下方的「參考來源」可以展開：📜 是法條，⚖️ 是判決，後面的數字是距離，越小越相關。
- 引用判決時會寫出案號，並標明「確定」或「非終局（發回更審）」。非終局的判決後續結果可能不同。
- 左側「查詢流程」會逐步顯示 Guardrail（是否屬勞工法）、Router（問題類型）、檢索、生成的狀態。
- 本系統僅供資訊參考，不構成正式法律意見。

## 7. 驗證與回報問題

單元測試（不用金鑰、幾秒完成）：

```bash
uv run --no-project --with pytest python -m pytest tests -q
```

預期最後一行是 `passed`，沒有 `failed`。

測試時發現問題，請回報這四樣：

1. 你問的原句
2. 畫面截圖（含左側流程和展開的來源）
3. 你預期看到什麼，實際看到什麼
4. 你的設定：用的模型（有沒有加第 3 步的兩行）、作業系統

## 8. 之後怎麼更新、怎麼關閉

程式有更新時，先停掉伺服器（在它的視窗按 `Ctrl+C`），再依序執行：

```bash
git pull
uv sync
uv run python scripts/download_laws.py
uv run python scripts/build_index.py
uv run python server.py
```

`data/laws/` 和 `chroma_db/` 不在 GitHub 上，所以更新後一定要重跑第三、四行，否則資料還是舊的。

建索引時如果印出 `[SKIP] ... already up to date`，代表筆數沒有變，不會重建。更新說明若提到某些法條或判決「內容有修改」（筆數不變），就要先把 `chroma_db` 資料夾刪掉再重跑（macOS 用 `rm -rf chroma_db`，Windows PowerShell 用 `Remove-Item -Recurse -Force chroma_db`），第一次建置時才會完整重建。

關閉伺服器：在它的視窗按 `Ctrl+C`。

## 9. 費用與安全

- 每次提問都消耗你自己的 Anthropic 額度，請在 Console 設定費用上限，測完不用的金鑰可以刪除。
- 伺服器預設讓同一個 Wi-Fi 的人也連得到。在咖啡廳、學校等共用網路測試時，在 `.env` 加一行 `HOST=127.0.0.1`，只有你自己的電腦連得到。
- `WEBHOOK_SECRET` 只有 Dialogflow 版用得到，網頁版留空即可。

## 10. 常見問題

| 狀況 | 處理 |
|---|---|
| `uv: command not found`（找不到 uv） | 第 0 步的 uv 沒裝好，或裝完要重開終端機 |
| 問題一直回覆「系統暫時無法處理」 | 金鑰填錯、有多餘空白，或額度不足；看啟動伺服器那個視窗的錯誤訊息 |
| 問委任或判決相關題目，來源卻沒有民法或判決 | 第 4 步沒做，或更新後沒重跑；照第 8 步重新下載法條並建索引，再重啟 |
| 埠 5001 被占用 | 在 `.env` 加 `PORT=5002`，瀏覽器網址的 5001 也改成 5002 |
| 瀏覽器打不開 | 確認伺服器視窗還開著，且有印出 `Running on` |
| 第一題特別慢 | 正常，在載入嵌入模型，之後會快很多 |

## 附：用 Docker 啟動（選用，尚未在乾淨環境驗證）

已安裝 [Docker](https://docs.docker.com/get-docker/) 的話，可以不用裝 uv：

```bash
git clone https://github.com/Chenche0119/hr-labor-law-rag.git
cd hr-labor-law-rag
cp .env.example .env
```

照第 3 步編輯 `.env`，然後：

```bash
docker compose up --build
```

第一次要建置約 9GB 的映像並建立索引，需要較長時間。完成後開 <http://localhost:5001>。更新時：

```bash
git pull
docker compose exec app uv run python scripts/download_laws.py
docker compose exec app uv run python scripts/build_index.py
docker compose restart app
```
