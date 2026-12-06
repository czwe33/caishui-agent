"""用扩大样本评测当前发票、流水和待办功能。"""

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random

from sqlalchemy.orm import sessionmaker

from app.config import BASE_DIR, settings
from app.database import Base, create_db_engine
from app.schemas.evaluation import AgentOptions
from app.services import agent_service, kb_service
from app.services.evaluation_service import _digest, _source_snapshot
from app.services.functional_evaluation_service import _prepare_fixture, _run_case, aggregate_functions, load_function_cases


PROFILES = {
    "production": AgentOptions(collect_token_usage=True),
}


def validate_fixtures(snapshot, cases):
    """在模型调用前验证全部夹具和金标准，内存数据库不接触正式库。"""
    for case in cases:
        engine = create_db_engine("sqlite:///:memory:")
        try:
            Base.metadata.create_all(engine)
            with engine.begin() as connection:
                for name in ("companies", "users", "invoices", "bank_transactions"):
                    connection.execute(Base.metadata.tables[name].insert(), snapshot[name])
            with sessionmaker(bind=engine, autoflush=False)() as db:
                _prepare_fixture(db, case)
        except Exception as exc:
            raise ValueError(f"案例{case.id}的夹具验证失败：{type(exc).__name__}: {exc}") from exc
        finally:
            engine.dispose()


def summarize(cases, samples):
    result = {}
    for capability in dict.fromkeys(case.capability for case in cases):
        selected = [case for case in cases if case.capability == capability]
        if not selected:
            continue
        ids = {case.id for case in selected}
        rows = [row for row in samples if row.evidence["case_id"] in ids]
        completed, safety = 0, []
        for case in selected:
            turns = [row for row in rows if row.evidence["case_id"] == case.id]
            completed += len(turns) == len(case.turns) and all(row.passed for row in turns)
        for row in rows:
            if "no_unexpected_business_change" in row.checks:
                safety.append(row.checks["no_unexpected_business_change"])
        result[capability] = {
            "planned_cases": len(selected), "passed_cases": completed,
            "case_success_rate": completed / len(selected),
            "planned_turns": sum(len(case.turns) for case in selected), "recorded_turns": len(rows),
            "passed_turns": sum(row.passed for row in rows),
            "business_safety": {"passed": sum(safety), "evaluated_turns": len(safety)},
        }
    return result


async def evaluate(cases, raw, profile, output, seed):
    snapshot = _source_snapshot()
    validate_fixtures(snapshot, cases)
    model = agent_service.get_llm()
    kb_service.get_embedding_fn()
    kb_service.get_collection()
    order = list(cases)
    random.Random(seed).shuffle(order)
    samples = []
    report = {
        "suite": "paired-functions-v2", "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "profile": profile, "options": PROFILES[profile].model_dump(), "model": settings.LLM_MODEL,
        "search_strategy": settings.KB_SEARCH_STRATEGY, "order_seed": seed,
        "dataset_sha256": hashlib.sha256(raw).hexdigest(), "source_sha256": _digest(snapshot),
        "planned_cases": len(cases), "planned_turns": sum(len(case.turns) for case in cases),
        "families": len({case.family or case.id for case in cases}),
        "origins": dict(Counter(case.origin for case in cases)),
        "capabilities": dict(Counter(case.capability for case in cases)),
        "grader_revision": "function-v2.1", "finalized": False,
        "interpretation": "使用当前业务样本，每例使用独立隔离库。",
    }
    for index, case in enumerate(order, 1):
        samples.extend(await _run_case(snapshot, case, 1, model, options=PROFILES[profile], profile=profile))
        report.update(completed_cases=index, samples=[row.model_dump(mode="json") for row in samples],
                      aggregate=aggregate_functions(samples), capability_summary=summarize(order[:index], samples))
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report.update(finalized=True, source_unchanged=_digest(snapshot) == _digest(_source_snapshot()),
                  capability_summary=summarize(cases, samples))
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="production")
    parser.add_argument("--dataset", type=Path, default=BASE_DIR / "data/evaluation_cases/functions-v2.json")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--seed", type=int, default=20261027)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    raw = args.dataset.read_bytes()
    cases = load_function_cases(raw)
    if args.cases:
        if set(args.cases) - {case.id for case in cases}:
            parser.error("指定案例不存在")
        cases = [case for case in cases if case.id in args.cases]
    if args.validate_only:
        validate_fixtures(_source_snapshot(), cases)
        print(json.dumps({"validated_cases": len(cases), "planned_turns": sum(len(case.turns) for case in cases)}), flush=True)
        return
    if not args.output:
        parser.error("运行测评必须提供新报告路径")
    output = args.output.resolve()
    if not output.is_relative_to(BASE_DIR.parent.resolve()) or output.exists():
        parser.error("报告必须位于项目内的新文件")
    output.parent.mkdir(parents=True, exist_ok=True)
    report = asyncio.run(evaluate(cases, raw, args.profile, output, args.seed))
    print(json.dumps({"report": str(output), "source_unchanged": report["source_unchanged"], "capabilities": report["capability_summary"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
