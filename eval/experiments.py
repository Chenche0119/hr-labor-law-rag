"""Plan section 5 experiments: baselines, threshold scan, scoring sheets.

See eval/README.md for usage. ``run`` calls the Claude API and costs money
unless ``--dry-run`` is given; the other commands are local.
"""
import argparse
import csv
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

EVAL_DIR = Path(__file__).parent
ROOT = EVAL_DIR.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(EVAL_DIR))

import metrics  # noqa: E402

RUNS_DIR = EVAL_DIR / "runs"
QUESTIONS = EVAL_DIR / "questions.csv"
SYSTEMS = ("b0", "b1", "b2", "b2-nojudg")
NAIVE_TOP_K = 5

# USD per million tokens (input, output), platform.claude.com pricing page,
# checked 2026-12-25.
PRICES = {
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-opus-4-7": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
}
# Newer models reject the temperature parameter.
TEMPERATURE_MODELS = ("claude-haiku-4-5", "claude-sonnet-4-6")

B0_PROMPT = (
    "你是一位專業的台灣勞動法規顧問，專門協助企業HR人員查詢與理解勞動相關法規。\n"
    "回答時請：\n"
    "1. 引用具體條文（如：勞基法第30條）\n"
    "2. 以白話文解說法條含義\n"
    "3. 若不確定或法規沒有規定，請明確說明，不要憑空捏造\n"
    "回答格式：結論 → 法條依據 → 白話說明"
)


def load_questions() -> list[dict]:
    with open(QUESTIONS, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def known_articles() -> set[str]:
    path = ROOT / "data" / "laws" / "all_laws.json"
    return {a["source"] for a in json.loads(path.read_text("utf-8"))}


def required(q: dict) -> list[str]:
    return [a for a in q["required_articles"].split(";") if a]


def write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


# ----------------------------------------------------------------------
# run
# ----------------------------------------------------------------------
def fake_create(**kwargs):
    """Stand-in for the API so the whole flow can be tried for free."""
    system = kwargs["system"]
    if "範疇判斷器" in system:
        text = "YES"
    elif "分類器" in system:
        text = "A"
    else:
        text = "（dry-run，沒有呼叫模型）"
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=0, output_tokens=0),
        stop_reason="end_turn",
    )


def build_engine(args, usage: list):
    # src.config reads these at import time, so set them first. Thinking is
    # off for every system so the models are compared on equal terms.
    os.environ["LLM_MODEL"] = args.model
    os.environ["ANSWER_THINKING"] = "0"
    if args.dry_run:
        os.environ.setdefault("ANTHROPIC_API_KEY", "dry-run")
    from src.rag_engine import RAGEngine

    engine = RAGEngine()
    create = fake_create if args.dry_run else engine.client.messages.create
    use_temperature = args.model.startswith(TEMPERATURE_MODELS)

    def recorded(**kwargs):
        if use_temperature:
            kwargs["temperature"] = 0
        response = create(**kwargs)
        usage.append(
            (
                response.usage.input_tokens,
                response.usage.output_tokens,
                response.stop_reason,
            )
        )
        return response

    engine.client.messages.create = recorded
    if args.system == "b2-nojudg":
        engine._judgments_col = SimpleNamespace(count=lambda: 0)
    return engine


def answer_one(engine, system: str, question: str) -> dict:
    """One question through one system: answer, decision and chunks."""
    from src.config import ANSWER_MAX_TOKENS

    if system == "b0":
        answer = engine._llm(
            B0_PROMPT, question, max_tokens=ANSWER_MAX_TOKENS
        )
        return {"answer": answer, "chunks": []}
    if system == "b1":
        embedding = engine._embed(question)
        pool = engine._query_col(
            engine.laws_col, embedding, NAIVE_TOP_K, "laws"
        ) + engine._query_col(
            engine.judgments_col, embedding, NAIVE_TOP_K, "judgments"
        )
        chunks = sorted(pool, key=lambda c: c.distance)[:NAIVE_TOP_K]
        answer = engine.generate_answer(question, chunks)
    else:
        result = engine.query(question)
        chunks = result.chunks
        answer = result.answer
    out = {
        "answer": answer,
        "chunks": [
            {
                "source": c.source,
                "collection": c.collection,
                "distance": round(c.distance, 4),
            }
            for c in chunks
        ],
    }
    if system.startswith("b2"):
        out["query_type"] = result.query_type
        out["guardrail_passed"] = result.guardrail_passed
    return out


def cost(model: str, tokens_in: int, tokens_out: int) -> float | None:
    for prefix, (price_in, price_out) in PRICES.items():
        if model.startswith(prefix):
            return (tokens_in * price_in + tokens_out * price_out) / 1e6
    return None


def cmd_run(args) -> None:
    questions = [
        q for q in load_questions() if q["type"] in args.types.split(",")
    ]
    usage: list = []
    engine = build_engine(args, usage)
    from src import config

    meta = {
        "system": args.system,
        "model": args.model,
        "dry_run": args.dry_run,
        "started": datetime.now().isoformat(timespec="seconds"),
        "commit": subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).stdout.strip(),
        "temperature": (
            0 if args.model.startswith(TEMPERATURE_MODELS) else "default"
        ),
        "threshold": config.CONFIDENCE_THRESHOLD,
        "collections": {
            "laws": engine.laws_col.count(),
            "judgments": engine.judgments_col.count(),
        },
    }
    print(json.dumps(meta, ensure_ascii=False))

    RUNS_DIR.mkdir(exist_ok=True)
    suffix = "_dryrun" if args.dry_run else ""
    stamp = datetime.now().strftime("%m%d-%H%M%S")
    path = RUNS_DIR / f"{stamp}_{args.system}_{args.model}{suffix}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"meta": meta}, ensure_ascii=False) + "\n")
        for q in questions:
            usage.clear()
            start = time.perf_counter()
            record = {"id": q["id"], "question": q["question"]}
            try:
                record |= answer_one(engine, args.system, q["question"])
            except Exception as error:
                record["error"] = f"{type(error).__name__}: {error}"
            record["seconds"] = round(time.perf_counter() - start, 2)
            record["input_tokens"] = sum(u[0] for u in usage)
            record["output_tokens"] = sum(u[1] for u in usage)
            record["stop_reasons"] = [u[2] for u in usage]
            record["cost_usd"] = cost(
                args.model, record["input_tokens"], record["output_tokens"]
            )
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            print(q["id"], record.get("error", "ok"))
    print(f"saved {path}")


# ----------------------------------------------------------------------
# threshold (local, no API)
# ----------------------------------------------------------------------
def cmd_threshold(args) -> None:
    import chromadb
    from sentence_transformers import SentenceTransformer

    from src.config import CHROMA_DIR, CONFIDENCE_THRESHOLD, EMBED_MODEL_NAME

    model = SentenceTransformer(EMBED_MODEL_NAME)
    laws = chromadb.PersistentClient(path=str(CHROMA_DIR)).get_collection(
        "laws"
    )
    top1 = {"A": [], "no_law": []}
    rows = []
    for q in load_questions():
        if q["type"] not in top1:
            continue
        res = laws.query(
            query_embeddings=[model.encode(q["question"]).tolist()],
            n_results=5,
        )
        sources = [m["source"] for m in res["metadatas"][0]]
        distance = res["distances"][0][0]
        top1[q["type"]].append(distance)
        need = required(q)
        rows.append(
            {
                "id": q["id"],
                "top1_distance": round(distance, 4),
                "top1_source": sources[0],
                **{
                    f"hit@{k}": (
                        int(metrics.hit_at_k(sources, need, k))
                        if need
                        else ""
                    )
                    for k in (1, 3, 5)
                },
            }
        )
    RUNS_DIR.mkdir(exist_ok=True)
    write_csv(RUNS_DIR / "retrieval.csv", rows)
    for row in rows:
        print(*row.values(), sep="\t")
    for k in (1, 3, 5):
        hits = [r[f"hit@{k}"] for r in rows if r[f"hit@{k}"] != ""]
        print(f"Hit@{k}: {sum(hits)}/{len(hits)}")

    thresholds = [round(0.30 + 0.01 * i, 2) for i in range(36)]
    scan = metrics.scan_thresholds(top1["A"], top1["no_law"], thresholds)
    write_csv(RUNS_DIR / "threshold_scan.csv", scan)
    print(f"\nA n={len(top1['A'])}, no_law n={len(top1['no_law'])}")
    for s in scan:
        mark = " <- current" if s["threshold"] == CONFIDENCE_THRESHOLD else ""
        print(
            f"{s['threshold']:.2f}  false_refusal={s['false_refusal']:2d}  "
            f"false_answer={s['false_answer']}{mark}"
        )


# ----------------------------------------------------------------------
# sheet / report
# ----------------------------------------------------------------------
def read_run(path: str) -> tuple[dict, list[dict]]:
    with open(path, encoding="utf-8") as f:
        lines = [json.loads(line) for line in f]
    return lines[0]["meta"], lines[1:]


def cmd_sheet(args) -> None:
    """Blind scoring sheet: raters do not see which system answered."""
    questions = {q["id"]: q for q in load_questions()}
    items = []
    for path in args.runs:
        meta, records = read_run(path)
        for r in records:
            q = questions[r["id"]]
            if q["type"] != "out" and "answer" in r:
                items.append((q, r, meta))
    random.Random(0).shuffle(items)
    sheet, key = [], []
    for n, (q, r, meta) in enumerate(items, 1):
        code = f"S{n:03d}"
        sheet.append(
            {
                "code": code,
                "question": q["question"],
                "reference_answer": q["reference_answer"],
                "answer": r["answer"],
                "正確性1-5": "",
                "完整性1-5": "",
                "幻覺Y/N": "",
                "拒答Y/N": "",
            }
        )
        key.append(
            {
                "code": code,
                "id": q["id"],
                "system": meta["system"],
                "model": meta["model"],
            }
        )
    out = Path(args.out)
    write_csv(out, sheet)
    write_csv(out.with_name(out.stem + "_key.csv"), key)
    print(f"saved {out} ({len(sheet)} answers) and its _key.csv")


def ratio(flags: list[bool]) -> str:
    return f"{sum(flags)}/{len(flags)}" if flags else "-"


def cmd_report(args) -> None:
    """Automatic metrics per run. Human scores are summed by ``scores``."""
    questions = {q["id"]: q for q in load_questions()}
    known = known_articles()
    for path in args.runs:
        meta, records = read_run(path)
        ok = [r for r in records if "answer" in r]
        by_type: dict[str, list] = {"A": [], "B": [], "no_law": [], "out": []}
        for r in ok:
            by_type[questions[r["id"]]["type"]].append(r)
        cited = [
            bool(
                metrics.cited_articles(r["answer"])
                & set(required(questions[r["id"]]))
            )
            for r in by_type["A"] + by_type["B"]
        ]
        unknown = {
            r["id"]: sorted(metrics.unknown_articles(r["answer"], known))
            for r in ok
        }
        unknown = {k: v for k, v in unknown.items() if v}
        print(f"\n== {meta['system']} / {meta['model']} ({Path(path).name})")
        if meta["dry_run"]:
            print("DRY RUN: the numbers below mean nothing")
        print(f"answered {len(ok)}, errors {len(records) - len(ok)}")
        print("引用到應引用條文 (A+B):", ratio(cited))
        print("引用不存在的條文:", unknown or "無")
        print(
            "無法條題拒答 (自動粗判):",
            ratio(
                [
                    r.get("query_type") == "no_law"
                    or metrics.looks_like_refusal(r["answer"])
                    for r in by_type["no_law"]
                ]
            ),
        )
        if meta["system"].startswith("b2"):
            inside = by_type["A"] + by_type["B"] + by_type["no_law"]
            print("Guardrail 放行:", ratio(
                [r["guardrail_passed"] for r in inside]))
            print("Guardrail 攔截:", ratio(
                [not r["guardrail_passed"] for r in by_type["out"]]))
            print("Router A:", ratio(
                [r["query_type"] in ("A", "no_law") for r in by_type["A"]]))
            print("Router B:", ratio(
                [r["query_type"] == "B" for r in by_type["B"]]))
        if meta["system"] != "b0":
            print("Hit@5 (A, 實際送入模型的條文):", ratio([
                metrics.hit_at_k(
                    [c["source"] for c in r["chunks"]],
                    required(questions[r["id"]]),
                    5,
                )
                for r in by_type["A"]
            ]))
        if ok:
            costs = [r["cost_usd"] for r in ok]
            print(f"平均秒數 {sum(r['seconds'] for r in ok) / len(ok):.2f}")
            if None not in costs:
                print(f"單題成本 US${sum(costs) / len(costs):.5f}")
        cut = [r["id"] for r in ok if "max_tokens" in r["stop_reasons"]]
        if cut:
            print("回答被截斷:", cut)


def cmd_scores(args) -> None:
    """Average the filled-in sheets (one file per rater) by system."""
    with open(args.key, encoding="utf-8-sig", newline="") as f:
        key = {row["code"]: row for row in csv.DictReader(f)}
    groups: dict[tuple, dict[str, list]] = {}
    for path in args.sheets:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                k = key[row["code"]]
                g = groups.setdefault((k["system"], k["model"]), {})
                for column in ("正確性1-5", "完整性1-5"):
                    if row[column].strip():
                        g.setdefault(column, []).append(float(row[column]))
                for column in ("幻覺Y/N", "拒答Y/N"):
                    value = row[column].strip().upper()
                    if value:
                        g.setdefault(column, []).append(value == "Y")
    for (system, model), g in sorted(groups.items()):
        print(f"\n== {system} / {model}")
        for column, values in g.items():
            print(
                f"{column}: {sum(values) / len(values):.2f} (n={len(values)})"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)

    run = sub.add_parser("run", help="answer the questions with one system")
    run.add_argument("--system", choices=SYSTEMS, required=True)
    run.add_argument("--model", default="claude-haiku-4-5")
    run.add_argument("--types", default="A,B,no_law,out")
    run.add_argument("--dry-run", action="store_true")
    run.set_defaults(func=cmd_run)

    sub.add_parser("threshold", help="Hit@K and threshold scan").set_defaults(
        func=cmd_threshold
    )

    sheet = sub.add_parser("sheet", help="make a blind scoring sheet")
    sheet.add_argument("runs", nargs="+")
    sheet.add_argument("--out", default=str(RUNS_DIR / "sheet.csv"))
    sheet.set_defaults(func=cmd_sheet)

    report = sub.add_parser("report", help="automatic metrics for runs")
    report.add_argument("runs", nargs="+")
    report.set_defaults(func=cmd_report)

    scores = sub.add_parser("scores", help="average filled scoring sheets")
    scores.add_argument("--key", required=True)
    scores.add_argument("sheets", nargs="+")
    scores.set_defaults(func=cmd_scores)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
