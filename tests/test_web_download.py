import socket
from unittest.mock import MagicMock, Mock

import pytest

from tosai.orchestrator import repo_download, web_download


@pytest.fixture
def network(monkeypatch):
    monkeypatch.setenv("TOSAI_WEB_BLOCKED_CIDRS", "8.8.4.0/24")
    resolve = Mock()
    dial = Mock()
    monkeypatch.setattr(repo_download, "_resolve", resolve)
    monkeypatch.setattr(web_download, "PinnedHTTPS", dial)
    return resolve, dial


def address(ip):
    if ":" in ip:
        return [(socket.AF_INET6, 0, 0, "", (ip, 443, 0, 0))]
    return [(socket.AF_INET, 0, 0, "", (ip, 443))]


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::ffff:8.8.8.8", "8.8.4.4"])
def test_refuses_blocked_dns_answers(network, ip):
    resolve, dial = network
    resolve.return_value = address("8.8.8.8") + address(ip)
    with pytest.raises(ValueError):
        web_download.fetch_page("https://public.example/")
    dial.assert_not_called()


def response(status, headers, chunks=()):
    result = MagicMock()
    result.__enter__.return_value = result
    result.status = status
    result.getheader.side_effect = headers.get
    result.read1.side_effect = [*chunks, b""]
    return result


def test_redirect_keeps_pin_and_refuses_private_hop(network):
    resolve, dial = network
    resolve.side_effect = [address("8.8.8.8"), address("10.0.0.1")]
    dial.return_value.getresponse.side_effect = [
        response(302, {"Location": "/next"}),
        response(302, {"Location": "https://other.example/"}),
    ]
    with pytest.raises(ValueError):
        web_download.fetch_page("https://public.example/")
    assert [call.args[0] for call in resolve.call_args_list] == ["public.example", "other.example"]
    assert [call.args[1] for call in dial.call_args_list] == [(socket.AF_INET, ("8.8.8.8", 443))] * 2
    for call in dial.return_value.request.call_args_list:
        assert call.kwargs["headers"] == {"User-Agent": "TosAI", "Accept-Encoding": "identity"}


def test_body_limit_and_deadline(network, monkeypatch):
    resolve, dial = network
    resolve.return_value = address("8.8.8.8")
    monkeypatch.setattr(web_download, "MAX_BYTES", 4)
    dial.return_value.getresponse.return_value = response(200, {"Content-Type": "text/plain"}, [b"12345"])
    with pytest.raises(repo_download.DownloadTooLarge):
        web_download.fetch_page("https://public.example/")
    clock = Mock(side_effect=[0, web_download.TIMEOUT + 1])
    monkeypatch.setattr(web_download, "time", Mock(monotonic=clock))
    monkeypatch.setattr(web_download, "_remaining", Mock(side_effect=TimeoutError))
    dial.return_value.getresponse.return_value = response(200, {"Content-Type": "text/plain"}, [b"12"])
    with pytest.raises(TimeoutError):
        web_download.fetch_page("https://public.example/")


def test_readable_text_and_pdf_use_bounded_safe_extraction(monkeypatch):
    from tosai.orchestrator import web_content

    url = "https://public.example/"
    html = b"<head><title>hidden</title></head><script>run rm</script><style>hidden</style><p>Hello</p>"
    page = web_content.extract(url, "text/html", html, 1)
    assert page["text"] == "Hello"
    assert page["url"] == url
    assert page["fetched_at"].endswith("+00:00")
    parse = Mock(return_value=(b"%PDF-fixture", "PDF " + "x" * 5000))
    monkeypatch.setattr(web_content.attachment_content, "_binary", parse)
    page = web_content.extract(url, "application/pdf", b"%PDF-fixture", 9)
    parse.assert_called_once_with(b"%PDF-fixture", "PDF", 12, 9)
    assert len(page["text"].encode()) == web_content.TEXT_BYTES


def test_redirect_limit_keeps_original_dns_pin(network):
    resolve, dial = network
    resolve.side_effect = [address("8.8.8.8"), address("127.0.0.1")]
    dial.return_value.getresponse.side_effect = [
        response(302, {"Location": "/again"}) for _ in range(4)
    ]
    with pytest.raises(ValueError, match="Too many page redirects"):
        web_download.fetch_page("https://public.example/")
    resolve.assert_called_once()
    assert dial.call_count == 4
    assert all(call.args[1] == (socket.AF_INET, ("8.8.8.8", 443)) for call in dial.call_args_list)


@pytest.mark.parametrize("url", ["https://localhost/", "http://public.example/", "https://u:p@public.example/"])
def test_invalid_url_never_resolves(network, url):
    resolve, dial = network
    with pytest.raises(ValueError):
        web_download.fetch_page(url)
    resolve.assert_not_called()
    dial.assert_not_called()
