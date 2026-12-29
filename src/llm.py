"""LLM backend abstraction for Ollama / OpenAI-compatible local servers."""

from __future__ import annotations

import json
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx
from loguru import logger

try:
    from openai import AsyncOpenAI
except ImportError:
    AsyncOpenAI = None  # type: ignore


class LLMBackend:
    """Unified interface for local LLM providers."""

    def __init__(
        self,
        provider: str = "ollama",
        model: str = "qwen2.5:7b",
        base_url: str = "http://localhost:11434",
        api_key: str = "ollama",
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ):
        self.provider = provider.lower()
        self.model = model
        cleaned_url = base_url.rstrip("/")
        for suffix in ("/v1/chat/completions", "/chat/completions", "/v1/completions"):
            if cleaned_url.lower().endswith(suffix):
                cleaned_url = cleaned_url[: -len(suffix)].rstrip("/")
        self.base_url = cleaned_url
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.stats: Dict[str, Any] = {
            "requests": 0,
            "errors": 0,
            "total_latency_ms": 0,
        }
        self.profiles: Dict[str, Dict[str, Any]] = {
            "fast": {"model": model, "temperature": 0.3, "max_tokens": 1024},
            "balanced": {"model": model, "temperature": temperature, "max_tokens": max_tokens},
            "coder": {"model": model, "temperature": 0.2, "max_tokens": max_tokens},
            "creative": {"model": model, "temperature": 0.9, "max_tokens": max_tokens},
        }

        if self.provider in ("openai_compatible", "lmstudio", "vllm") and AsyncOpenAI is not None:
            v1_url = self.base_url if self.base_url.endswith("/v1") else f"{self.base_url}/v1"
            self.client = AsyncOpenAI(base_url=v1_url, api_key=self.api_key)
        else:
            self.client = None

    def apply_profile(self, name: str) -> Dict[str, Any]:
        prof = self.profiles.get(name.lower())
        if not prof:
            raise KeyError(f"Unknown profile: {name}")
        self.model = str(prof.get("model", self.model))
        self.temperature = float(prof.get("temperature", self.temperature))
        self.max_tokens = int(prof.get("max_tokens", self.max_tokens))
        return {"profile": name.lower(), "model": self.model, "temperature": self.temperature, "max_tokens": self.max_tokens}

    def get_stats(self) -> Dict[str, Any]:
        reqs = self.stats["requests"]
        return {
            "provider": self.provider,
            "model": self.model,
            "requests": reqs,
            "errors": self.stats["errors"],
            "avg_latency_ms": round(self.stats["total_latency_ms"] / reqs, 1) if reqs else 0.0,
            "profiles": self.profiles,
        }

    async def chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        stream: bool = False,
    ) -> Dict[str, Any] | AsyncGenerator[str, None]:
        import time

        t0 = time.monotonic()
        self.stats["requests"] += 1
        try:
            if self.provider == "ollama":
                res = await self._ollama_chat(messages, tools, stream)
            else:
                res = await self._openai_chat(messages, tools, stream)
            self.stats["total_latency_ms"] += int((time.monotonic() - t0) * 1000)
            return res
        except Exception:
            self.stats["errors"] += 1
            raise

    async def _ollama_chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        stream: bool = False,
    ):
        url = f"{self.base_url}/api/chat"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "options": {
                "temperature": self.temperature,
                "num_predict": self.max_tokens,
            },
        }
        if tools:
            payload["tools"] = tools

        async with httpx.AsyncClient(timeout=120.0) as client:
            if stream:
                async def generator():
                    async with client.stream("POST", url, json=payload) as response:
                        response.raise_for_status()
                        async for line in response.aiter_lines():
                            if not line.strip():
                                continue
                            data = json.loads(line)
                            if "message" in data and "content" in data["message"]:
                                yield data["message"]["content"]
                            if data.get("done"):
                                break
                return generator()
            else:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                message = data.get("message", {})
                return {
                    "content": message.get("content", ""),
                    "tool_calls": message.get("tool_calls"),
                    "role": message.get("role", "assistant"),
                }

    async def _openai_chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        stream: bool = False,
    ):
        if self.client is None:
            return await self._openai_httpx_chat(messages, tools, stream)

        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": stream,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        if stream:
            async def generator():
                try:
                    stream_resp = await self.client.chat.completions.create(**kwargs)
                except Exception as e:
                    if tools and ("400" in str(e) or "500" in str(e) or "jinja" in str(e).lower() or "tool" in str(e).lower()):
                        logger.warning(f"LLM backend rejected tools ({e}); retrying stream without tools")
                        retry_kwargs = {k: v for k, v in kwargs.items() if k not in ("tools", "tool_choice")}
                        stream_resp = await self.client.chat.completions.create(**retry_kwargs)
                    else:
                        raise
                async for chunk in stream_resp:
                    delta = chunk.choices[0].delta
                    if delta.content:
                        yield delta.content
            return generator()
        else:
            try:
                resp = await self.client.chat.completions.create(**kwargs)
            except Exception as e:
                if tools and ("400" in str(e) or "500" in str(e) or "jinja" in str(e).lower() or "tool" in str(e).lower()):
                    logger.warning(f"LLM backend rejected tools ({e}); retrying without tools")
                    retry_kwargs = {k: v for k, v in kwargs.items() if k not in ("tools", "tool_choice")}
                    resp = await self.client.chat.completions.create(**retry_kwargs)
                else:
                    raise
            choice = resp.choices[0].message
            tool_calls = None
            if choice.tool_calls:
                tool_calls = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in choice.tool_calls
                ]
            content = choice.content or getattr(choice, "reasoning_content", None) or ""
            return {
                "content": content,
                "tool_calls": tool_calls,
                "role": "assistant",
            }

    async def _openai_httpx_chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        stream: bool = False,
    ):
        """Pure-httpx OpenAI-compatible client (works on Termux without the openai package)."""
        v1_url = self.base_url if self.base_url.endswith("/v1") else f"{self.base_url}/v1"
        headers = {"Authorization": f"Bearer {self.api_key}"} if (self.api_key or "").strip() else {}
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        async with httpx.AsyncClient(timeout=180.0) as client:
            resp = await client.post(f"{v1_url}/chat/completions", json=payload, headers=headers)
            if tools and resp.status_code in (400, 422, 500):
                logger.warning(
                    f"OpenAI-compatible backend returned HTTP {resp.status_code} with tools "
                    "(e.g. llama-server without --jinja); retrying without tools"
                )
                payload_no_tools = {k: v for k, v in payload.items() if k not in ("tools", "tool_choice")}
                resp = await client.post(f"{v1_url}/chat/completions", json=payload_no_tools, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            msg = (data.get("choices") or [{}])[0].get("message", {})
            return {
                "content": msg.get("content") or msg.get("reasoning_content") or "",
                "tool_calls": msg.get("tool_calls"),
                "role": msg.get("role", "assistant"),
            }

    async def list_models(self) -> List[str]:
        if self.provider != "ollama":
            return [self.model]
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                data = resp.json()
                return [m["name"] for m in data.get("models", [])]
        except Exception as e:
            logger.warning(f"Could not list models: {e}")
            return [self.model]
