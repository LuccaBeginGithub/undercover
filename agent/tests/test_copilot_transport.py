import httpx
import pytest

from agent import copilot_graph, copilot_transport

URL = "https://openrouter.ai/api/v1/chat/completions"


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout])
def test_connection_failure_uses_proxy_for_the_same_request(error):
    observed = []

    def direct(request):
        observed.append(("direct", str(request.url), request.content))
        raise error("connection failed", request=request)

    def proxy(request):
        observed.append(("proxy", str(request.url), request.content))
        return httpx.Response(200, json={"reply": "complete"})

    transport = copilot_transport.ConnectFailover(
        httpx.MockTransport(direct), httpx.MockTransport(proxy)
    )
    with httpx.Client(transport=transport) as client:
        response = client.post(URL, json={"text": "test question"})
    assert response.json() == {"reply": "complete"}
    assert [route for route, *_ in observed] == ["direct", "proxy"]
    assert observed[0][1:] == observed[1][1:]


@pytest.mark.parametrize("result", [200, 429, 503, httpx.ReadTimeout])
def test_transport_leaves_model_responses_and_read_timeouts_to_the_graph(result):
    def direct(request):
        if result is httpx.ReadTimeout:
            raise result("response timed out", request=request)
        return httpx.Response(result)

    def proxy(_):
        pytest.fail("The response or read timeout must not trigger transport failover.")

    transport = copilot_transport.ConnectFailover(
        httpx.MockTransport(direct), httpx.MockTransport(proxy)
    )
    with httpx.Client(transport=transport) as client:
        if result is httpx.ReadTimeout:
            with pytest.raises(httpx.ReadTimeout):
                client.post(URL)
        else:
            assert client.post(URL).status_code == result


@pytest.mark.parametrize(
    ("explicit_proxy", "bypass", "expected"),
    [
        (False, False, [None, "http://proxy.test:8000"]),
        (False, True, [None]),
        (True, False, []),
    ],
)
def test_worker_uses_one_client_and_honors_proxy_configuration(
    monkeypatch, explicit_proxy, bypass, expected
):
    for name in copilot_transport.PROXY_VARIABLES:
        for spelling in (name, name.lower()):
            monkeypatch.delenv(spelling, raising=False)
    if explicit_proxy:
        monkeypatch.setenv("https_proxy", "http://explicit.proxy.test:8001")
    monkeypatch.setattr(
        copilot_transport, "getproxies", lambda: {"https": "proxy.test:8000"}
    )
    monkeypatch.setattr(copilot_transport, "proxy_bypass", lambda _: bypass)
    configured = []

    def http_transport(*, proxy=None):
        configured.append(proxy)
        return httpx.MockTransport(lambda _: httpx.Response(200))

    monkeypatch.setattr(httpx, "HTTPTransport", http_transport)
    with copilot_transport.connections():
        client = copilot_transport.client()
        assert client is copilot_transport.client()
        assert client.timeout.connect == 8
    assert client.is_closed
    assert configured == expected


def test_copilot_model_uses_the_worker_client(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200))
    ) as client:
        monkeypatch.setattr(copilot_transport, "client", lambda: client)
        assert copilot_graph.model("test-model").http_client is client
