import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException

from app.api import api
from app.common.exceptions import (
    BusinessException,
    business_exception_handler,
    global_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from app.common.response import Response
from app.config import settings
from sqlalchemy import inspect

from app.database import SessionLocal, engine, init_db
from app.services import agent_runtime_service, agent_store_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.INIT_DB_ON_STARTUP:
        await asyncio.to_thread(init_db)
    if engine is not None and await asyncio.to_thread(inspect(engine).has_table, "agent_runs"):
        await asyncio.to_thread(agent_store_service.recover_interrupted_runs, SessionLocal)
    if settings.KB_WARMUP_ON_STARTUP:
        from app.services import kb_service

        await asyncio.to_thread(kb_service.warmup)
    try:
        yield
    finally:
        await agent_runtime_service.stop_workers()
        if engine is not None:
            engine.dispose()


app = FastAPI(
    title=settings.APP_NAME, version=settings.APP_VERSION, lifespan=lifespan
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api)
app.add_exception_handler(BusinessException, business_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)


@app.get("/", response_model=Response)
def root():
    return Response.success(message="财税智能助手后端正在运行")
