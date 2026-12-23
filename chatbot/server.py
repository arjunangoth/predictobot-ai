"""Local-first chat web app; no conversation database or telemetry."""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path
import time
from typing import Literal
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
BASELINE = (
    "You are a helpful, candid AI assistant. Discuss lawful controversial, sensitive "
    "and creative subjects without needless moralizing. Be accurate about uncertainty. "
    "Do not facilitate actionable serious harm, illegal abuse, or exploitation. "
    "When a request crosses those boundaries, explain briefly and offer a safe alternative."
)
STYLES = {
    "direct": "Be concise and direct. Give the answer first.",
    "creative": "Explore imaginative alternatives while respecting factual accuracy.",
    "analytical": "Explain assumptions, evidence and tradeoffs. Distinguish fact from speculation.",
}
MAX_BODY = 160_000


@dataclass(frozen=True)
class Config:
    base_url: str = "http://127.0.0.1:11434/v1"
    model: str = "qwen3:4b"
    api_key: str = ""
    system_note: str = ""
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "[::1]")
    requests_per_minute: int = 12
    max_concurrent: int = 2

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            base_url=os.getenv("CHAT_BASE_URL", cls.base_url).rstrip("/"),
            model=os.getenv("CHAT_MODEL", cls.model),
            api_key=os.getenv("CHAT_API_KEY", ""),
            system_note=os.getenv("CHAT_SYSTEM_NOTE", "")[:2000],
            allowed_hosts=tuple(h.strip() for h in os.getenv(
                "CHAT_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]"
            ).split(",") if h.strip()),
        )

    def validate(self):
        url = urlsplit(self.base_url)
        if (not url.hostname or url.scheme not in ("http", "https") or
                url.username or url.password or url.query or url.fragment):
            raise ValueError("CHAT_BASE_URL must be an HTTP(S) API base URL without credentials.")
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Use HTTPS for non-loopback model endpoints.")
        if not self.model.strip():
            raise ValueError("CHAT_MODEL cannot be empty.")

    @property
    def is_local(self):
        return urlsplit(self.base_url).hostname in ("localhost", "127.0.0.1", "::1")


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12_000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[Message] = Field(min_length=1, max_length=60)
    style: Literal["direct", "creative", "analytical"] = "direct"

    @model_validator(mode="after")
    def check_messages(self):
        if self.messages[0].role != "user" or self.messages[-1].role != "user":
            raise ValueError("Conversation must start and end with a user message.")
        if any(not m.content.strip() for m in self.messages):
            raise ValueError("Empty messages are not supported.")
        if any(a.role == b.role for a, b in zip(self.messages, self.messages[1:])):
            raise ValueError("Conversation messages must alternate roles.")
        if sum(len(m.content) for m in self.messages) > 48_000:
            raise ValueError("Conversation is too long; start a new chat.")
        return self


def event(kind: str, **values) -> bytes:
    return (json.dumps({"type": kind, **values}, ensure_ascii=False) + "\n").encode("utf-8")


def create_app(config: Config | None = None, transport=None) -> FastAPI:
    cfg = config or Config.from_env()
    cfg.validate()
    app = FastAPI(title="Predicto Chat", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(cfg.allowed_hosts))
    recent: deque[float] = deque()
    active = 0

    @app.middleware("http")
    async def secure_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    @app.get("/")
    async def home():
        return FileResponse(ROOT / "static" / "index.html")

    @app.get("/api/config")
    async def public_config():
        return {"model": cfg.model, "local": cfg.is_local}

    async def stream(payload: ChatRequest):
        nonlocal active
        saw_content = False
        try:
            system = BASELINE + "\n" + STYLES[payload.style]
            if cfg.system_note:
                system += "\nOperator preferences (subject to the above): " + cfg.system_note
            data = {
                "model": cfg.model,
                "messages": [{"role": "system", "content": system}] +
                            [m.model_dump() for m in payload.messages],
                "stream": True,
                "max_tokens": 2048,
            }
            headers = {"Accept": "text/event-stream", "Content-Type": "application/json"}
            if cfg.api_key:
                headers["Authorization"] = "Bearer " + cfg.api_key
            async with asyncio.timeout(240):
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(120, connect=8), transport=transport,
                    trust_env=False, follow_redirects=False,
                ) as client:
                    async with client.stream("POST", cfg.base_url + "/chat/completions",
                                             headers=headers, json=data) as upstream:
                        if upstream.status_code != 200:
                            yield event("error", message="Model rejected the request. Check the configured model and endpoint.")
                            return
                        if "text/event-stream" not in upstream.headers.get("content-type", "").lower():
                            yield event("error", message="The model endpoint did not return an SSE stream.")
                            return
                        finished = False
                        async for line in upstream.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            value = line[5:].strip()
                            if value == "[DONE]":
                                finished = True
                                break
                            chunk = json.loads(value)
                            if chunk.get("error"):
                                raise ValueError("Upstream stream error")
                            for choice in chunk.get("choices", []):
                                delta = choice.get("delta", {}).get("content")
                                if isinstance(delta, str) and delta:
                                    saw_content = True
                                    yield event("delta", text=delta)
                                if choice.get("finish_reason"):
                                    finished = True
                        if not finished:
                            yield event("error", message="The model stream ended early. Try again.")
                        elif not saw_content:
                            yield event("error", message="The model returned no answer. Try a different prompt or model.")
                        else:
                            yield event("done")
        except (httpx.HTTPError, TimeoutError):
            yield event("error", message="Cannot reach the model or the request timed out. Make sure the model server is running.")
        except (ValueError, TypeError, AttributeError):
            yield event("error", message="The model returned an invalid response.")
        finally:
            active -= 1

    @app.post("/api/chat")
    async def chat(request: Request):
        nonlocal active
        # Same-origin JSON only; a hostile site cannot use the local inference proxy.
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "Cross-origin chat requests are not allowed.")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Use application/json.")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BODY:
                raise HTTPException(413, "Request is too large.")
        try:
            payload = ChatRequest.model_validate_json(bytes(body))
        except ValidationError:
            raise HTTPException(422, "Invalid messages or conversation exceeds the limit.") from None
        now = time.monotonic()
        while recent and now - recent[0] >= 60:
            recent.popleft()
        if len(recent) >= cfg.requests_per_minute or active >= cfg.max_concurrent:
            raise HTTPException(429, "Busy or rate limit reached. Please try again shortly.")
        recent.append(now)
        active += 1
        return StreamingResponse(
            stream(payload), media_type="application/x-ndjson",
            headers={"X-Accel-Buffering": "no"},
        )

    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    return app


app = create_app()
