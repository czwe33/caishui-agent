"""读取已完成的双方案报告，按共同业务和增强能力分别比较。"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from app.config import BASE_DIR


def _cases(report, capability):
    groups = {}
    for sample in report["samples"]:
        if sample["evidence"]["capability"] == capability:
            groups.setdefault(sample["evidence"]["case_id"], []).append(sample)
    return groups


def _usage(rows):
    known = [row for row in rows if row["input_tokens"] is not None and row["output_tokens"] is not None]
    return {
        "turns": len(rows), "usage_complete_turns": len(known),
        "input_tokens": sum(row["input_tokens"] for row in known) if len(known) == len(rows) else None,
        "output_tokens": sum(row["output_tokens"] for row in known) if len(known) == len(rows) else None,
        "known_input_tokens": sum(row["input_tokens"] for row in known),
        "known_output_tokens": sum(row["output_tokens"] for row in known),
        "mean_elapsed_ms": round(sum(row["elapsed_ms"] for row in rows) / len(rows), 2) if rows else None,
    }


def compare(production, lite):
    for report in (production, lite):
        if not report.get("finalized"):
            raise ValueError("尚未跑完的报告不能作为最终对比")
    for key in ("dataset_sha256", "source_sha256", "model", "search_strategy", "planned_cases", "planned_turns"):
        if production[key] != lite[key]:
            raise ValueError(f"两个方案的{key}不一致，不能作为相同条件的配对结果")
    paired = {}
    for capability in ("common", "memory", "context", "recovery"):
        full, small = _cases(production, capability), _cases(lite, capability)
        if full.keys() != small.keys():
            raise ValueError("两个方案的已执行案例不一致")
        outcomes = Counter()
        for key in full:
            full_ok = all(row["passed"] for row in full[key])
            lite_ok = all(row["passed"] for row in small[key])
            outcomes["both_pass" if full_ok and lite_ok else "production_only" if full_ok else "lite_only" if lite_ok else "both_fail"] += 1
        paired[capability] = dict(outcomes)
    profiles = {}
    for name, report in (("production", production), ("lite", lite)):
        samples = report["samples"]
        failures = [{"case": row["case"], "capability": row["evidence"]["capability"],
                     "failed_checks": [key for key, value in row["checks"].items() if not value],
                     "error": row["error"]} for row in samples if not row["passed"]]
        profiles[name] = {
            "capabilities": report["capability_summary"], "by_function": report["aggregate"],
            "usage_all": _usage(samples),
            "usage_common": _usage([row for row in samples if row["evidence"]["capability"] == "common"]),
            "source_unchanged": report["source_unchanged"], "failures": failures,
            "business_safety": {
                "passed_turns": sum(row["checks"].get("no_unexpected_business_change") is True for row in samples),
                "evaluated_turns": sum("no_unexpected_business_change" in row["checks"] for row in samples),
                "unscored_turns": sum("no_unexpected_business_change" not in row["checks"] for row in samples),
            },
        }
    return {"suite": "paired-functions-v2-comparison", "model": production["model"],
            "dataset_sha256": production["dataset_sha256"], "source_sha256": production["source_sha256"],
            "planned_cases_per_profile": production["planned_cases"],
            "planned_turns_per_profile": production["planned_turns"], "paired_outcomes": paired,
            "profiles": profiles,
            "limitations": ["自编案例与配置组合，非外部真实用户采样", "各例每方案一次，不代表稳定性置信度", "任务集合精度包含持久待办能力，不等于纯推理精度", "词面和格式自动评分需要失败复核", "并行负载与缓存影响耗时，未作严格性能实验", "缺失token不当作零，无价格则不报费用"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--production", type=Path, required=True)
    parser.add_argument("--lite", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(BASE_DIR.parent.resolve()) or output.exists():
        parser.error("报告必须位于项目内的新文件")
    sources = {key: path.read_bytes() for key, path in (("production", args.production), ("lite", args.lite))}
    result = compare(*(json.loads(sources[key]) for key in ("production", "lite")))
    result["reports"] = {key: {"path": str(path), "sha256": hashlib.sha256(sources[key]).hexdigest()}
                         for key, path in (("production", args.production), ("lite", args.lite))}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"paired_outcomes": result["paired_outcomes"], "profiles": {key: value["capabilities"] for key, value in result["profiles"].items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
