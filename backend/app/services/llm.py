"""Google Gemini LLM provider helpers with retry and fallback support."""

from typing import TypeVar

from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel

from app.config import get_settings

SchemaT = TypeVar("SchemaT", bound=BaseModel)
settings = get_settings()


def get_primary_llm(temperature: float = 0.1) -> ChatGoogleGenerativeAI:
    """Return primary Gemini model."""
    if not settings.gemini_api_key:
        raise RuntimeError("Missing GEMINI_API_KEY in environment.")
    return ChatGoogleGenerativeAI(
        api_key=settings.gemini_api_key,
        model=settings.gemini_primary_model,
        temperature=temperature,
        max_retries=1,
        timeout=30,
    )


def get_fallback_llm(temperature: float = 0.1) -> ChatGoogleGenerativeAI:
    """Return secondary Gemini fallback model for malformed output or rate-limit resilience."""
    if not settings.gemini_api_key:
        raise RuntimeError("Missing GEMINI_API_KEY in environment.")
    return ChatGoogleGenerativeAI(
        api_key=settings.gemini_api_key,
        model=settings.gemini_fallback_model,
        temperature=temperature,
        max_retries=1,
        timeout=30,
    )


async def invoke_structured_with_fallback(
    schema: type[SchemaT],
    messages: list,
    temperature: float = 0.1,
) -> tuple[SchemaT, str | None]:
    """Invoke structured output on primary Gemini model, falling back on error."""
    primary_llm = get_primary_llm(temperature=temperature).with_structured_output(schema)
    try:
        result = await primary_llm.ainvoke(messages)
        return result, None
    except Exception as primary_exc:
        fallback_llm = get_fallback_llm(temperature=temperature).with_structured_output(schema)
        result = await fallback_llm.ainvoke(messages)
        note = (
            f"Used fallback model ({settings.gemini_fallback_model}) after primary "
            f"({settings.gemini_primary_model}) failed: {primary_exc}"
        )
        return result, note