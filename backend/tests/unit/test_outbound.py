"""
Unit tests for the outbound request checks used by target connectors.
"""

import asyncio

import httpx
import pytest

from src.common.config import get_settings
from src.common.connectors import outbound
from src.common.connectors.outbound import (
    MAX_RESPONSE_BYTES,
    TargetResponseTooLargeError,
    TargetUrlError,
    check_target_url,
    clamp_timeout,
    is_public_address,
    resolve_target_url,
    same_origin,
    send_target_request,
)


@pytest.fixture
def allow_private_targets(monkeypatch):
    """Turn on ALLOW_PRIVATE_TARGETS for one test."""
    monkeypatch.setattr(get_settings(), "allow_private_targets", True)


@pytest.fixture
def transport(monkeypatch):
    """Route outbound httpx clients to a mock transport and record requests.

    ``state["proxies"]`` records the proxy of each transport that was built.
    Proxy variables are cleared, so tests set the ones they need.
    """
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)

    state = {"requests": [], "handler": None, "proxies": []}

    async def handle(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        return await state["handler"](request)

    real_client = httpx.AsyncClient
    real_transport = httpx.AsyncHTTPTransport

    def transport_factory(*args, proxy=None, **kwargs):
        state["proxies"].append(proxy)
        return real_transport(*args, proxy=proxy, **kwargs)

    def client_factory(**kwargs):
        kwargs.pop("transport", None)
        return real_client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport_factory)
    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    return state


def _reply(status_code: int = 200, **kwargs):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, **kwargs)
    return handler


@pytest.mark.unit
class TestAddressRules:

    @pytest.mark.parametrize("address", [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "::",
        "fe80::1",
        "fd00:ec2::254",
        "fc00::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "64:ff9b::a9fe:a9fe",
        "64:ff9b::a00:5",
        "64:ff9b:1::a00:5",
        "::127.0.0.1",
        "::10.0.0.5",
        "2002:a00:5::1",
        "fec0::1",
        "not-an-ip",
    ])
    def test_non_public_addresses_are_refused(self, address):
        assert is_public_address(address) is False

    @pytest.mark.parametrize("address", ["93.184.216.34", "8.8.8.8", "2001:4860:4860::8888", "64:ff9b::808:808"])
    def test_public_addresses_are_allowed(self, address):
        assert is_public_address(address) is True


@pytest.mark.unit
class TestCheckTargetUrl:

    @pytest.mark.parametrize("url", [
        "",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "gopher://example.com",
        "example.com/no-scheme",
        "http://",
    ])
    def test_invalid_scheme_or_host_is_refused(self, url):
        with pytest.raises(TargetUrlError):
            check_target_url(url)

    @pytest.mark.parametrize("url", [
        "http://169.254.169.254/latest/meta-data/",
        "http://[fd00:ec2::254]/latest/meta-data/",
        "http://127.0.0.1:8000/",
        "http://10.0.0.5/api",
        "http://localhost:8000/",
        "http://api.localhost/",
    ])
    def test_local_and_private_literals_are_refused(self, url):
        with pytest.raises(TargetUrlError, match="ALLOW_PRIVATE_TARGETS"):
            check_target_url(url)

    def test_public_https_url_is_allowed(self):
        assert check_target_url("https://api.example.com/v1/chat").host == "api.example.com"

    def test_allow_private_targets_allows_local_addresses(self, allow_private_targets):
        assert check_target_url("http://localhost:8000/").host == "localhost"
        assert check_target_url("http://10.0.0.5/api").host == "10.0.0.5"


@pytest.mark.unit
class TestResolveTargetUrl:

    @pytest.mark.asyncio
    async def test_host_resolving_to_metadata_address_is_refused(self, mock_target_dns):
        mock_target_dns[:] = ["169.254.169.254"]
        with pytest.raises(TargetUrlError, match="private"):
            await resolve_target_url("http://metadata.example.com/computeMetadata/v1/")

    @pytest.mark.asyncio
    async def test_host_resolving_to_private_address_is_refused(self, mock_target_dns):
        mock_target_dns[:] = ["10.0.0.5"]
        with pytest.raises(TargetUrlError):
            await resolve_target_url("https://internal.example.com/api")

    @pytest.mark.asyncio
    async def test_host_with_any_private_answer_is_refused(self, mock_target_dns):
        mock_target_dns[:] = ["93.184.216.34", "192.168.0.10"]
        with pytest.raises(TargetUrlError):
            await resolve_target_url("https://mixed.example.com/api")

    @pytest.mark.asyncio
    async def test_allow_private_targets_allows_private_answer(self, mock_target_dns, allow_private_targets):
        mock_target_dns[:] = ["10.0.0.5"]
        resolved = await resolve_target_url("https://internal.example.com/api")
        assert resolved.addresses == ("10.0.0.5",)

    @pytest.mark.asyncio
    async def test_unresolvable_host_raises_connect_error(self, monkeypatch):
        async def fail(host, port):
            raise OSError("Name or service not known")

        monkeypatch.setattr(outbound, "_resolve_host", fail)
        with pytest.raises(httpx.ConnectError, match="Could not resolve host"):
            await resolve_target_url("https://nope.example.com")


@pytest.mark.unit
class TestCheckProviderApiBase:

    def test_public_https_url_is_allowed(self):
        url = "https://example.openai.azure.com"
        assert outbound.check_provider_api_base(url) == url

    @pytest.mark.parametrize("url", [
        "http://example.openai.azure.com",
        "ftp://example.openai.azure.com",
        "example.openai.azure.com",
    ])
    def test_non_https_url_is_refused(self, url):
        with pytest.raises(TargetUrlError, match="https"):
            outbound.check_provider_api_base(url)

    @pytest.mark.parametrize("url", [
        "https://169.254.169.254/latest",
        "https://10.0.0.5:8080/v1",
        "https://[64:ff9b::a00:5]/v1",
        "https://localhost:4000",
    ])
    def test_local_and_private_literals_are_refused(self, url):
        with pytest.raises(TargetUrlError, match="ALLOW_PRIVATE_TARGETS"):
            outbound.check_provider_api_base(url)

    def test_host_resolving_to_private_address_is_refused(self, mock_target_dns):
        mock_target_dns[:] = ["93.184.216.34", "10.0.0.5"]
        with pytest.raises(TargetUrlError, match="ALLOW_PRIVATE_TARGETS"):
            outbound.check_provider_api_base("https://internal.example.com/v1")

    def test_unresolvable_host_is_refused(self, monkeypatch):
        def fail(host, port):
            raise OSError("Name or service not known")

        monkeypatch.setattr(outbound, "_resolve_host_sync", fail)
        with pytest.raises(TargetUrlError, match="Could not resolve host"):
            outbound.check_provider_api_base("https://nope.example.com")

    def test_allow_private_targets_turns_the_check_off(self, allow_private_targets):
        assert outbound.check_provider_api_base("http://localhost:4000") == "http://localhost:4000"


@pytest.mark.unit
class TestSendTargetRequest:

    @pytest.mark.asyncio
    async def test_connects_to_checked_address_when_dns_answer_changes(self, monkeypatch, transport):
        answers = iter([["93.184.216.34"], ["127.0.0.1"]])
        lookups = []

        async def changing_resolve(host, port):
            lookups.append(host)
            return next(answers)

        monkeypatch.setattr(outbound, "_resolve_host", changing_resolve)
        transport["handler"] = _reply(200, json={"ok": True})

        response = await send_target_request(
            "POST", "https://api.example.com/v1/chat", json={"q": "hi"}, timeout=10
        )

        assert response.json() == {"ok": True}
        assert lookups == ["api.example.com"]
        sent = transport["requests"][0]
        assert sent.url.host == "93.184.216.34"
        assert sent.headers["host"] == "api.example.com"
        assert sent.extensions["sni_hostname"] == "api.example.com"
        assert str(response.request.url) == "https://api.example.com/v1/chat"

    @pytest.mark.asyncio
    async def test_tries_next_checked_address_when_connect_fails(self, mock_target_dns, transport):
        mock_target_dns[:] = ["2606:4700::1111", "93.184.216.34"]

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "2606:4700::1111":
                raise httpx.ConnectError("Network is unreachable", request=request)
            return httpx.Response(200, json={"ok": True})

        transport["handler"] = handler

        response = await send_target_request("GET", "https://dual.example.com/", timeout=10)

        assert response.json() == {"ok": True}
        assert [r.url.host for r in transport["requests"]] == ["2606:4700::1111", "93.184.216.34"]

    @pytest.mark.asyncio
    async def test_raises_connect_error_when_every_address_fails(self, mock_target_dns, transport):
        mock_target_dns[:] = ["93.184.216.34", "93.184.216.35"]

        async def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Connection refused", request=request)

        transport["handler"] = handler

        with pytest.raises(httpx.ConnectError):
            await send_target_request("GET", "https://down.example.com/", timeout=10)

        assert len(transport["requests"]) == 2

    @pytest.mark.asyncio
    async def test_env_proxy_sends_by_host_name(self, mock_target_dns, transport, monkeypatch):
        monkeypatch.setenv("HTTPS_PROXY", "http://proxy.internal:3128")
        transport["handler"] = _reply(200, json={"ok": True})

        response = await send_target_request("GET", "https://api.example.com/v1", timeout=10)

        assert response.json() == {"ok": True}
        assert transport["proxies"] == ["http://proxy.internal:3128"]
        sent = transport["requests"][0]
        assert sent.url.host == "api.example.com"
        assert "sni_hostname" not in sent.extensions

    @pytest.mark.asyncio
    async def test_env_proxy_still_refuses_private_answer(self, mock_target_dns, transport, monkeypatch):
        monkeypatch.setenv("HTTPS_PROXY", "http://proxy.internal:3128")
        mock_target_dns[:] = ["10.0.0.5"]
        transport["handler"] = _reply(200)

        with pytest.raises(TargetUrlError):
            await send_target_request("GET", "https://internal.example.com/", timeout=10)

        assert transport["requests"] == []

    @pytest.mark.asyncio
    async def test_no_proxy_host_is_pinned_without_proxy(self, mock_target_dns, transport, monkeypatch):
        monkeypatch.setenv("HTTPS_PROXY", "http://proxy.internal:3128")
        monkeypatch.setenv("NO_PROXY", "api.example.com")
        mock_target_dns[:] = ["93.184.216.34"]
        transport["handler"] = _reply(200)

        await send_target_request("GET", "https://api.example.com/", timeout=10)

        assert transport["proxies"] == [None]
        assert transport["requests"][0].url.host == "93.184.216.34"

    @pytest.mark.asyncio
    async def test_redirects_are_not_followed(self, transport):
        transport["handler"] = _reply(302, headers={"location": "http://169.254.169.254/"})

        response = await send_target_request("GET", "https://api.example.com", timeout=10)

        assert response.status_code == 302
        assert len(transport["requests"]) == 1

    @pytest.mark.asyncio
    async def test_blocked_address_sends_no_request(self, mock_target_dns, transport):
        mock_target_dns[:] = ["169.254.169.254"]
        transport["handler"] = _reply(200)

        with pytest.raises(TargetUrlError):
            await send_target_request("GET", "http://metadata.example.com/", timeout=10)

        assert transport["requests"] == []

    @pytest.mark.asyncio
    async def test_response_larger_than_limit_is_refused(self, transport):
        transport["handler"] = _reply(200, content=b"x" * (MAX_RESPONSE_BYTES + 1))

        with pytest.raises(TargetResponseTooLargeError):
            await send_target_request("GET", "https://api.example.com", timeout=10)

    @pytest.mark.asyncio
    async def test_total_deadline_stops_slow_response(self, monkeypatch, transport):
        monkeypatch.setattr(outbound, "MIN_TIMEOUT_SECONDS", 0.05)

        async def slow(request):
            await asyncio.sleep(5)
            return httpx.Response(200)

        transport["handler"] = slow

        with pytest.raises(httpx.TimeoutException):
            await send_target_request("GET", "https://api.example.com", timeout=0.05)


@pytest.mark.unit
class TestClampTimeout:

    @pytest.mark.parametrize("value, expected", [
        (None, 60.0),
        ("not-a-number", 60.0),
        (float("nan"), 60.0),
        (0, 1.0),
        (-5, 1.0),
        (30, 30.0),
        (9999, 120.0),
    ])
    def test_timeout_is_clamped(self, value, expected):
        assert clamp_timeout(value, 60) == expected


@pytest.mark.unit
class TestSameOrigin:

    def test_same_scheme_host_and_port_match(self):
        assert same_origin("https://API.example.com/v1", "https://api.example.com:443/v2?x=1")

    @pytest.mark.parametrize("other", [
        "http://api.example.com/v1",
        "https://api.example.com:8443/v1",
        "https://evil.example.net/v1",
        "",
        None,
    ])
    def test_different_origin_does_not_match(self, other):
        assert not same_origin("https://api.example.com/v1", other)
