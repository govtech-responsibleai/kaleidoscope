"""
Unit tests for the generic HTTP connector.
"""

import pytest
from unittest.mock import AsyncMock, patch

import httpx

from src.common.connectors.http import HttpConnector, _extract_by_path
from src.common.connectors.base import ConnectorResponse, TargetHttpError


@pytest.mark.unit
class TestExtractByPath:
    """Tests for the dot-notation path extractor."""

    def test_simple_key(self):
        assert _extract_by_path({"output": "hello"}, "output") == "hello"

    def test_nested_keys(self):
        data = {"choices": [{"message": {"content": "hi"}}]}
        assert _extract_by_path(data, "choices.0.message.content") == "hi"

    def test_list_index(self):
        data = {"items": ["a", "b", "c"]}
        assert _extract_by_path(data, "items.1") == "b"

    def test_missing_key_raises(self):
        with pytest.raises(KeyError):
            _extract_by_path({"a": 1}, "b")

    def test_index_out_of_range_raises(self):
        with pytest.raises(IndexError):
            _extract_by_path({"items": [1]}, "items.5")


@pytest.mark.unit
class TestHttpConnector:
    """Tests for HttpConnector."""

    def _make_connector(self, **config_overrides):
        config = {
            "response_content_path": "output",
            **config_overrides,
        }
        return HttpConnector("https://api.example.com/generate", config)

    @pytest.mark.asyncio
    async def test_send_message_default_body(self):
        """Default body sends {"prompt": "<text>"}."""
        conn = self._make_connector()

        send = AsyncMock(return_value=httpx.Response(200, json={"output": "The answer is 42"}))

        with patch("src.common.connectors.http.send_target_request", send):
            result = await conn.send_message("What is the meaning of life?")

        assert isinstance(result, ConnectorResponse)
        assert result.content == "The answer is 42"

        # Verify the request was made with default body
        send.assert_awaited_once()
        call_kwargs = send.call_args
        assert call_kwargs.kwargs["json"] == {"prompt": "What is the meaning of life?"}

    @pytest.mark.asyncio
    async def test_send_message_custom_body_template(self):
        """Custom body_template substitutes {{prompt}}."""
        conn = self._make_connector(
            body_template={
                "messages": [{"role": "user", "content": "{{prompt}}"}],
                "temperature": 0.5,
            },
            response_content_path="choices.0.message.content",
        )

        send = AsyncMock(return_value=httpx.Response(200, json={
            "choices": [{"message": {"content": "response text"}}]
        }))

        with patch("src.common.connectors.http.send_target_request", send):
            result = await conn.send_message("Hello")

        assert result.content == "response text"

        call_kwargs = send.call_args
        expected_body = {
            "messages": [{"role": "user", "content": "Hello"}],
            "temperature": 0.5,
        }
        assert call_kwargs.kwargs["json"] == expected_body

    @pytest.mark.asyncio
    async def test_send_message_with_headers(self):
        """Custom headers are sent with the request."""
        conn = self._make_connector(
            headers={"Authorization": "Bearer my-token", "X-Custom": "val"},
        )

        send = AsyncMock(return_value=httpx.Response(200, json={"output": "ok"}))

        with patch("src.common.connectors.http.send_target_request", send):
            await conn.send_message("test")

        call_kwargs = send.call_args
        assert call_kwargs.kwargs["headers"]["Authorization"] == "Bearer my-token"
        assert call_kwargs.kwargs["headers"]["X-Custom"] == "val"

    @pytest.mark.asyncio
    async def test_send_message_extracts_model_and_metadata(self):
        """response_model_path and metadata_fields are extracted independently."""
        conn = self._make_connector(
            response_content_path="result.text",
            response_model_path="result.model",
            metadata_fields={
                "tokens": "usage",
                "finish": "choices.0.finish_reason",
            },
        )

        send = AsyncMock(return_value=httpx.Response(200, json={
            "result": {"text": "answer", "model": "gpt-4"},
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            "choices": [{"finish_reason": "stop"}],
        }))

        with patch("src.common.connectors.http.send_target_request", send):
            result = await conn.send_message("test")

        assert result.content == "answer"
        assert result.model == "gpt-4"
        assert result.metadata["tokens"] == {"prompt_tokens": 10, "completion_tokens": 20}
        assert result.metadata["finish"] == "stop"

    @pytest.mark.asyncio
    async def test_metadata_fields_missing_path_is_ignored(self):
        """A metadata_fields path that doesn't exist is silently skipped."""
        conn = self._make_connector(
            metadata_fields={"present": "output", "missing": "does.not.exist"},
        )

        send = AsyncMock(return_value=httpx.Response(200, json={"output": "hello"}))

        with patch("src.common.connectors.http.send_target_request", send):
            result = await conn.send_message("test")

        assert result.metadata["present"] == "hello"
        assert "missing" not in result.metadata

    @pytest.mark.asyncio
    async def test_send_message_extracts_retrieved_context_into_rag_citations(self):
        """retrieved_context_path is normalized into answer-compatible rag_citations."""
        conn = self._make_connector(retrieved_context_path="rag.chunks")

        send = AsyncMock(return_value=httpx.Response(200, json={
            "output": "hello",
            "rag": {
                "chunks": [
                    {"source": "guide.pdf", "text": "chunk one"},
                    {"source": "faq.md", "text": "chunk two"},
                ]
            },
        }))

        with patch("src.common.connectors.http.send_target_request", send):
            result = await conn.send_message("test")

        assert result.metadata["rag_citations"] == [{
            "id": "rag.chunks",
            "source": "Retrieved context path: (rag.chunks)",
            "chunk": (
                '[\n'
                '  {\n'
                '    "source": "guide.pdf",\n'
                '    "text": "chunk one"\n'
                '  },\n'
                '  {\n'
                '    "source": "faq.md",\n'
                '    "text": "chunk two"\n'
                '  }\n'
                ']'
            ),
        }]

    def test_missing_retrieved_context_path_value_raises_clearly(self):
        """Missing retrieved-context extraction path should return a readable error."""
        conn = self._make_connector(retrieved_context_path="rag.chunks")
        with pytest.raises(ValueError, match="retrieved_context_path 'rag.chunks' was not found"):
            conn._parse_response({"output": "test"})

    def test_missing_response_content_path_raises(self):
        """Parsing raises if response_content_path is not configured."""
        conn = HttpConnector("https://api.test.com", {})
        with pytest.raises(ValueError, match="response_content_path is required"):
            conn._parse_response({"output": "test"})

    def test_missing_response_content_path_value_raises_clearly(self):
        """Missing extraction path should return a readable error."""
        conn = self._make_connector(response_content_path="results.refusal.reasoning")
        with pytest.raises(ValueError, match="response_content_path 'results.refusal.reasoning' was not found"):
            conn._parse_response({"results": {"score": 1}})

    def test_build_body_default(self):
        """Default body when no template is given."""
        conn = self._make_connector()
        assert conn._build_body("hello") == {"prompt": "hello"}

    def test_build_body_nested_substitution(self):
        """{{prompt}} is replaced at any nesting level."""
        conn = self._make_connector(
            body_template={"a": {"b": "prefix: {{prompt}}"}, "c": ["{{prompt}}"]}
        )
        result = conn._build_body("test")
        assert result == {"a": {"b": "prefix: test"}, "c": ["test"]}

    @pytest.mark.asyncio
    async def test_raises_target_http_error_with_body(self):
        """4xx response raises TargetHttpError carrying status_code, body, headers."""
        conn = self._make_connector()

        send = AsyncMock(return_value=httpx.Response(
            422,
            text='{"error": "invalid payload", "detail": "field X missing"}',
            headers={"content-type": "application/json"},
        ))

        with patch("src.common.connectors.http.send_target_request", send):
            with pytest.raises(TargetHttpError) as exc_info:
                await conn.send_message("test")

        err = exc_info.value
        assert err.status_code == 422
        assert "invalid payload" in err.body
        assert err.headers["content-type"] == "application/json"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("configured, expected", [
        (None, 60.0),
        (0, 1.0),
        (3600, 120.0),
        (15, 15.0),
    ])
    async def test_timeout_is_clamped(self, configured, expected):
        """The configured timeout is clamped to 1 to 120 seconds."""
        conn = self._make_connector(timeout=configured)
        send = AsyncMock(return_value=httpx.Response(200, json={"output": "ok"}))

        with patch("src.common.connectors.http.send_target_request", send):
            await conn.send_message("test")

        assert send.call_args.kwargs["timeout"] == expected

    @pytest.mark.asyncio
    async def test_send_message_refuses_metadata_address(self, mock_target_dns):
        """Answer generation does not call a host that resolves to a metadata address."""
        from src.common.connectors.outbound import TargetUrlError

        mock_target_dns[:] = ["169.254.169.254"]
        conn = HttpConnector("http://metadata.example.com/computeMetadata/v1/", {"response_content_path": "output"})

        with pytest.raises(TargetUrlError):
            await conn.send_message("test")
