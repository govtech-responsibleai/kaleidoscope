"""
Integration tests for POST /targets/probe.

Probe returns the raw response body for inspection, without requiring
response_content_path — so the user can see the endpoint's actual shape
before declaring an extraction path.
"""

import pytest
from unittest.mock import AsyncMock, patch

from src.common.connectors.base import TargetHttpError
from src.common.database.models import Target


@pytest.mark.integration
class TestProbeEndpoint:

    def test_probe_success_returns_raw_body(self, auth_client, auth_headers):
        raw_body = {
            "request_id": "abc-123",
            "status": "completed",
            "results": {"refusal": {"score": 0.8, "reasoning": "refused"}},
        }

        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            mock_connector = AsyncMock()
            mock_connector.probe.return_value = raw_body
            mock_get.return_value = mock_connector

            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "endpoint_type": "http",
                    "api_endpoint": "https://api.example.com/validate",
                    "endpoint_config": {
                        "headers": {"x-api-key": "test-key"},
                        "body_template": {"input": "{{prompt}}"},
                    },
                    "prompt": "test probe prompt",
                },
                headers=auth_headers,
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert data["status_code"] == 200
        assert data["raw_body"] == raw_body
        mock_connector.probe.assert_awaited_once_with("test probe prompt")

    def test_probe_without_response_content_path(self, auth_client, auth_headers):
        """Probe must succeed even when endpoint_config lacks response_content_path."""
        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            mock_connector = AsyncMock()
            mock_connector.probe.return_value = {"foo": "bar"}
            mock_get.return_value = mock_connector

            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "endpoint_type": "http",
                    "api_endpoint": "https://api.example.com",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )

        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_probe_4xx_surfaces_response_body(self, auth_client, auth_headers):
        """A 422 from the target returns success=false with the body preserved."""
        err_body = '{"error": "field missing", "detail": "input is required"}'

        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            mock_connector = AsyncMock()
            mock_connector.probe.side_effect = TargetHttpError(
                status_code=422,
                body=err_body,
                headers={"content-type": "application/json"},
            )
            mock_get.return_value = mock_connector

            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "endpoint_type": "http",
                    "api_endpoint": "https://api.example.com",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is False
        assert data["status_code"] == 422
        assert data["raw_body"] == {"error": "field missing", "detail": "input is required"}
        assert "headers" not in data

    def test_probe_4xx_non_json_body_passes_through_as_string(self, auth_client, auth_headers):
        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            mock_connector = AsyncMock()
            mock_connector.probe.side_effect = TargetHttpError(
                status_code=500,
                body="Internal Server Error",
                headers={},
            )
            mock_get.return_value = mock_connector

            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "endpoint_type": "http",
                    "api_endpoint": "https://api.example.com",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )

        data = resp.json()
        assert data["success"] is False
        assert data["status_code"] == 500
        assert data["raw_body"] == "Internal Server Error"

    def test_probe_unknown_endpoint_type_returns_400(self, auth_client, auth_headers):
        resp = auth_client.post(
            "/api/v1/targets/probe",
            json={
                "endpoint_type": "not-a-real-type",
                "api_endpoint": "https://api.example.com",
                "endpoint_config": {},
            },
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "Unknown endpoint type" in resp.json()["detail"]

    def test_probe_requires_auth(self, auth_client):
        resp = auth_client.post(
            "/api/v1/targets/probe",
            json={
                "endpoint_type": "http",
                "api_endpoint": "https://api.example.com",
                "endpoint_config": {},
            },
        )
        assert resp.status_code == 401

    def test_probe_unresolvable_host_returns_error(self, auth_client, auth_headers, monkeypatch):
        from src.common.connectors import outbound

        async def fail(host, port):
            raise OSError("Name or service not known")

        monkeypatch.setattr(outbound, "_resolve_host", fail)

        resp = auth_client.post(
            "/api/v1/targets/probe",
            json={
                "endpoint_type": "http",
                "api_endpoint": "https://nope.example.com",
                "endpoint_config": {},
            },
            headers=auth_headers,
        )

        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is False
        assert "Could not resolve host" in data["error"]

    def test_probe_4xx_long_body_is_truncated(self, auth_client, auth_headers):
        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            mock_connector = AsyncMock()
            mock_connector.probe.side_effect = TargetHttpError(
                status_code=500,
                body="x" * 10000,
                headers={},
            )
            mock_get.return_value = mock_connector

            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "endpoint_type": "http",
                    "api_endpoint": "https://api.example.com",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )

        raw_body = resp.json()["raw_body"]
        assert raw_body.startswith("x" * 100)
        assert raw_body.endswith("(truncated)")
        assert len(raw_body) < 4100

    @pytest.mark.parametrize("url", [
        "http://169.254.169.254/latest/meta-data/",
        "http://[fd00:ec2::254]/latest/meta-data/",
        "http://127.0.0.1:8000/api/v1/targets",
        "ftp://api.example.com/file",
    ])
    def test_probe_refuses_local_and_reserved_urls(self, auth_client, auth_headers, url):
        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={"endpoint_type": "http", "api_endpoint": url, "endpoint_config": {}},
                headers=auth_headers,
            )

        assert resp.status_code == 400
        mock_get.assert_not_called()

    def test_probe_refuses_host_that_resolves_to_private_address(
        self, auth_client, auth_headers, mock_target_dns
    ):
        mock_target_dns[:] = ["10.20.30.40"]

        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "endpoint_type": "http",
                    "api_endpoint": "https://internal.example.com/api",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )

        assert resp.status_code == 400
        assert "ALLOW_PRIVATE_TARGETS" in resp.json()["detail"]
        mock_get.assert_not_called()

    def test_probe_allows_private_address_when_private_targets_allowed(
        self, auth_client, auth_headers, mock_target_dns, monkeypatch
    ):
        from src.common.config import get_settings

        monkeypatch.setattr(get_settings(), "allow_private_targets", True)
        mock_target_dns[:] = ["10.20.30.40"]

        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            mock_connector = AsyncMock()
            mock_connector.probe.return_value = {"ok": True}
            mock_get.return_value = mock_connector

            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "endpoint_type": "http",
                    "api_endpoint": "http://localhost:9000/chat",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )

        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_probe_refuses_saved_auth_for_different_origin(
        self, auth_client, auth_headers, test_db, test_user
    ):
        owned_target = Target(
            name="Owned Target",
            user_id=test_user.id,
            api_endpoint="https://owned.example.com/chat",
            endpoint_type="http",
            endpoint_config={"response_content_path": "output"},
        )
        test_db.add(owned_target)
        test_db.commit()
        test_db.refresh(owned_target)

        with patch("src.query_generation.api.routes.targets.get_connector") as mock_get:
            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "target_id": owned_target.id,
                    "endpoint_type": "http",
                    "api_endpoint": "https://other-host.example.net/collect",
                    "endpoint_config": {
                        "auth": {"preset": "x-api-key", "is_configured": True, "masked_value": "sk-...1234"},
                    },
                },
                headers=auth_headers,
            )

        assert resp.status_code == 400
        assert "Enter the auth value again" in resp.json()["detail"]
        mock_get.assert_not_called()

    def test_probe_reuses_saved_auth_only_for_authorized_target(
        self, auth_client, auth_headers, test_db, test_user
    ):
        owned_target = Target(
            name="Owned Target",
            user_id=test_user.id,
            api_endpoint="https://owned.example.com",
            endpoint_type="http",
            endpoint_config={"response_content_path": "output"},
        )
        test_db.add(owned_target)
        test_db.commit()
        test_db.refresh(owned_target)
        owned_target_id = owned_target.id

        observed_ids = []

        def fake_get_connector(target_stub, db=None):
            observed_ids.append(target_stub.id)
            mock_connector = AsyncMock()
            mock_connector.probe.return_value = {"ok": True}
            return mock_connector

        with patch("src.query_generation.api.routes.targets.get_connector", side_effect=fake_get_connector):
            resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "target_id": owned_target_id,
                    "endpoint_type": "http",
                    "api_endpoint": "https://owned.example.com/v2/chat",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )
            other_origin_resp = auth_client.post(
                "/api/v1/targets/probe",
                json={
                    "target_id": owned_target_id,
                    "endpoint_type": "http",
                    "api_endpoint": "https://api.example.com",
                    "endpoint_config": {},
                },
                headers=auth_headers,
            )

        assert resp.status_code == 200
        assert resp.json()["success"] is True
        assert other_origin_resp.status_code == 200
        assert observed_ids == [owned_target_id, "probe"]
