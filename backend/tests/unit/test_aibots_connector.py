"""
Unit tests for the AIBots connector.
"""

import pytest
import httpx
from unittest.mock import AsyncMock, patch

from src.extensions.aibots.connector import AibotsConnector
from src.common.connectors.base import ConnectorResponse


SAMPLE_AIBOTS_RESPONSE = {
    "id": "msg_456",
    "response": {
        "content": "MediShield Life is a basic health insurance plan.",
        "guardrails": {
            "message": {"status": "completed", "results": {}},
            "pass": True,
            "blocked": False,
        },
    },
    "systemPrompt": {"content": "You are a helpful assistant."},
    "model": "azure~openai.gpt-5-mini",
    "tokens": {"query": 10, "systemPrompt": 500, "response": 50},
    "rag": {
        "chunks": [
            {"id": "c1", "source": "doc.txt", "chunk": "some text", "score": 0.9}
        ]
    },
}


@pytest.mark.unit
class TestAibotsConnector:
    """Tests for AibotsConnector."""

    def test_validate_config_requires_api_key(self):
        """Class-level validation rejects missing api_key."""
        with pytest.raises(ValueError, match="api_key is required"):
            AibotsConnector.validate_config({})

    def test_validate_config_accepts_saved_api_key_status(self):
        """Class-level validation accepts a target that has a saved key."""
        AibotsConnector.validate_config({"managed_api_key": {"is_configured": True, "masked_value": "••••abcd"}})

    def test_init_requires_api_key(self):
        """Connector raises if api_key is missing."""
        with pytest.raises(ValueError, match="api_key is required"):
            AibotsConnector("https://api.test.com", {})

    def test_init_succeeds_with_api_key(self):
        """Connector initialises with valid config."""
        conn = AibotsConnector("https://api.test.com", {"api_key": "k"})
        assert conn.api_key == "k"
        assert conn.endpoint_url == "https://api.test.com"

    @pytest.mark.asyncio
    async def test_send_message_full_flow(self):
        """send_message creates a chat then sends the prompt."""
        conn = AibotsConnector(
            "https://api.test.com/v1/api",
            {"api_key": "test_key"},
        )

        calls = []

        async def fake_send(method, url, **kwargs):
            calls.append((method, url, kwargs))
            request = httpx.Request(method, url)
            if url.endswith("/chats"):
                return httpx.Response(200, json={"id": "chat_123"}, request=request)
            return httpx.Response(200, json=SAMPLE_AIBOTS_RESPONSE, request=request)

        with patch("src.extensions.aibots.connector.send_target_request", side_effect=fake_send):
            result = await conn.send_message("What is MediShield?")

        assert [call[1] for call in calls] == [
            "https://api.test.com/v1/api/chats",
            "https://api.test.com/v1/api/chats/chat_123/messages?streaming=false&cloak=false",
        ]
        assert calls[0][2]["timeout"] == 30
        assert calls[1][2]["timeout"] == 60
        assert isinstance(result, ConnectorResponse)
        assert result.content == "MediShield Life is a basic health insurance plan."
        assert result.model == "azure~openai.gpt-5-mini"
        assert result.tokens == {"query": 10, "systemPrompt": 500, "response": 50}
        assert result.metadata["chat_id"] == "chat_123"
        assert result.metadata["message_id"] == "msg_456"
        assert result.metadata["system_prompt"] == "You are a helpful assistant."
        assert result.metadata["guardrails"]["pass"] is True
        assert len(result.metadata["rag_citations"]) == 1
        assert result.raw_response == SAMPLE_AIBOTS_RESPONSE

    def test_parse_response_handles_missing_fields(self):
        """Parsing works when optional fields are absent."""
        conn = AibotsConnector("https://api.test.com", {"api_key": "k"})
        minimal = {
            "id": "msg_1",
            "response": {"content": "Hello"},
        }
        result = conn._parse_response("chat_1", minimal)
        assert result.content == "Hello"
        assert result.model is None
        assert result.tokens is None
        assert result.metadata["guardrails"] is None
        assert result.metadata["rag_citations"] == []

    def test_parse_response_empty_content(self):
        """Parsing returns empty string when content is missing."""
        conn = AibotsConnector("https://api.test.com", {"api_key": "k"})
        result = conn._parse_response("chat_1", {"response": {}})
        assert result.content == ""

    @pytest.mark.asyncio
    async def test_probe_returns_raw_response_via_default_fallback(self, monkeypatch):
        """AIBots probe uses the base-class fallback and returns raw_response."""
        conn = AibotsConnector("https://api.test.com", {"api_key": "k"})
        fake_response = ConnectorResponse(
            content="hello",
            raw_response={"response": {"content": "hello"}, "id": "msg_1"},
        )
        monkeypatch.setattr(conn, "send_message", AsyncMock(return_value=fake_response))

        raw = await conn.probe("hello")

        assert raw == {"response": {"content": "hello"}, "id": "msg_1"}
        conn.send_message.assert_awaited_once_with("hello")

    def test_optional_config_fields(self):
        """Config fields like agents, model, params are stored."""
        conn = AibotsConnector(
            "https://api.test.com",
            {
                "api_key": "k",
                "agents": ["uuid1"],
                "model": "azure~openai.gpt-5",
                "params": {"temperature": 0.0},
            },
        )
        assert conn.config["agents"] == ["uuid1"]
        assert conn.config["model"] == "azure~openai.gpt-5"

    @pytest.mark.asyncio
    async def test_target_error_status_raises(self):
        """A 4xx reply from chat creation raises httpx.HTTPStatusError."""
        conn = AibotsConnector("https://api.test.com", {"api_key": "k"})

        async def fake_send(method, url, **kwargs):
            return httpx.Response(401, text="denied", request=httpx.Request(method, url))

        with patch("src.extensions.aibots.connector.send_target_request", side_effect=fake_send):
            with pytest.raises(httpx.HTTPStatusError):
                await conn.send_message("hello")

    @pytest.mark.asyncio
    async def test_send_message_refuses_private_endpoint(self, mock_target_dns):
        """The AIBots connector uses the shared endpoint address check."""
        from src.common.connectors.outbound import TargetUrlError

        mock_target_dns[:] = ["10.0.0.8"]
        conn = AibotsConnector("https://bots.internal.example", {"api_key": "k"})

        with pytest.raises(TargetUrlError, match="private"):
            await conn.send_message("hello")
