"""显式导入种子数据，不覆盖已有业务或聊天记录。"""

import argparse
import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import BASE_DIR
from app.database import Base, engine, init_db
from app.models import (
    AgentCapability, AgentCapabilityRevision, AgentDefinition, AgentDefinitionRevision,
    BankTransaction, Company, Invoice, User,
)
from app.schemas.bank_transaction import BankTransactionResponse
from app.schemas.company import CompanyResponse
from app.schemas.invoice import InvoiceResponse
from app.schemas.user import UserSeed


def load_seed(path: Path):
    payload = json.loads(path.read_text(encoding="utf-8"))
    groups = [
        (Company, CompanyResponse, "companies", ("id",)),
        (User, UserSeed, "users", ("id",)),
        (Invoice, InvoiceResponse, "invoices", ("company_id", "invoice_no")),
        (BankTransaction, BankTransactionResponse, "bank_transactions", ("company_id", "transaction_no")),
    ]
    records = []
    for model, schema, name, keys in groups:
        rows = [schema.model_validate(item) for item in payload[name]]
        if not rows or len({tuple(getattr(item, key) for key in keys) for item in rows}) != len(rows):
            raise ValueError(f"{name}为空或存在重复业务编号")
        records.append((model, schema, rows, keys))
    companies = {item.id for item in records[0][2]}
    for user in records[1][2]:
        if set(user.permissions) - companies:
            raise ValueError("用户权限包含未知企业")
    if any(row.company_id not in companies for group in records[2:] for row in group[2]):
        raise ValueError("业务记录引用了不存在的企业")
    if any(row.direction not in ("收入", "支出") or row.amount <= 0 for row in records[3][2]):
        raise ValueError("银行方向或正数金额不符合数据约定")
    return records


def import_seed(db: Session, groups):
    try:
        # init_db 会预置能力目录，目录记录不影响首次导入业务数据。
        catalog = {model.__table__ for model in (AgentCapability, AgentCapabilityRevision,
                                                  AgentDefinition, AgentDefinitionRevision)}
        if any(db.scalar(select(func.count()).select_from(table))
               for table in Base.metadata.sorted_tables if table not in catalog):
            raise ValueError("数据库已有记录，拒绝覆盖；请为初次运行准备独立空数据库")
        for model, schema, rows, keys in groups:
            db.add_all(model(**row.model_dump()) for row in rows)
            db.flush()
            for expected in rows:
                key = tuple(getattr(expected, field) for field in keys)
                saved = db.get(model, key[0] if len(key) == 1 else key, populate_existing=True)
                if schema.model_validate(saved) != expected:
                    raise ValueError(f"{model.__tablename__}保存核验失败")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {model.__tablename__: len(rows) for model, _, rows, _ in groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=BASE_DIR / "data" / "seed.json")
    parser.add_argument("--check", action="store_true", help="只校验随包种子，不连接数据库")
    args = parser.parse_args()
    try:
        groups = load_seed(args.file)
        if args.check:
            counts = {model.__tablename__: len(rows) for model, _, rows, _ in groups}
        else:
            if engine is None:
                raise ValueError("请先在backend/.env配置独立DATABASE_URL")
            init_db()
            with Session(engine, autoflush=False) as db:
                counts = import_seed(db, groups)
        print(json.dumps({"checked_only": args.check, "counts": counts}, ensure_ascii=False))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"初始化未完成：{exc}\n")
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
