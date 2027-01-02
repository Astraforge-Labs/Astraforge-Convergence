# SPDX-License-Identifier: AGPL-3.0-only
"""Talks to AI providers. Each one becomes the same simple stream of events."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from urllib.parse import quote, urlsplit

from . import net
from .errors import AppError, Broken, ServiceError, UsageLimit

# kind: which request format the provider uses. local: may run on your own network over plain HTTP.
PRESETS = [
    dict(
        id="openai",
        name="OpenAI",
        kind="openai",
        base="https://api.openai.com/v1",
        key="required",
        logo="",
        help="Create a key at platform.openai.com. API use is billed separately from ChatGPT.",
    ),
    dict(
        id="chatgpt",
        name="ChatGPT plan",
        kind="chatgpt",
        base="https://api.openai.com/v1",
        key="sign-in",
        logo="",
        help="Uses your eligible ChatGPT plan. You sign in on OpenAI's own page.",
    ),
    dict(
        id="anthropic",
        name="Claude (Anthropic)",
        kind="anthropic",
        base="https://api.anthropic.com",
        key="required",
        logo="anthropic",
        help="Create a key at platform.claude.com. Claude app plans cannot be used here.",
    ),
    dict(
        id="gemini",
        name="Google Gemini",
        kind="gemini",
        base="https://generativelanguage.googleapis.com",
        key="required",
        logo="googlegemini",
        help="Create a key at aistudio.google.com.",
    ),
    dict(
        id="mistral",
        name="Mistral",
        kind="openai",
        base="https://api.mistral.ai/v1",
        key="required",
        logo="mistralai",
        help="Create a key at console.mistral.ai.",
    ),
    dict(
        id="deepseek",
        name="DeepSeek",
        kind="openai",
        base="https://api.deepseek.com",
        key="required",
        logo="deepseek",
        help="Create a key at platform.deepseek.com.",
    ),
    dict(
        id="openrouter",
        name="OpenRouter",
        kind="openai",
        base="https://openrouter.ai/api/v1",
        key="required",
        logo="openrouter",
        help="One key for many models. Create it at openrouter.ai.",
    ),
    dict(
        id="azure-openai",
        name="Azure OpenAI",
        kind="openai",
        base="",
        key="required",
        logo="",
        help="Address looks like https://NAME.openai.azure.com/openai/v1. The model is your deployment name.",
    ),
    dict(
        id="ollama",
        name="Ollama",
        kind="ollama",
        base="http://127.0.0.1:11434",
        key="none",
        local=True,
        logo="ollama",
        help="Free models on your own PC. Install Ollama and download a model first.",
    ),
    dict(
        id="lmstudio",
        name="LM Studio",
        kind="openai",
        base="http://127.0.0.1:1234/v1",
        key="optional",
        local=True,
        logo="",
        help="Start the local server in LM Studio first.",
    ),
    dict(
        id="custom",
        name="Other compatible service",
        kind="openai",
        base="",
        key="optional",
        local=True,
        logo="",
        help="Any service that offers an OpenAI-compatible chat API, such as vLLM or llama.cpp.",
    ),
]
BY_ID = {p["id"]: p for p in PRESETS}
SEES = dict.fromkeys(
    ("openai", "chatgpt", "anthropic", "gemini", "azure-openai"), True
)  # their current models can look at pictures. For others the person says it
LARGEST_PICTURE = 3_700_000  # bytes. As text it is a third larger, and some providers stop at 5 MB


def preset(provider: str) -> dict:
    if provider not in BY_ID:
        raise AppError("Choose a provider from the list.")
    return BY_ID[provider]


def check_base(provider: str, base: str) -> str:
    info = preset(provider)
    base = (base or info["base"]).strip().rstrip("/")
    parts = urlsplit(base)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.query or parts.fragment or parts.username:
        raise AppError("Enter the provider's full address, starting with https://")
    if info["base"] and not info.get("local") and base != info["base"]:
        raise AppError("This provider has a fixed address. Use Other compatible service for a different one.")
    if provider == "azure-openai" and not parts.hostname.endswith((".openai.azure.com", ".services.ai.azure.com")):
        raise AppError("An Azure OpenAI address ends in .openai.azure.com")
    return base


def _headers(kind: str, provider: str, key: str) -> dict:
    if not key:
        return {}
    if kind == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    if kind == "gemini":
        return {"x-goog-api-key": key}
    if provider == "azure-openai":
        return {"api-key": key}
    return {"Authorization": f"Bearer {key}"}


def list_models(provider: str, base: str, key: str) -> list[dict]:
    info = preset(provider)
    kind, options = (
        info["kind"],
        {"allow_private": bool(info.get("local")), "timeout": 20, "headers": _headers(info["kind"], provider, key)},
    )
    if kind == "ollama":
        found = net.request_json(base + "/api/tags", **options).get("models", [])
        result = []
        for item in found[:60]:
            context, sees = 0, False
            try:
                about = net.request_json(base + "/api/show", data={"model": item["name"]}, **options)
                details, sees = about.get("model_info", {}), "vision" in (about.get("capabilities") or [])
                context = next((int(v) for k, v in details.items() if k.endswith(".context_length")), 0)
            except (AppError, ValueError, TypeError):
                pass
            result.append(
                {"id": item["name"], "name": item["name"], "context": min(context or 8192, 8192), "sees": sees}
            )
        return result
    if kind == "anthropic":
        items = net.request_json(base + "/v1/models?limit=100", **options).get("data", [])
        return [
            {"id": m["id"], "name": m.get("display_name", m["id"]), "context": m.get("max_input_tokens") or 200000}
            for m in items
        ]
    if kind == "gemini":
        items = net.request_json(base + "/v1beta/models?pageSize=200", **options).get("models", [])
        return [
            {
                "id": m["name"].removeprefix("models/"),
                "name": m.get("displayName", m["name"]),
                "context": m.get("inputTokenLimit") or 0,
            }
            for m in items
            if "generateContent" in m.get("supportedGenerationMethods", [])
        ]
    data = net.request_json(base + "/models", **options)
    if kind == "chatgpt":
        return [
            {"id": m["slug"], "name": m.get("display_name", m["slug"]), "context": 0}
            for m in data.get("models", [])
            if m.get("visibility") == "list"
        ]
    items = data.get("data", []) if isinstance(data, dict) else data
    return [
        {"id": m["id"], "name": m.get("name") or m["id"], "context": m.get("context_length") or 0}
        for m in items
        if m.get("id")
    ]


def takes_pdf(model: dict) -> bool:
    """Whether it can look at the pages of a PDF itself."""
    return model["provider"] in SEES


def _with_pictures(kind: str, message: dict) -> dict:
    """A message in the words of this provider."""
    role, text, media = message["role"], message["content"], message.get("media")
    if kind == "gemini":
        return {
            "role": "model" if role == "assistant" else "user",
            "parts": [
                *({"inlineData": {"mimeType": m["type"], "data": m["data"]}} for m in media or ()),
                {"text": text},
            ],
        }
    if not media:
        return {"role": role, "content": text}
    if kind == "ollama":
        return {"role": role, "content": text, "images": [m["data"] for m in media if m["type"].startswith("image/")]}
    parts = []
    for m in media:
        picture, address = m["type"].startswith("image/"), f"data:{m['type']};base64,{m['data']}"
        if kind == "anthropic":
            parts.append(
                {
                    "type": "image" if picture else "document",
                    "source": {"type": "base64", "media_type": m["type"], "data": m["data"]},
                }
            )
        elif kind == "chatgpt":
            parts.append(
                {"type": "input_image", "image_url": address}
                if picture
                else {"type": "input_file", "filename": m["name"], "file_data": address}
            )
        else:
            parts.append(
                {"type": "image_url", "image_url": {"url": address}}
                if picture
                else {"type": "file", "file": {"filename": m["name"], "file_data": address}}
            )
    return {"role": role, "content": [*parts, {"type": "input_text" if kind == "chatgpt" else "text", "text": text}]}


NATIVE = {"openai", "chatgpt", "anthropic", "gemini"}
TOOL_NAME = "astraforge_instruction"
TOOL_SCHEMA = {
    "type": "object",
    "properties": {
        "instruction": {
            "type": "string",
            "description": "One complete LOOK, SHOW or DO line with a JSON object, following AstraForge's system instructions.",
        }
    },
    "required": ["instruction"],
    "additionalProperties": False,
}
TOOL_DESCRIPTION = "Prepare or look up one AstraForge operation. The application enforces permissions, confirmation and validation. Never approve or send credentials."


def _call_line(args) -> str | None:
    """The instruction of a tool call. Some models put several lines into one call, and each of them has to be complete."""
    try:
        data = json.loads(args) if isinstance(args, str) else args
        if not isinstance(data, dict) or set(data) != {"instruction"} or not isinstance(data["instruction"], str):
            return None
        rest, lines = data["instruction"].strip(), []
        if len(rest) > 40000:
            return None
        while rest:
            match = re.match(r"(LOOK|SHOW|DO)\s+(?=\{)", rest)
            if not match:
                return None
            body, end = json.JSONDecoder().raw_decode(rest, match.end())
            lines.append(match[1] + " " + json.dumps(body, ensure_ascii=False))
            rest = rest[end:].strip()
        return "\n".join(lines) or None
    except (ValueError, TypeError, RecursionError):
        return None


def _native_messages(kind: str, messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        calls, results = m.get("native_calls"), m.get("native_results")
        if calls:
            args = lambda c: {"instruction": c["instruction"]}
            if kind == "openai":
                out.append(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": c["id"],
                                "type": "function",
                                "function": {"name": TOOL_NAME, "arguments": json.dumps(args(c))},
                            }
                            for c in calls
                        ],
                    }
                )
            elif kind == "chatgpt":
                out.extend(
                    {"type": "function_call", "call_id": c["id"], "name": TOOL_NAME, "arguments": json.dumps(args(c))}
                    for c in calls
                )
            elif kind == "anthropic":
                out.append(
                    {
                        "role": "assistant",
                        "content": [
                            {"type": "tool_use", "id": c["id"], "name": TOOL_NAME, "input": args(c)} for c in calls
                        ],
                    }
                )
            else:
                out.append(
                    {
                        "role": "model",
                        "parts": [
                            {
                                "functionCall": {
                                    "name": TOOL_NAME,
                                    "args": args(c),
                                    **({"id": c["id"]} if c.get("id") else {}),
                                },
                                **({"thoughtSignature": c["signature"]} if c.get("signature") else {}),
                            }
                            for c in calls
                        ],
                    }
                )
        elif results:
            if kind == "openai":
                out.extend({"role": "tool", "tool_call_id": c["id"], "content": m["content"]} for c in results)
            elif kind == "chatgpt":
                out.extend(
                    {"type": "function_call_output", "call_id": c["id"], "output": m["content"]} for c in results
                )
            elif kind == "anthropic":
                out.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "tool_result", "tool_use_id": c["id"], "content": m["content"]} for c in results
                        ],
                    }
                )
            else:
                out.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": TOOL_NAME,
                                    "response": {"result": m["content"]},
                                    **({"id": c["id"]} if c.get("id") else {}),
                                }
                            }
                            for c in results
                        ],
                    }
                )
        else:
            out.append(_with_pictures(kind, m))
    return out


def _tools(kind: str) -> list[dict]:
    if kind == "anthropic":
        return [{"name": TOOL_NAME, "description": TOOL_DESCRIPTION, "input_schema": TOOL_SCHEMA}]
    if kind == "gemini":
        # Gemini's OpenAPI subset supports this simple object without additionalProperties.
        return [
            {
                "functionDeclarations": [
                    {
                        "name": TOOL_NAME,
                        "description": TOOL_DESCRIPTION,
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "instruction": {
                                    "type": "STRING",
                                    "description": TOOL_SCHEMA["properties"]["instruction"]["description"],
                                }
                            },
                            "required": ["instruction"],
                        },
                    }
                ]
            }
        ]
    function = {"name": TOOL_NAME, "description": TOOL_DESCRIPTION, "parameters": TOOL_SCHEMA}
    return (
        [{"type": "function", **function, "strict": True}]
        if kind == "chatgpt"
        else [{"type": "function", "function": {**function, "strict": True}}]
    )


def _build(model: dict, key: str, system: str, messages: list[dict], native=False) -> tuple[str, dict, dict]:
    kind, base, name = preset(model["provider"])["kind"], model["base_url"], model["model"]
    limit, temperature = model["max_output"], model.get("temperature")
    headers = _headers(kind, model["provider"], key)
    messages = _native_messages(kind, messages) if native else [_with_pictures(kind, m) for m in messages]
    if kind == "ollama":
        options = {"num_ctx": model["context"], "num_predict": limit}
        options["temperature"] = (
            0.2 if temperature is None else temperature
        )  # small models keep to the form much better when they are calm
        return (
            base + "/api/chat",
            headers,
            {
                "model": name,
                "stream": True,
                "options": options,
                "messages": [{"role": "system", "content": system}, *messages],
            },
        )
    if kind == "anthropic":
        body = {"model": name, "max_tokens": limit, "system": system, "messages": messages, "stream": True}
        path = "/v1/messages"
    elif kind == "gemini":
        config = {"maxOutputTokens": limit}
        if temperature is not None:
            config["temperature"] = temperature
        return (
            f"{base}/v1beta/models/{quote(name, safe='')}:streamGenerateContent?alt=sse",
            headers,
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "generationConfig": config,
                "contents": messages,
                **({"tools": _tools(kind)} if native else {}),
            },
        )
    elif kind == "chatgpt":
        return (
            base + "/responses",
            headers,
            {
                "model": name,
                "instructions": system,
                "input": messages,
                "store": False,
                "stream": True,
                **({"tools": _tools(kind)} if native else {}),
            },
        )
    else:
        openai_api = model["provider"] in ("openai", "azure-openai")
        body = {
            "model": name,
            "stream": True,
            "messages": [{"role": "system", "content": system}, *messages],
            ("max_completion_tokens" if openai_api else "max_tokens"): limit,
        }
        if openai_api:
            body["stream_options"] = {"include_usage": True}
        path = "/chat/completions"
    if native:
        body["tools"] = _tools(kind)
    if temperature is not None:
        body["temperature"] = temperature
    return base + path, headers, body


def _lines(response) -> Iterator[dict]:
    """Reads both server-sent events and newline-delimited JSON."""
    total = 0
    while True:
        try:
            raw = response.readline(1024 * 1024)
        except OSError:
            raise Broken("The connection to the model was lost.") from None
        if not raw:
            return
        total += len(raw)
        if total > net.MAX_BYTES:
            raise ServiceError("The model's reply was too large.")
        line = raw.strip()
        if line.startswith(b"data:"):
            line = line[5:].strip()
        if not line.startswith(b"{"):
            continue
        try:
            yield json.loads(line)
        except ValueError:
            raise Broken("The model sent a reply that could not be read.") from None


def _failure(status: int, raw: bytes, host: str, retry_after=None, plan=False) -> ServiceError:
    text = raw.lower()
    if b"insufficient_quota" in text or b"credit balance" in text or b"billing" in text and status in (400, 402, 429):
        return ServiceError(f"{host} says the account has no credit left. Check billing with the provider.", status)
    if status == 429 or b"usage_limit" in text:
        import time

        reset = net.retry_at(retry_after)
        try:
            error = json.loads(raw)
            error = error.get("error", error)
            now = time.time()
            absolute, seconds = error.get("resets_at"), error.get("resets_in_seconds")
            if type(absolute) in (int, float) and now <= absolute <= now + 366 * 86400:
                reset = float(absolute)
            elif type(seconds) in (int, float) and 0 <= seconds <= 366 * 86400:
                reset = now + seconds
        except (AttributeError, ValueError, TypeError):
            pass
        return UsageLimit(
            "Your ChatGPT plan limit for this app has been reached." if plan else f"{host} is limiting requests.", reset
        )
    if b"context" in text and (b"length" in text or b"window" in text) or b"too long" in text:
        return ServiceError(
            "The model says this is too long. Lower the context size in Models or shorten the message.", status
        )
    if status in (400, 404, 415, 422) and any(w in text for w in (b"image", b"vision", b"multimodal")):
        return ServiceError(
            "This model cannot look at pictures. Choose another one, or switch off “Can look at pictures” for it in Models.",
            status,
        )
    if b"temperature" in text and status == 400:
        return ServiceError("This model does not accept a temperature. Clear that field in Models.", status)
    if b"out of memory" in text or b"requires more system memory" in text:
        return ServiceError(
            "There is not enough memory for this model. Close other apps or choose a smaller model.", status
        )
    if status == 404:
        return ServiceError("The provider does not have that model. Choose it again in Models.", status)
    return ServiceError(net.explain(status, host), status)


STOPS = {
    "length": "length",
    "max_tokens": "length",
    "MAX_TOKENS": "length",
    "max_output_tokens": "length",
    "content_filter": "filtered",
    "SAFETY": "filtered",
    "refusal": "filtered",
    "RECITATION": "filtered",
}


def stream(model: dict, key: str, system: str, messages: list[dict], native=False) -> Iterator[dict]:
    """Yields {"text"} pieces and one final {"done": reason, "input": tokens}."""
    info = preset(model["provider"])
    kind = info["kind"]
    native = native and model["provider"] in NATIVE
    url, headers, body = _build(model, key, system, messages, native)
    finish, tokens, ended = "", None, False
    calls = {}
    with net.open_url(
        url,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "*/*", **headers},
        body=json.dumps(body).encode(),
        timeout=300,
        allow_private=bool(info.get("local")),
    ) as response:
        if response.status != 200:
            raw = response.read(8192)
            if (
                native
                and response.status in (400, 422)
                and any(word in raw.lower() for word in (b"tool", b"function calling", b"function_call"))
            ):
                yield from stream(model, key, system, messages, native=False)
                return
            raise _failure(
                response.status, raw, urlsplit(url).hostname, response.getheader("Retry-After"), kind == "chatgpt"
            )
        for event in _lines(response):
            if event.get("error"):
                raise _failure(
                    500,
                    json.dumps(event["error"]).encode(),
                    urlsplit(url).hostname,
                    response.getheader("Retry-After"),
                    kind == "chatgpt",
                )
            text = ""
            if kind == "ollama":
                text = event.get("message", {}).get("content", "")
                if event.get("done"):
                    finish, tokens, ended = event.get("done_reason", "stop"), event.get("prompt_eval_count"), True
            elif kind == "anthropic":
                if event["type"] == "message_start":
                    tokens = event["message"].get("usage", {}).get("input_tokens")
                elif (
                    native
                    and event["type"] == "content_block_start"
                    and event.get("content_block", {}).get("type") == "tool_use"
                ):
                    block = event["content_block"]
                    calls[event["index"]] = {
                        "id": block.get("id"),
                        "name": block.get("name"),
                        "args": json.dumps(block["input"]) if block.get("input") else "",
                    }
                elif event["type"] == "content_block_delta":
                    delta = event["delta"]
                    if native and delta.get("type") == "input_json_delta" and event.get("index") in calls:
                        calls[event["index"]]["args"] += delta.get("partial_json", "")
                    else:
                        text = delta.get("text", "")
                elif event["type"] == "message_delta":
                    finish = event["delta"].get("stop_reason") or finish
                elif event["type"] == "message_stop":
                    ended = True
            elif kind == "gemini":
                tokens = event.get("usageMetadata", {}).get("promptTokenCount", tokens)
                for candidate in event.get("candidates", [])[:1]:
                    text = "".join(
                        p.get("text", "") for p in candidate.get("content", {}).get("parts", []) if not p.get("thought")
                    )
                    if native:
                        for part in candidate.get("content", {}).get("parts", []):
                            if part.get("functionCall"):
                                call = part["functionCall"]
                                calls[len(calls)] = {
                                    "id": call.get("id"),
                                    "name": call.get("name"),
                                    "args": call.get("args"),
                                    "signature": part.get("thoughtSignature"),
                                }
                    if candidate.get("finishReason"):
                        finish, ended = candidate["finishReason"], True
                if event.get("promptFeedback", {}).get("blockReason"):
                    finish, ended = "SAFETY", True
            elif kind == "chatgpt":
                step = event.get("type")
                if step in ("response.output_text.delta", "response.refusal.delta"):  # a refusal is an answer too
                    text = event.get("delta", "")
                elif (
                    native
                    and step == "response.output_item.done"
                    and event.get("item", {}).get("type") == "function_call"
                ):
                    item = event["item"]
                    calls[event["output_index"]] = {
                        "id": item.get("call_id"),
                        "name": item.get("name"),
                        "args": item.get("arguments"),
                    }
                elif step in ("response.completed", "response.incomplete"):
                    result = event.get("response", {})
                    if native and step == "response.completed":
                        for index, item in enumerate(result.get("output", [])):
                            if item.get("type") == "function_call":
                                calls[index] = {
                                    "id": item.get("call_id"),
                                    "name": item.get("name"),
                                    "args": item.get("arguments"),
                                }
                    tokens = (result.get("usage") or {}).get("input_tokens")
                    finish = (
                        (result.get("incomplete_details") or {}).get("reason", "stop")
                        if step.endswith("incomplete")
                        else "stop"
                    )
                    ended = True
                elif step == "response.failed":
                    code = str(((event.get("response") or {}).get("error") or event.get("error") or {}).get("code", ""))
                    if "usage_limit" in code:
                        raise _failure(
                            429,
                            json.dumps((event.get("response") or {}).get("error") or event.get("error") or {}).encode(),
                            urlsplit(url).hostname,
                            response.getheader("Retry-After"),
                            True,
                        )
                    raise Broken("ChatGPT could not complete the request. Try again later.")
            else:
                tokens = (event.get("usage") or {}).get("prompt_tokens", tokens)
                for choice in event.get("choices", [])[:1]:
                    delta = choice.get("delta") or {}
                    text = delta.get("content") or ""
                    if native:
                        for bit in delta.get("tool_calls") or []:
                            call = calls.setdefault(bit["index"], {"id": "", "name": "", "args": ""})
                            function = bit.get("function") or {}
                            call["id"] += bit.get("id") or ""
                            call["name"] += function.get("name") or ""
                            call["args"] += function.get("arguments") or ""
                    if choice.get("finish_reason"):
                        finish, ended = choice["finish_reason"], True
            if text:
                yield {"text": text}
    if not ended:
        raise Broken("The model stopped before finishing its answer.")
    reason = STOPS.get(finish, "complete")
    if native and calls and reason == "complete":
        decoded = []
        for call in list(calls.values())[:6]:  # it asks again for the rest when it has read these results
            line = _call_line(call.get("args"))
            if call.get("name") != TOOL_NAME or not line or (kind != "gemini" and not call.get("id")):
                raise Broken("The model sent an invalid tool call. No calls from this response were used.")
            decoded.append(
                {
                    "id": call.get("id"),
                    "instruction": line,
                    **({"signature": call["signature"]} if call.get("signature") else {}),
                }
            )
        yield {"text": "\n" + "\n".join(c["instruction"] for c in decoded), "native_calls": decoded}
    yield {"done": reason, "input": tokens}


def full_answer(events: Iterator[dict]) -> str:
    """One full answer. A cut-off answer is an error, never a result."""
    text, reason = [], ""
    for event in events:
        if "text" in event:
            text.append(event["text"])
        else:
            reason = event["done"]
    if reason != "complete":
        raise ServiceError("The answer was cut off or blocked, so it was not used. Ask for something smaller.")
    return "".join(text)
