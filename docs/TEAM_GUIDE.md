# 組員使用說明：網頁版 Demo

每位組員在**自己的電腦**跑一份網頁版，用自己的 Claude API 金鑰。不需要 Google Cloud、Dialogflow 權限，也不依賴任何人的電腦。

## 你會需要

- [Docker](https://docs.docker.com/get-docker/)（推薦），或 [uv](https://docs.astral.sh/uv/) 加 Python 3.11 以上
- 自己的 [Anthropic API 金鑰](https://console.anthropic.com)
- 約 10GB 磁碟空間（Docker 映像約 9GB；uv 版只需下載約 2.3GB 的嵌入模型）

## 啟動

### 方式一：Docker

```bash
git clone https://github.com/Chenche0119/hr-labor-law-rag.git
cd hr-labor-law-rag
cp .env.example .env
```

用編輯器打開 `.env`，把 `ANTHROPIC_API_KEY=` 後面換成自己的金鑰，其他行不用動。

```bash
docker compose up --build
```

第一次會建置映像、下載法條並建立向量索引，需要幾分鐘。看到 gunicorn 啟動的訊息後，瀏覽器開 <http://localhost:5001>。

### 方式二：uv（不用 Docker）

```bash
git clone https://github.com/Chenche0119/hr-labor-law-rag.git
cd hr-labor-law-rag
uv sync
cp .env.example .env
```

一樣在 `.env` 填入自己的金鑰，然後：

```bash
uv run python scripts/download_laws.py
uv run python scripts/build_index.py
uv run python server.py
```

瀏覽器開 <http://localhost:5001>。第一次執行 `build_index.py` 會下載嵌入模型（約 2.3GB），需要網路。

## 驗證有跑起來

先跑單元測試（不用金鑰、不用模型，幾秒就完成）：

```bash
uv run --no-project --with pytest python -m pytest tests -q
```

預期全部通過。接著在網頁上問這幾題。預設設定下每題約 30 秒（範疇外的問題 1 到 2 秒就會被擋下），第一題要載入模型所以更久。

| 問題 | 預期 |
|---|---|
| 特休假幾天？ | 依法條回答，來源只有法條，沒有判決 |
| 外送員跟平台簽承攬契約，但實際上要接受平台派單與考核，這樣算承攬還是僱傭關係？ | 來源有法條和判決，回答寫出案號，並標明判決是「確定」或「非終局」 |
| 離職後競業禁止約款有效嗎？ | 來源有競業禁止相關判決 |
| 今天天氣如何？ | 被擋下，回覆超出服務範疇 |

## 怎麼看畫面

- **左側流程**：逐步顯示 Guardrail、Router、檢索、信心門檻、生成的狀態與耗時。
- **回答下方的來源**：📜 是法條，⚖️ 是判決，📚 是書籍。判決會顯示案號。
- 目前沒有書籍資料，所以爭議型問題的來源是法條加判決。
- 問題類型由系統自動判斷：問明確數字或條文是 A 型（只查法條），問爭議或身份界定是 B 型（法條加判決）。

## 更新程式碼後

判決資料、法條範圍或索引邏輯有更新時，`chroma_db/` 與 `data/laws/` 不會自動跟著變，要重新下載法條、重建索引並重啟：

```bash
git pull
```

Docker：

```bash
docker compose exec app uv run python scripts/download_laws.py
docker compose exec app uv run python scripts/build_index.py
docker compose restart app
```

uv：停掉伺服器（`Ctrl+C`），再執行：

```bash
uv run python scripts/download_laws.py
uv run python scripts/build_index.py
uv run python server.py
```

2026-12 的更新補進了民法僱傭、承攬、委任條文，並修正舊爬蟲漏抓與截斷部分條文的問題（法條由 280 條增為 386 條）。還沒重新下載的話，問「委任與僱傭的區別」會說資料裡沒有民法第 528 條。

## 結束

Docker 用 `docker compose down`，uv 在伺服器的終端機按 `Ctrl+C`。

## 費用與注意事項

- 每次提問都會消耗**你自己的** Anthropic 額度。預設用最強的模型加深度思考，品質最好但最貴最慢。只想省錢或加快速度，可以在 `.env` 加兩行：
  ```
  LLM_MODEL=claude-sonnet-5-5
  ANSWER_THINKING=0
  ```
- 伺服器預設監聽所有網路介面，同一個 Wi-Fi 的人用你的 IP 就能連進來提問，花的是你的額度。在共用網路上用 uv 版時，在 `.env` 加一行 `HOST=127.0.0.1`。Docker 版不要設 `HOST`，改在 `docker-compose.yml` 把 `ports` 的 `"${PORT:-5001}:${PORT:-5001}"` 改成 `"127.0.0.1:${PORT:-5001}:${PORT:-5001}"`。
- `.env` 含你的金鑰，已被 `.gitignore` 排除。**不要提交到 Git、不要傳給別人。**
- `WEBHOOK_SECRET` 只有 Dialogflow 版會用到，網頁版留空即可。
- 本系統僅供資訊參考，不構成正式法律意見。

## 常見問題

| 狀況 | 處理 |
|---|---|
| 回覆「系統暫時無法處理」或一直失敗 | 金鑰填錯或額度不足；Docker 看終端機的錯誤，uv 看 `server.py` 那個分頁 |
| 問判決相關的題目，來源卻沒有判決 | 還沒建過索引，或更新後沒重建：照「更新程式碼後」重跑 `build_index.py` 並重啟 |
| 埠 5001 被占用 | 在 `.env` 加 `PORT=5002`，網址跟著改 |
| 第一題特別慢 | 正常，在載入嵌入模型，之後會快很多 |
