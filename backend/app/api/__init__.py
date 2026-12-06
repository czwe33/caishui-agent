from fastapi import APIRouter

from app.api.health import router as health_router
from app.api.auth import router as auth_router
from app.api.user import router as user_router
from app.api.company import router as company_router
from app.api.invoice import router as invoice_router
from app.api.bank_transaction import router as bank_transaction_router
from app.api.summary import router as summary_router
from app.api.ai import router as ai_router
from app.api.agent_memory import router as memory_router
from app.api.agent_definition import router as agent_definition_router
from app.api.kb import router as kb_router
from app.api.pending_issue import router as pending_issue_router


api = APIRouter(prefix="/api")
api.include_router(health_router)
api.include_router(auth_router)
api.include_router(user_router)
api.include_router(company_router)
api.include_router(invoice_router)
api.include_router(bank_transaction_router)
api.include_router(summary_router)
api.include_router(ai_router)
api.include_router(memory_router)
api.include_router(agent_definition_router)
api.include_router(kb_router)
api.include_router(pending_issue_router)
