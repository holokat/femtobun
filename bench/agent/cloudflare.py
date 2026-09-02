"""Minimal Cloudflare AI Gateway client with no persisted credentials."""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Sequence


MODEL_PRICES_PER_MILLION = {
    "@cf/qwen/qwen2.5-coder-32b-instruct": {"input": 0.66, "output": 1.00},
    "@cf/moonshotai/kimi-k2.7-code": {"input": 0.95, "output": 4.00},
}


class GatewayError(RuntimeError):
    pass


@dataclass(frozen=True)
class Completion:
    content: Mapping[str, Any] | None
    raw_content: Any
    parse_error: str | None
    usage: Mapping[str, Any]
    latency_ms: float
    request_id: str | None


def wrangler_token(wrangler: str) -> str:
    completed = subprocess.run(
        [wrangler, "auth", "token", "--json"],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if completed.returncode:
        raise GatewayError(completed.stderr.strip() or "wrangler could not provide an OAuth token")
    try:
        value = json.loads(completed.stdout)
        token = value["token"]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise GatewayError("wrangler returned an invalid OAuth response") from error
    if not isinstance(token, str) or not token.isascii() or not token:
        raise GatewayError("wrangler returned an invalid OAuth token")
    return token


def estimated_cost(model: str, usage: Mapping[str, Any]) -> float:
    prices = MODEL_PRICES_PER_MILLION[model]
    input_tokens = int(usage.get("prompt_tokens", 0))
    output_tokens = int(usage.get("completion_tokens", 0))
    return (input_tokens * prices["input"] + output_tokens * prices["output"]) / 1_000_000


def maximum_call_cost(model: str, prompt_chars: int, max_tokens: int) -> float:
    prices = MODEL_PRICES_PER_MILLION[model]
    conservative_input_tokens = (prompt_chars + 2) // 3
    return (
        conservative_input_tokens * prices["input"] + max_tokens * prices["output"]
    ) / 1_000_000


def _json_content(value: Any) -> Mapping[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        raise GatewayError("model response content is not JSON text or an object")
    text = value.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        result = json.loads(text)
    except json.JSONDecodeError as error:
        raise GatewayError("model response is not one JSON object") from error
    if not isinstance(result, dict):
        raise GatewayError("model response must be one JSON object")
    return result


class GatewayClient:
    def __init__(self, *, account_id: str, gateway_id: str, wrangler: str):
        self.account_id = account_id
        self.gateway_id = gateway_id
        self.wrangler = wrangler
        self.token = wrangler_token(wrangler)
        self.url = (
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}"
            "/ai/v1/chat/completions"
        )

    def complete(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, str]],
        max_tokens: int,
        metadata: Mapping[str, str],
        response_schema: Mapping[str, Any] | None = None,
        disable_thinking: bool = False,
    ) -> Completion:
        payload = {
            "model": model,
            "messages": list(messages),
            "temperature": 0,
            "seed": 4242,
            "max_tokens": max_tokens,
        }
        if response_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "femtobun_capsule_response",
                    "strict": True,
                    "schema": dict(response_schema),
                },
            }
        if disable_thinking:
            payload["chat_template_kwargs"] = {"thinking": False}
        encoded_payload = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        started = time.perf_counter_ns()
        for authorization_attempt in range(2):
            request = urllib.request.Request(
                self.url,
                data=encoded_payload,
                method="POST",
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "cf-aig-gateway-id": self.gateway_id,
                    "cf-aig-metadata": json.dumps(metadata, separators=(",", ":")),
                    "Content-Type": "application/json",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=180) as response:
                    body = json.load(response)
                    request_id = response.headers.get("cf-ray")
                break
            except urllib.error.HTTPError as error:
                detail = error.read(4096).decode("utf-8", errors="replace")
                if error.code == 401 and authorization_attempt == 0:
                    self.token = wrangler_token(self.wrangler)
                    continue
                raise GatewayError(f"Cloudflare returned HTTP {error.code}: {detail}") from error
            except (OSError, json.JSONDecodeError) as error:
                raise GatewayError(f"Cloudflare request failed: {error}") from error
        latency_ms = (time.perf_counter_ns() - started) / 1_000_000
        container = body.get("result", body) if isinstance(body, dict) else {}
        choices = container.get("choices", []) if isinstance(container, dict) else []
        if not choices or not isinstance(choices[0], dict):
            raise GatewayError("Cloudflare response has no completion choice")
        message = choices[0].get("message", {})
        usage = container.get("usage", body.get("usage", {}))
        raw_content = message.get("content")
        try:
            content = _json_content(raw_content)
            parse_error = None
        except GatewayError as error:
            content = None
            parse_error = str(error)
        return Completion(
            content=content,
            raw_content=raw_content,
            parse_error=parse_error,
            usage=usage if isinstance(usage, dict) else {},
            latency_ms=latency_ms,
            request_id=request_id,
        )
