from datetime import datetime, timezone

from sqlalchemy import DDL, DateTime, create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.schema import CreateColumn

from app.common.exceptions import BusinessException
from app.config import settings


def _utc_now():
    """时间字段保存 UTC，业务日期不参与时区换算。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_db_engine(database_url: str):
    """创建连接引擎；只有使用连接时才访问数据库。"""
    options = {"pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    db_engine = create_engine(database_url, **options)
    if db_engine.dialect.name == "sqlite":
        # 本地模型测试也需要真正检查外键。
        @event.listens_for(db_engine, "connect")
        def enable_foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")

    return db_engine


engine = create_db_engine(settings.DATABASE_URL) if settings.DATABASE_URL else None
SessionLocal = sessionmaker(bind=engine, autoflush=False)


def get_db():
    if engine is None:
        raise BusinessException(message="请先配置后端 DATABASE_URL", code=503)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class Base(DeclarativeBase):
    # 仅共享时间字段，每个模型自行定义字符串或联合主键。
    create_time: Mapped[datetime] = mapped_column(
        DateTime, default=_utc_now, nullable=False, comment="创建时间（UTC）"
    )
    update_time: Mapped[datetime] = mapped_column(
        DateTime,
        default=_utc_now,
        onupdate=_utc_now,
        nullable=False,
        comment="更新时间（UTC）",
    )


def init_db():
    """通过 ORM 初始化表，并补齐已有数据库的结构。"""
    # 导入模型包，确保全部表都注册到 Base.metadata。
    import app.models
    from app.services.agent_definition_service import seed_catalog

    if engine is None:
        raise BusinessException(message="请先配置后端 DATABASE_URL", code=503)
    with engine.begin() as connection:
        Base.metadata.create_all(bind=connection)
        inspector = inspect(connection)
        for table in Base.metadata.sorted_tables:
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                definition = CreateColumn(column).compile(dialect=connection.dialect)
                connection.execute(DDL(f"ALTER TABLE {table.name} ADD COLUMN {definition}"))
        for index in app.models.AgentRun.__table__.indexes:
            index.create(connection, checkfirst=True)
        with Session(bind=connection) as db:
            seed_catalog(db)
