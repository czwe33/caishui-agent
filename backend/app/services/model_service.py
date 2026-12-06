"""统一记录实际模型调用耗时和供应商返回的用量，不估造 token。"""

import asyncio
from time import perf_counter

from langchain_core.callbacks import AsyncCallbackHandler
from openai import APIConnectionError

from app.common.exceptions import BusinessException
from app.config import settings


class ModelRetriesExhausted(BusinessException):
    pass


class _StreamProgress(AsyncCallbackHandler):
    def __init__(self):
        self.emitted = False

    async def on_llm_new_token(self, token, **kwargs):
        self.emitted = self.emitted or bool(token)


def get_usage(response):
    usage = getattr(response, "usage_metadata", None)
    if usage is not None:
        keys = ("input_tokens", "output_tokens", "total_tokens")
        result = {key: usage.get(key) for key in keys}
    else:
        raw = (getattr(response, "response_metadata", None) or {}).get("token_usage")
        if not isinstance(raw, dict):
            return None
        result = {"input_tokens": raw.get("prompt_tokens"), "output_tokens": raw.get("completion_tokens"), "total_tokens": raw.get("total_tokens")}
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in result.values()):
        return None
    return result


async def invoke_model(model, messages, record, config=None):
    started = perf_counter()
    progress = _StreamProgress()
    if config is not None:
        config = {**config, "callbacks": [progress]}
    try:
        for attempt in range(settings.LLM_MAX_RETRIES + 1):
            record["attempt_count"] = attempt + 1
            try:
                response = await model.ainvoke(messages, config=config) if config is not None else await model.ainvoke(messages)
            except Exception as exc:
                record["error_type"] = type(exc).__name__
                transient = isinstance(exc, (TimeoutError, APIConnectionError)) or getattr(exc, "status_code", None) in (
                    408, 429, 500, 502, 503, 504,
                )
                if not transient:
                    raise
                record.setdefault("attempt_errors", []).append(type(exc).__name__)
                if progress.emitted or attempt == settings.LLM_MAX_RETRIES:
                    raise ModelRetriesExhausted(message=f"模型请求失败（已尝试 {attempt + 1} 次），请稍后继续", code=503) from exc
                await asyncio.sleep(0.2 * 2 ** attempt)
            else:
                record.pop("error_type", None)
                record["usage"] = get_usage(response)
                record["model"] = getattr(model, "model_name", None)
                return response
    finally:
        record["elapsed_ms"] = round((perf_counter() - started) * 1000, 2)
