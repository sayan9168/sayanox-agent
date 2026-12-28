"""Tests for v0.5.1 llama.cpp / OpenAI-compatible Termux fixes."""

from unittest.mock import AsyncMock, MagicMock, patch

from src.llm import LLMBackend


async def test_llm_strips_chat_completions_suffix():
    llm = LLMBackend(
        provider="openai_compatible",
        model="local",
        base_url="http://127.0.0.1:8080/v1/chat/completions",
        api_key="",
    )
    assert llm.base_url == "http://127.0.0.1:8080"


async def test_llm_openai_httpx_retries_without_tools_on_400_and_handles_reasoning():
    llm = LLMBackend(
        provider="openai_compatible",
        model="local",
        base_url="http://127.0.0.1:8080",
        api_key="",
    )
    llm.client = None  # force pure-httpx path (Termux)

    fail_resp = MagicMock()
    fail_resp.status_code = 400
    fail_resp.raise_for_status = MagicMock(side_effect=RuntimeError("should retry without tools"))

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.raise_for_status = MagicMock()
    ok_resp.json.return_value = {
        "choices": [{"message": {"role": "assistant", "content": "", "reasoning_content": "হ্যালো! আমি ঠিক আছি।"}}]
    }

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    mock_client.post.side_effect = [fail_resp, ok_resp]

    dummy_tools = [{"type": "function", "function": {"name": "datetime", "parameters": {}}}]
    with patch("httpx.AsyncClient", return_value=mock_client):
        res = await llm._openai_httpx_chat([{"role": "user", "content": "Hi"}], tools=dummy_tools)

    assert res["content"] == "হ্যালো! আমি ঠিক আছি।"
    assert mock_client.post.call_count == 2
    first_call_kwargs = mock_client.post.call_args_list[0].kwargs
    second_call_kwargs = mock_client.post.call_args_list[1].kwargs
    assert "tools" in first_call_kwargs["json"]
    assert "tools" not in second_call_kwargs["json"]
    # Empty api_key must NOT send Authorization header
    assert "Authorization" not in second_call_kwargs["headers"]
