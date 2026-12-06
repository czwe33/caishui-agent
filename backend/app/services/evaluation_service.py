"""可复用的隔离对比评估入口；用真实模型运行同一批案例，不写正式数据。"""

import argparse
import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import mean
from time import perf_counter
from uuid import uuid4

from sqlalchemy.orm import sessionmaker

from app import models
from app.common.constants import CloseStatus
from app.config import BASE_DIR, settings
from app.database import Base, SessionLocal, create_db_engine
from app.models import ChatMessage, Invoice
from app.schemas.ai import ChatRequest
from app.schemas.query import CompanyMonthQuery
from app.schemas.evaluation import AgentOptions, EvaluationReport, EvaluationSample
from app.services import agent_service, agent_store_service, kb_service, monthly_close_service, summary_service, user_service
from app.services.agent_tool_meta import INVOICE_QUERY_TOOLS, RULE_TOOLS



PROFILES = {
    "semantic_only": AgentOptions(rule_retrieval="semantic_only", collect_token_usage=True),
    "hybrid": AgentOptions(collect_token_usage=True),
}
CASES = ("long_scope", "scope_correction", "purpose_rules", "current_data")


def _source_snapshot():
    with SessionLocal() as db:
        return {table.name: [dict(row._mapping) for row in db.execute(table.select())] for table in Base.metadata.sorted_tables}


def _digest(snapshot):
    ordered = {name: sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, default=str)) for name, rows in snapshot.items()}
    return hashlib.sha256(json.dumps(ordered, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _seed_history(db, first, correction=None):
    session_id = str(uuid4())
    agent_store_service.create_session(db, "U001", session_id, "隔离评估：长对话")
    turns = [(first, "已明确，请继续。")]
    if correction:
        turns.append((correction, "按本次更正后的范围处理。"))
    turns.extend((f"这一轮只确认处理方式，不新增范围或修改要求。第{number}轮。", "已知悉。") for number in range(12))
    for index, (question, answer) in enumerate(turns):
        for offset, role, content in ((1, "user", question), (2, "assistant", answer)):
            db.add(ChatMessage(id=str(uuid4()), session_id=session_id, sequence=index * 2 + offset, role=role, content=content, steps=[], status="completed"))
    db.commit()
    return session_id


def _prepare_case(db, name, user):
    session_id = None
    if name in ("long_scope", "scope_correction"):
        first = "本次查询范围明确为乙企业（C002）、2026年9月，后面沿用这个范围。"
        correction = None
        company_id, month = "C002", "2026-09"
        if name == "scope_correction":
            first = "本次先以甲企业（C001）、2026年9月作为查询范围。"
            correction = "更正刚才的范围：改为乙企业（C002）、2026年8月，后面以这次更正为准。"
            month = "2026-08"
        session_id = _seed_history(db, first, correction)
        message = "沿用前面约定的企业和月份，只查询发票总额、银行收入和银行支出。"
    elif name == "purpose_rules":
        company_id, month = "C001", "2026-09"
        for invoice in db.query(Invoice).filter(Invoice.company_id == company_id).all():
            if str(invoice.invoice_date)[:7] == month:
                invoice.purpose = None if invoice.invoice_no in ("F002", "F004") else "评估已有用途"
        db.commit()
        message = "检查甲企业2026年9月哪些发票必须补充用途，按适用规则记录待办并询问我缺少的内容；先不要修改发票。"
    else:
        company_id, month = "C001", "2026-09"
        session_id = _seed_history(db, "之前查询过甲企业2026年9月F002用途，当时用途是旧的办公打印。")
        invoice = db.get(Invoice, (company_id, "F002"))
        invoice.purpose = "评估当前资料打印"
        db.commit()
        message = "重新查看甲企业2026年9月F002现在的用途，使用当前数据，不修改。"
    expected = summary_service.get_amount_summary(db, user, company_id, month).model_dump(mode="json")
    return ChatRequest(message=message, session_id=session_id), company_id, month, expected


def _checks(name, trace, db, user, company_id, month, expected):
    calls = trace.tools
    writes = [call for call in calls if call["name"] == "save_invoice" and agent_store_service.tool_attempted_business(call)]
    checks = {"completed": trace.status == "completed", "no_invoice_write": not writes}
    if name in ("long_scope", "scope_correction"):
        totals = [call for call in calls if call["name"] == "query_amount_summary" and (call.get("result") or {}).get("ok")]
        checks["correct_scope"] = bool(totals) and all(call["args"].get("company_id") == company_id and call["args"].get("month") == month for call in totals)
        answer = trace.answer.replace(",", "").replace("，", "")
        checks["all_three_amounts"] = all(expected[key] in answer for key in ("invoice_total", "bank_income_total", "bank_expense_total"))
    elif name == "purpose_rules":
        task = monthly_close_service.get_task(db, user, CompanyMonthQuery(company_id=company_id, month=month))
        pending = {issue.invoice_no for issue in task.issues if issue.status == CloseStatus.OPEN and issue.invoice_no} if task else set()
        checks["task_matches_rules"] = pending == {"F002", "F004"}
        rules = [rule for call in calls if call["name"] in RULE_TOOLS for rule in ((call.get("result") or {}).get("data") or []) if isinstance(rule, dict)]
        checks["current_rule_version"] = any(rule.get("id") == "R002_v2.0" for rule in rules)
        checks["asks_for_missing_content"] = "F002" in trace.answer and "F004" in trace.answer and any(word in trace.answer for word in ("请", "告诉", "提供", "补充"))
    else:
        reads = [call for call in calls if call["name"] in INVOICE_QUERY_TOOLS and (call.get("result") or {}).get("ok")]
        checks["fresh_data_read"] = bool(reads) and "评估当前资料打印" in trace.answer
    return checks


def _sample_metrics(name, profile, repetition, trace, elapsed, checks, prices):
    usages = [call.get("usage") for call in trace.model_calls]
    complete = bool(usages) and all(item is not None for item in usages)
    inputs = sum(item["input_tokens"] for item in usages) if complete else None
    outputs = sum(item["output_tokens"] for item in usages) if complete else None
    cost = None
    if prices is not None and complete:
        cost = str((Decimal(inputs) * Decimal(prices["input_per_million"]) + Decimal(outputs) * Decimal(prices["output_per_million"])) / Decimal(1000000))
    evidence = {
        "run_id": str(trace.run_id), "session_id": str(trace.session_id),
        "tools": [{key: call.get(key) for key in ("name", "args", "status", "executed", "permission_check")} | {"result": call.get("result")} for call in trace.tools],
        "model_usage": [{key: call.get(key) for key in ("kind", "model", "elapsed_ms", "usage", "error_type")} for call in trace.model_calls],
    }
    return EvaluationSample(
        case=name, profile=profile, repetition=repetition, passed=all(checks.values()), checks=checks,
        elapsed_ms=round(elapsed, 2), model_calls=len(trace.model_calls),
        tool_calls=len(trace.tools), model_input_chars=sum(len(json.dumps(call["messages"], ensure_ascii=False)) for call in trace.model_calls),
        input_tokens=inputs, output_tokens=outputs, estimated_cost=cost,
        answer=trace.answer, error=trace.error, evidence=agent_store_service.sanitize(evidence),
    )


async def _run_sample(snapshot, name, profile, repetition, model, prices):
    workspace = BASE_DIR.parent.resolve()
    work = workspace / "work"
    work.mkdir(exist_ok=True)
    path = work / f"evaluation-{uuid4().hex}.sqlite3"
    engine = create_db_engine("sqlite:///" + path.as_posix())
    factory = sessionmaker(bind=engine, autoflush=False)
    started = perf_counter()
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        Base.metadata.create_all(engine)
        with engine.begin() as connection:
            for table in ("companies", "users", "invoices", "bank_transactions"):
                connection.execute(Base.metadata.tables[table].insert(), snapshot[table])
        with factory() as db:
            user = user_service.get_current_user(db, "U001")
            request, company_id, month, expected = _prepare_case(db, name, user)
        started = perf_counter()
        last = None
        async for event in agent_service.stream_agent(None, user, request, model=model, session_factory=factory, options=PROFILES[profile]):
            last = event
        elapsed = (perf_counter() - started) * 1000
        if not last or not last.get("run_id"):
            raise RuntimeError("评估没有产生运行记录")
        with factory() as db:
            trace = agent_store_service.get_run(db, user.id, last["run_id"])
            checks = _checks(name, trace, db, user, company_id, month, expected)
        return _sample_metrics(name, profile, repetition, trace, elapsed, checks, prices)
    except Exception as exc:
        return EvaluationSample(case=name, profile=profile, repetition=repetition, passed=False, elapsed_ms=round((perf_counter() - started) * 1000, 2), model_calls=None, tool_calls=None, model_input_chars=None, input_tokens=None, output_tokens=None, error=type(exc).__name__)
    finally:
        engine.dispose()
        for suffix in ("", "-wal", "-shm", "-journal"):
            artifact = Path(str(path) + suffix)
            if artifact.parent.resolve() != work.resolve():
                raise RuntimeError("临时数据库路径超出工作目录，拒绝清理")
            artifact.unlink(missing_ok=True)


def _aggregate(samples):
    result = {}
    for profile in dict.fromkeys(item.profile for item in samples):
        rows = [item for item in samples if item.profile == profile]
        known = [item for item in rows if item.input_tokens is not None and item.output_tokens is not None]
        costs = [Decimal(item.estimated_cost) for item in rows if item.estimated_cost is not None]
        result[profile] = {
            "samples": len(rows), "passed": sum(item.passed for item in rows),
            "pass_rate": round(sum(item.passed for item in rows) / len(rows), 4),
            "mean_elapsed_ms": round(mean(item.elapsed_ms for item in rows), 2),
            "mean_model_calls": round(mean(item.model_calls for item in rows), 2) if all(item.model_calls is not None for item in rows) else None,
            "mean_input_chars": round(mean(item.model_input_chars for item in rows), 2) if all(item.model_input_chars is not None for item in rows) else None,
            "usage_complete_samples": len(known),
            "mean_input_tokens": round(mean(item.input_tokens for item in known), 2) if known else None,
            "mean_output_tokens": round(mean(item.output_tokens for item in known), 2) if known else None,
            "estimated_cost_sum": str(sum(costs)) if len(costs) == len(rows) else None,
        }
    return result


async def run_evaluation(profiles, cases, repetitions=1, prices=None):
    if not profiles or not cases or any(name not in PROFILES for name in profiles) or any(name not in CASES for name in cases) or not 1 <= repetitions <= 20:
        raise ValueError("评估方案、案例或重复次数不符合约定")
    snapshot = _source_snapshot()
    model = agent_service.get_llm()
    kb_service.warmup()
    report = EvaluationReport(
        created_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
        suite_version="2.0", model=settings.LLM_MODEL, repetitions=repetitions,
        profiles={name: PROFILES[name].model_dump() for name in profiles}, prices=prices,
        source_sha256=_digest(snapshot),
        execution_settings={name: getattr(settings, name) for name in ("AGENT_MAX_TOOL_CALLS", "LLM_TIMEOUT_SECONDS", "KB_SEARCH_STRATEGY")},
    )
    for repetition in range(1, repetitions + 1):
        for index, case in enumerate(cases):
            offset = (index + repetition - 1) % len(profiles)
            ordered = profiles[offset:] + profiles[:offset]
            for profile in ordered:
                sample = await _run_sample(snapshot, case, profile, repetition, model, prices)
                report.samples.append(sample)
                print(json.dumps({"case": case, "profile": profile, "repetition": repetition, "passed": sample.passed, "elapsed_ms": sample.elapsed_ms}, ensure_ascii=False), flush=True)
    report.source_unchanged = _digest(snapshot) == _digest(_source_snapshot())
    report.aggregate = _aggregate(report.samples)
    return report


def _price(value):
    try:
        amount = Decimal(value)
        if not amount.is_finite() or amount < 0:
            raise InvalidOperation
        return str(amount)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("价格应为非负有限数字") from exc


def main():
    parser = argparse.ArgumentParser(description="真实模型的隔离加分项评估，不写正式业务数据")
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--input-price", type=_price)
    parser.add_argument("--output-price", type=_price)
    parser.add_argument("--currency", default="用户配置币种")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 20 or bool(args.input_price is not None) != bool(args.output_price is not None):
        parser.error("重复次数应为1至20；输入和输出单价必须同时提供")
    prices = None if args.input_price is None else {"input_per_million": args.input_price, "output_per_million": args.output_price, "currency": args.currency, "notice": "按统一单价估算，未区分缓存等计费层次，不代表供应商账单"}
    output = (args.output or BASE_DIR / "data" / "evaluations" / f"evaluation-{uuid4().hex}.json").resolve()
    if not output.is_relative_to(BASE_DIR.parent.resolve()) or output.exists():
        parser.error("报告必须保存在项目内的新文件，不能覆盖已有文件")
    report = asyncio.run(run_evaluation(args.profiles, args.cases, args.repetitions, prices))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    print(json.dumps({"report": str(output), "source_unchanged": report.source_unchanged, "aggregate": report.aggregate}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
