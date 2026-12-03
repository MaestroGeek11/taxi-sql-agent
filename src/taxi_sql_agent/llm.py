"""The one place that talks to the Anthropic API: every call is timed, priced and traced (D3).

Only HTTP 429 (rate limited) is retried: we wait (the server's retry-after, else exponential
back-off with jitter), write a `retry` event, and try again. Any other API error ends the run
with the SDK's own message, which the agent records as an `error` event.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass

import anthropic
from dotenv import dotenv_values

from . import config

SETTINGS = {
    "max_tokens": config.MAX_TOKENS,
    "thinking": config.THINKING,
    "effort": config.EFFORT,
    "timeout_s": config.API_TIMEOUT_S,
    "sdk_max_retries": config.API_MAX_RETRIES,
    "rate_limit_retries": config.RATE_LIMIT_RETRIES,
    "prompt_cache": config.PROMPT_CACHE,
}


class MissingApiKey(RuntimeError):
    """No key in .env."""


class ModelError(Exception):
    """The response can't be used: a refusal, a cut-off at max_tokens, an unexpected stop."""


def load_api_key() -> str:
    """Read the key from .env without putting it into the process environment (D9)."""
    values = dotenv_values(config.ENV_PATH) if config.ENV_PATH.exists() else {}
    key = (values.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        raise MissingApiKey("no ANTHROPIC_API_KEY in .env: copy .env.example to .env and add your key")
    return key


def make_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key=api_key, timeout=config.API_TIMEOUT_S, max_retries=config.API_MAX_RETRIES
    )


@dataclass
class Totals:
    """Running totals for one run (the run_end line is written from these)."""

    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    model_ms: float = 0.0
    retries: int = 0

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens


def cost_usd(model: str, usage) -> float:
    """Estimated cost at list price (config.PRICES). Thinking tokens are billed as output."""
    price = config.PRICES[model]
    return (
        usage.input_tokens * price["input"]
        + usage.output_tokens * price["output"]
        + (usage.cache_creation_input_tokens or 0) * price["cache_write"]
        + (usage.cache_read_input_tokens or 0) * price["cache_read"]
    ) / 1_000_000


def describe_content(content) -> list[dict]:
    """The response blocks in a form a person can read in the trace."""
    out = []
    for block in content:
        if block.type == "thinking":
            out.append({"type": "thinking", "summary": block.thinking})
        elif block.type == "text":
            out.append({"type": "text", "text": block.text})
        elif block.type == "tool_use":
            out.append({"type": "tool_use", "id": block.id, "name": block.name, "input": block.input})
        else:  # e.g. redacted_thinking: encrypted, nothing readable to keep
            out.append({"type": block.type})
    return out


def text_of(content) -> str:
    return "\n".join(block.text for block in content if block.type == "text").strip()


def _retry_after_s(exc: anthropic.APIStatusError) -> float | None:
    try:
        return float(exc.response.headers["retry-after"])
    except (KeyError, TypeError, ValueError):
        return None


def call(client, trace, totals: Totals, *, step: str, model: str, prompt_version: str,
         system: str, messages: list, tools: list | None = None):
    """One Messages API call. Writes `retry` events (429 only) and one `model_call` event."""
    call_index = totals.model_calls + 1
    if config.PROMPT_CACHE:
        # The cached prefix is tools, then system (the API's order), so this one marker covers both.
        # The question and everything after it come later in `messages` and are never cached.
        system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    kwargs = {
        "model": model,
        "max_tokens": config.MAX_TOKENS,
        "system": system,
        "messages": messages,
        "thinking": config.THINKING,
        "output_config": {"effort": config.EFFORT},
    }
    if tools:
        kwargs["tools"] = tools

    attempt = 0
    while True:
        started = time.perf_counter()
        try:
            response = client.messages.create(**kwargs)
            break
        except anthropic.RateLimitError as exc:
            if attempt >= config.RATE_LIMIT_RETRIES:
                raise
            attempt += 1
            totals.retries += 1
            # Jitter, so concurrent runs that hit the limit together don't all retry together.
            wait_s = _retry_after_s(exc) or min(2.0**attempt, 30.0) + random.uniform(0, 1)
            trace.event(
                "retry", step=step, call_index=call_index, attempt=attempt, status=429,
                wait_s=round(wait_s, 2), request_id=getattr(exc, "request_id", None),
                message=str(exc)[:500],
            )
            time.sleep(wait_s)
    latency_ms = round((time.perf_counter() - started) * 1000, 1)

    usage = response.usage
    cache_read = usage.cache_read_input_tokens or 0
    cache_write = usage.cache_creation_input_tokens or 0
    cost = cost_usd(model, usage)
    totals.model_calls += 1
    totals.input_tokens += usage.input_tokens
    totals.output_tokens += usage.output_tokens
    totals.cache_read_tokens += cache_read
    totals.cache_write_tokens += cache_write
    totals.cost_usd += cost
    totals.model_ms += latency_ms

    trace.event(
        "model_call",
        step=step,
        call_index=call_index,
        model=response.model,
        prompt_version=prompt_version,
        settings=SETTINGS,
        messages_in=len(messages),
        tools_offered=[t["name"] for t in tools] if tools else [],
        latency_ms=latency_ms,
        request_id=getattr(response, "_request_id", None),
        stop_reason=response.stop_reason,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        cost_usd=round(cost, 6),
        tools_called=[b.name for b in response.content if b.type == "tool_use"],
        usage=usage.model_dump(mode="json"),
        **trace.payload("response", describe_content(response.content), field="response"),
    )

    if response.stop_reason == "refusal":
        raise ModelError(f"the model refused on the {step} call (stop_reason=refusal)")
    if response.stop_reason == "max_tokens":
        raise ModelError(f"the {step} response hit max_tokens={config.MAX_TOKENS} before finishing")
    if response.stop_reason not in ("end_turn", "tool_use"):
        raise ModelError(f"unexpected stop_reason {response.stop_reason!r} on the {step} call")
    return response
