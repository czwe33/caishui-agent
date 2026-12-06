"""规则检索的文档级标注评估，和Agent最终回答准确性分开统计。"""

import argparse
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from time import perf_counter

from app.config import BASE_DIR, settings
from app.schemas.evaluation import RetrievalCase
from app.services import kb_service


def retrieval_metrics(ranked_ids, relevant_ids):
    relevant = set(relevant_ids)
    if not relevant or len(ranked_ids) != len(set(ranked_ids)):
        raise ValueError("排序样本应有相关文档，返回结果不能重复")
    metrics = {}
    for k in (1, 2, 3):
        retrieved = ranked_ids[:k]
        hits = len(set(retrieved) & relevant)
        metrics[f"precision_at_{k}"] = hits / k
        metrics[f"recall_at_{k}"] = hits / len(relevant)
        metrics[f"hit_at_{k}"] = float(hits > 0)
        dcg = sum(1 / math.log2(index + 2) for index, value in enumerate(retrieved) if value in relevant)
        ideal = sum(1 / math.log2(index + 2) for index in range(min(k, len(relevant))))
        metrics[f"ndcg_at_{k}"] = dcg / ideal
    metrics["reciprocal_rank"] = next((1 / (index + 1) for index, value in enumerate(ranked_ids) if value in relevant), 0)
    return metrics


def _corpus_digest():
    rules = kb_service.load_rules()
    return hashlib.sha256(json.dumps(rules, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def evaluate_retrieval(split="dev", strategy="dense", dataset=None):
    path = Path(dataset) if dataset else BASE_DIR / "data" / "evaluation_cases" / "retrieval.json"
    raw = path.read_bytes()
    cases = [RetrievalCase.model_validate(item) for item in json.loads(raw)]
    if len({case.id for case in cases}) != len(cases):
        raise ValueError("检索样本编号重复")
    cases = [case for case in cases if split == "all" or case.split == split]
    before = _corpus_digest()
    kb_service.get_embedding_fn()
    rows = []
    for case in cases:
        eligible = {rule["id"]: rule["content"] for rule in kb_service.get_rules(case.company_id, case.month)}
        relevant = set(case.relevant_ids)
        if not relevant.issubset(eligible):
            raise ValueError(f"{case.id}的相关规则不在适用范围，需先核对标注")
        if case.evidence is not None and (
            case.evidence.keys() != relevant
            or any(not quote.strip() or quote not in eligible[rule_id] for rule_id, quote in case.evidence.items())
        ):
            raise ValueError(f"{case.id}的标注规则缺少有效原文依据")
        started = perf_counter()
        rules = kb_service.search_rules(case.query, case.company_id, case.month, strategy=strategy)
        ids = [rule["id"] for rule in rules]
        report_case = case.model_dump(exclude={"evidence"} if case.evidence is None else None)
        rows.append({**report_case, "retrieved_ids": ids, "eligible_ids": sorted(eligible),
                     "elapsed_ms": round((perf_counter() - started) * 1000, 2),
                     "scope_violations": len(set(ids) - eligible.keys()), "metrics": retrieval_metrics(ids, case.relevant_ids)})
    scopes = []
    corpus = kb_service.load_rules()
    for company in sorted({case.company_id for case in cases}):
        for month in ("2025-12", "2026-01", "2026-08", "2026-09", "2026-10"):
            date_number = int(month.replace("-", "") + "01")
            expected = {rule["id"] for rule in corpus if company in rule["metadata"]["company_ids"] and rule["metadata"]["enabled"] and rule["metadata"]["effective_from"] <= date_number}
            exact = {rule["id"] for rule in kb_service.get_rules(company, month)}
            semantic = {rule["id"] for rule in kb_service.search_rules("当前适用规则", company, month, strategy=strategy)}
            scopes.append({"company_id": company, "month": month, "expected_ids": sorted(expected), "exact_ids": sorted(exact), "semantic_ids": sorted(semantic), "passed": exact == expected and semantic.issubset(expected)})
    # 适用规则全部有效时，只能核对是否召回，不能验证能否把正确依据排在其他规则前面。
    rankable = [row for row in rows if set(row["eligible_ids"]) - set(row["relevant_ids"])]
    return {
        "suite": "retrieval-v1", "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "embedding": settings.EMBEDDING_MODEL_NAME, "split": split, "strategy": strategy,
        "passage_top_k": settings.KB_PASSAGE_TOP_K if strategy == "passage" else None,
        "dataset_sha256": hashlib.sha256(raw).hexdigest(), "dataset": str(path), "families": len({case.family or case.id for case in cases}), "corpus_sha256": before,
        "corpus_unchanged": before == _corpus_digest(), "samples": rows, "scope_cases": scopes,
        "aggregate": {**{key: round(mean(row["metrics"][key] for row in rows), 6) for key in rows[0]["metrics"]},
                      "samples": len(rows), "scope_violations": sum(row["scope_violations"] for row in rows),
                      "rankable_samples": len(rankable),
                      "rankable_hit_at_1": round(mean(row["metrics"]["hit_at_1"] for row in rankable), 6) if rankable else None,
                      "scope_passed": sum(row["passed"] for row in scopes), "scope_total": len(scopes)},
    }


def main():
    parser = argparse.ArgumentParser(description="规则检索Precision/Recall/MRR/nDCG测评，不调用生成模型")
    parser.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    parser.add_argument("--strategy", choices=("dense", "passage"), default="dense")
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(BASE_DIR.parent.resolve()) or output.exists():
        parser.error("报告必须位于项目内的新文件")
    report = evaluate_retrieval(args.split, args.strategy, args.dataset)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["aggregate"], ensure_ascii=False))


if __name__ == "__main__":
    main()
