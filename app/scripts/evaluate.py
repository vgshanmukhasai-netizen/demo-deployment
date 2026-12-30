"""Offline / online evaluation of the Campus AI Assistant.

Metrics (see docs/evaluation.md):
  * intent accuracy + macro-F1 on a stratified 20 % hold-out of intents.csv
  * retrieval hit@1 / hit@k on every FAQ question (paraphrases reported separately)
  * answer relevance (token F1 vs the verified answer) on validation groups, split
    by group_id so paraphrases of one question never leak across the split
  * response latency p50 / p95 (in-process, or against a deployed URL with --url)

    python scripts/evaluate.py
    python scripts/evaluate.py --url http://<alb-dns-name> --sample 60
"""
from __future__ import annotations

import argparse
import json
import random
import re
import statistics
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campus_ai.config import get_settings  # noqa: E402
from campus_ai.intent import IntentClassifier  # noqa: E402
from campus_ai.knowledge import read_csv  # noqa: E402
from campus_ai.rag import CampusAssistant  # noqa: E402

_TOKEN = re.compile(r"[a-z0-9]+")


def norm(s: str) -> str:
    return " ".join(s.split()).strip().lower()


def token_f1(pred: str, ref: str) -> float:
    p, r = _TOKEN.findall(pred.lower()), _TOKEN.findall(ref.lower())
    if not p or not r:
        return 0.0
    common = sum((Counter(p) & Counter(r)).values())
    if common == 0:
        return 0.0
    prec, rec = common / len(p), common / len(r)
    return 2 * prec * rec / (prec + rec)


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


def eval_intents(data_dir: Path, seed: int) -> dict:
    rows = [r for r in read_csv(data_dir / "intents.csv") if r.get("text") and r.get("intent")]
    rnd = random.Random(seed)
    by_label: dict[str, list[dict]] = {}
    for r in rows:
        by_label.setdefault(r["intent"], []).append(r)
    train_rows, test_rows = [], []
    for items in by_label.values():
        shuffled = list(items)
        rnd.shuffle(shuffled)
        cut = max(1, int(round(len(shuffled) * 0.2)))
        test_rows.extend(shuffled[:cut])
        train_rows.extend(shuffled[cut:])

    Xtr, ytr = [r["text"] for r in train_rows], [r["intent"] for r in train_rows]
    Xte, yte = [r["text"] for r in test_rows], [r["intent"] for r in test_rows]
    clf = IntentClassifier().fit(Xtr, ytr)
    pred = clf.predict_many(Xte)

    acc = sum(p == y for p, y in zip(pred, yte)) / max(1, len(yte))
    labels = sorted(by_label.keys())
    f1s = []
    for lbl in labels:
        tp = sum(p == lbl and y == lbl for p, y in zip(pred, yte))
        fp = sum(p == lbl and y != lbl for p, y in zip(pred, yte))
        fn = sum(p != lbl and y == lbl for p, y in zip(pred, yte))
        f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) else 0.0
        f1s.append(f1)
    return {
        "train": len(Xtr),
        "test": len(Xte),
        "accuracy": round(acc, 4),
        "macro_f1": round(statistics.mean(f1s), 4),
    }


def eval_retrieval(assistant: CampusAssistant, faq: list[dict], k: int) -> dict:
    canonical = {norm(d.text.split("\n", 1)[0][2:]) for d in assistant.store.documents if d.text.startswith("Q:")}
    stats = {"all": [0, 0, 0], "paraphrase": [0, 0, 0]}  # n, hit1, hitk
    for row in faq:
        if row["category"] == "fallback":
            continue
        ref = norm(row["answer"])
        hits = [norm(r.document.answer) == ref for r in assistant.store.search(row["question"], k=k)]
        buckets = ["all"] + ([] if norm(row["question"]) in canonical else ["paraphrase"])
        for b in buckets:
            stats[b][0] += 1
            stats[b][1] += int(bool(hits) and hits[0])
            stats[b][2] += int(any(hits))
    return {
        b: {"n": n, "hit@1": round(h1 / n, 4) if n else 0, f"hit@{k}": round(hk / n, 4) if n else 0}
        for b, (n, h1, hk) in stats.items()
    }


def ask_remote(url: str, question: str) -> dict:
    req = urllib.request.Request(
        url.rstrip("/") + "/api/chat",
        data=json.dumps({"question": question}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def eval_answers(assistant: CampusAssistant | None, faq: list[dict], url: str | None, sample: int, seed: int) -> dict:
    groups = sorted({r["group_id"] for r in faq if r["category"] != "fallback"})
    rnd = random.Random(seed)
    val_groups = set(rnd.sample(groups, max(1, int(len(groups) * 0.2))))
    rows = [r for r in faq if r["group_id"] in val_groups]
    rnd.shuffle(rows)
    rows = rows[:sample] if sample else rows

    f1s, latencies, client_latencies, grounded = [], [], [], 0
    for r in rows:
        t0 = time.perf_counter()
        out = ask_remote(url, r["question"]) if url else assistant.answer(r["question"]).to_dict()
        client_latencies.append((time.perf_counter() - t0) * 1000)
        latencies.append(out["latency_ms"])
        f1s.append(token_f1(out["answer"], r["answer"]))
        grounded += int(out["grounded"])
    return {
        "validation_groups": len(val_groups),
        "questions": len(rows),
        "answer_token_f1_mean": round(statistics.mean(f1s), 4) if f1s else 0,
        "answers_f1_ge_0.5": round(sum(f >= 0.5 for f in f1s) / len(f1s), 4) if f1s else 0,
        "grounded_rate": round(grounded / len(rows), 4) if rows else 0,
        "server_latency_ms": {"p50": round(pct(latencies, 0.5), 1), "p95": round(pct(latencies, 0.95), 1)},
        "end_to_end_latency_ms": {
            "p50": round(pct(client_latencies, 0.5), 1),
            "p95": round(pct(client_latencies, 0.95), 1),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="evaluate a deployed endpoint instead of the in-process assistant")
    ap.add_argument("--sample", type=int, default=0, help="limit answer-relevance questions (0 = all)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "artifacts" / "eval"))
    ap.add_argument("--min-hit-at-k", type=float, default=0.0, help="fail (exit 1) below this retrieval hit@k")
    args = ap.parse_args()

    s = get_settings()
    faq = read_csv(s.data_dir / "faq_qa.csv")
    report: dict = {"settings": {"embeddings": s.embeddings_provider, "llm": s.llm_provider, "top_k": s.top_k}}

    report["intent"] = eval_intents(s.data_dir, args.seed)
    assistant = None
    if not args.url:
        assistant = CampusAssistant.from_settings(s)
        report["retrieval"] = eval_retrieval(assistant, faq, s.top_k)
    report["answers"] = eval_answers(assistant, faq, args.url, args.sample, args.seed)
    if args.url:
        report["target"] = args.url

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (out / f"eval-{stamp}.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))

    if assistant is not None and args.min_hit_at_k:
        hit = report["retrieval"]["all"][f"hit@{s.top_k}"]
        if hit < args.min_hit_at_k:
            print(f"FAIL: retrieval hit@{s.top_k}={hit} < {args.min_hit_at_k}")
            sys.exit(1)


if __name__ == "__main__":
    main()
