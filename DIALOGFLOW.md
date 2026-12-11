# Dialogflow CX 整合說明

把本專案的 RAG 管線接到 Google Dialogflow CX：**Dialogflow 負責對話與意圖辨識，RAG 引擎透過 Webhook 負責檢索與生成**。原本的 Guardrail、Router、信心門檻、雙庫檢索都保留，評估腳本（`eval/evaluation.py`）不受影響。

## Intent 與管線對照

| Dialogflow | Webhook tag | RAG 行為 |
|---|---|---|
| `query_annual_leave` 查詢特休假 | `query_annual_leave` | A 型：只查法條庫，套用信心門檻 |
| `query_overtime_pay` 查詢加班費 | `query_overtime_pay` | A 型 |
| `query_termination` 查詢資遣與終止契約 | `query_termination` | A 型 |
| `query_wage_adjustment` 查詢薪資調整 | `query_wage_adjustment` | A 型 |
| `query_employment_relation` 僱傭關係界定 | `query_employment_relation` | B 型：書籍庫 Top-5 + 法條庫 Top-2 + 判決庫最多 3 筆（距離 0.44 以內才採用），不設信心門檻 |
| 無法匹配（no-match，即 ES 的 Default Fallback Intent） | `fallback` | 跑完整管線：先 Guardrail；範疇外直接回覆並引導重問，範疇內再由 Router 分 A/B 回答 |

說明：

- 前五個 Intent 已由 Dialogflow 分類，Webhook 直接跳過 Guardrail 與 Router，省下兩次 LLM 呼叫。
- Fallback 沒有只回「範疇外」，而是交給 Guardrail 判斷。因為 Intent 只列了五類，若直接回範疇外，性騷擾、育嬰留停、勞保給付這類合法的勞動法問題會被誤擋。如果你的報告要求 Fallback 一律視為範疇外，把 `src/dialogflow.py` 的 `fallback` 改成直接回傳 `OUT_OF_SCOPE_MSG` 即可。
- 本專案使用 **CX** 而非 ES。ES 的 Webhook 逾時只有 5 秒，LLM 生成答案做不到；CX 可設到 30 秒。

## 架構

```
使用者 → Dialogflow CX（Intent 比對）→ POST /dialogflow/webhook（tag）
                                         → RAGEngine.query(forced_type)
                                         → ChromaDB（bge-m3）＋ Claude
       ← 回答文字＋【引用來源】＋免責聲明
```

程式位置：

- `src/dialogflow.py`：Webhook 請求與回應轉換（不含重量級依賴，可單獨測試）
- `server.py`：`POST /dialogflow/webhook` 路由，以 `X-Webhook-Secret` 標頭驗證
- `scripts/setup_dialogflow_cx.py`：用 API 建立 Agent、Webhook、五個 Intent、路由
- `tests/test_dialogflow.py`：用假引擎測 Webhook（不需 API Key 與模型）

## 步驟

### 1. 準備 GCP

1. 建立 GCP 專案並**啟用計費**（新帳號有免費試用額度）。
2. 啟用 Dialogflow API：`gcloud services enable dialogflow.googleapis.com --project MY_PROJECT`
3. 登入：`gcloud auth application-default login`

### 2. 讓 Webhook 有公開的 HTTPS 網址

Dialogflow 從雲端呼叫 Webhook，`localhost` 不行。任選一種：

**A. 本機 Docker + 通道（Demo 最省事）**

```bash
cp .env.example .env
# .env 填入：
#   ANTHROPIC_API_KEY=...
#   WEBHOOK_SECRET=自訂一串隨機字串
#   LLM_MODEL=claude-sonnet-5-5
#   ANSWER_THINKING=0
docker compose up --build
# 另開終端機（需先安裝 cloudflared）：
cloudflared tunnel --url http://localhost:5001
```

通道印出的 `https://xxxx.trycloudflare.com` 加上 `/dialogflow/webhook` 就是 Webhook 網址。通道網址每次重開都會變，要在 Dialogflow 的 Webhook 設定裡更新。

**B. Cloud Run（穩定網址）**

映像含 bge-m3，記憶體至少 4GiB；**務必 `--min-instances=1`**，否則冷啟動載入模型會超過 30 秒逾時。

```bash
gcloud run deploy hr-rag --source . --project MY_PROJECT --region asia-east1 \
  --memory 8Gi --cpu 2 --min-instances 1 --timeout 60 --allow-unauthenticated \
  --set-env-vars ANTHROPIC_API_KEY=...,WEBHOOK_SECRET=...,LLM_MODEL=claude-sonnet-5-5,ANSWER_THINKING=0
```

`--allow-unauthenticated` 搭配 `WEBHOOK_SECRET` 標頭驗證；正式環境請改用 Secret Manager 放金鑰。

### 3. 建立 Dialogflow Agent

```bash
export WEBHOOK_SECRET=與上面相同的字串
uv run --no-project --with google-cloud-dialogflow-cx \
  python scripts/setup_dialogflow_cx.py \
  --project MY_PROJECT --webhook-url https://你的網址/dialogflow/webhook
```

先加 `--dry-run` 可只預覽、不連線。腳本會印出 Agent 的 Console 連結。

### 4. 測試

在 Dialogflow Console 右上角點 **Test Agent**，依序輸入：

| 輸入 | 預期 |
|---|---|
| 年資滿一年有幾天特休？ | `query_annual_leave`，附勞基法第 38 條 |
| 外送員算不算勞工？ | `query_employment_relation`，引用書籍與法條 |
| 今天天氣如何？ | 無匹配 → Guardrail 攔截，回覆範疇外並列出範例問題 |
| 職場性騷擾怎麼申訴？ | 無匹配 → Guardrail 放行，走完整管線回答 |

Console 的 Test Agent 會顯示命中的 Intent 與 Webhook tag，可直接截圖放報告。

## 注意事項

- **延遲**：Webhook 一次呼叫包含檢索與一次 LLM 生成，預設 30 秒逾時。開發階段用較快的模型並關閉思考（`LLM_MODEL`、`ANSWER_THINKING=0`）；Fallback 路徑多兩次分類呼叫，較慢。
- **評估與 Demo 的模型不同**：報告的實驗數據若用 Opus 4.8 + 思考，Dialogflow 版本用的是較快的設定，兩者要分開標註。
- **Intent 是封閉集合**：Dialogflow 的 NLU 若把問題誤判成別的 Intent，就不會經過 Guardrail。五個 Intent 的訓練語句在 `scripts/setup_dialogflow_cx.py`，可依測試結果增補。
- **Webhook 密鑰**：腳本把 `WEBHOOK_SECRET` 放在 Dialogflow 的 Webhook 請求標頭裡，Console 的 Webhook 頁面看得到。
- 本系統僅供資訊參考，不構成正式法律意見。
