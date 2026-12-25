# 評估實驗（計畫書第 5 章）

## 題庫 `questions.csv`

35 題：A 型 10、B 型 10、無法條 5、範疇外 10。**目前是草稿**，組員交叉檢查後在
`checked_by` 簽名再鎖定。可用 Excel 或 Google 試算表開啟。

- B 型標準答案由判決庫的裁判要旨濃縮而成，審級狀態寫在 `note` 欄。
- 無法條題只確認過收錄的五部法規沒有直接規定，查到的行政指導寫在答案與 `note` 欄，仍需組員確認。
- 題庫刻意避開性別平等工作法第 15 至 17、21 條：116 年 1 月 1 日施行的新條文
  已出現在爬下來的資料中。

## 指令（在 repo 根目錄執行）

不花錢的部分：

```bash
uv run python eval/experiments.py threshold
```

```bash
uv run python eval/experiments.py run --system b2 --dry-run
```

正式實驗會呼叫 Claude API（讀 `ANTHROPIC_API_KEY` 或 `.env`），會計費：

| 實驗 | 指令（`run` 後面的參數） |
|---|---|
| 功能驗證 | `--system b2` |
| 比較零 RAG 價值 | `--system b0 --types A,B,no_law`，對照 b2 |
| 比較一 判決貢獻 | `--system b2-nojudg --types B`，對照 b2 |
| 比較二 模型升級 | `--system b2 --model claude-sonnet-4-6 --types A,B` |
| 比較三 架構貢獻 | `--system b1 --types A,B,no_law`，對照 b2 |

預設模型是 `claude-haiku-4-5`。結果存在 `eval/runs/`。

```bash
uv run python eval/experiments.py report eval/runs/*.jsonl
```

```bash
uv run python eval/experiments.py sheet eval/runs/*.jsonl
```

`sheet` 產生不顯示系統名稱的評分表 `sheet.csv`，兩位評分者各複製一份填寫
（`sheet_key.csv` 先不要給他們），再彙整：

```bash
uv run python eval/experiments.py scores --key eval/runs/sheet_key.csv rater1.csv rater2.csv
```

## 解讀時注意

- 所有系統都關閉 thinking，Haiku 4.5 與 Sonnet 4.6 固定 temperature 0。
- 每個結果檔第一行記錄了各向量庫的筆數。
- 「引用不存在的條文」只抓得到不存在的條號，條文內容或數字講錯要靠人工評分。
- 信心門檻只作用在 Router 判為 A 型的問題，判成 B 型的無法條題不會被擋。
- `threshold` 用同一批題目挑門檻、又用它評分會偏樂觀，報告中要說明。
