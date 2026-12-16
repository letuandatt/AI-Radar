"""RSS redirect and error contracts, exercised against a loopback feed."""

import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import httpx
import pytest

from app.fetchers.exceptions import FetchTimeoutError, HTTPStatusError, NetworkError
from app.fetchers.rss import RSSFetcher
from app.fetchers.rss_parser import RSSParser
from app.models.enriched_article import EnrichedArticle
from app.models.metadata import ExtractionResult
from app.models.source import RSSSource
from app.pipelines.acquisition import DefaultAcquisitionPipeline
from app.services.knowledge.object_builder import ObjectBuilder
from app.services.normalization.field_mapper import FieldMapper
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore

FEED = b"""<rss version="2.0"><channel><title>News</title>
<item><title>First</title><link>https://example.org/a</link><description>A</description></item>
<item><title>Second</title><link>https://example.org/b</link><description>B</description></item>
</channel></rss>"""


@pytest.fixture(scope="module")
def server():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            requests.append(path)
            routes = {
                "/old": (301, base + "/feed"),
                "/sub/start": (302, "../old"),
                "/loop": (307, "/loop"),
                "/broken": (308, "/missing?key=target-secret"),
            }
            if path.startswith("/hops/"):
                remaining = int(path.rsplit("/", 1)[1])
                routes[path] = (301, f"/hops/{remaining - 1}" if remaining > 1 else "/feed")
            if path in routes:
                code, target = routes[path]
                self.send_response(code)
                self.send_header("Location", target)
                self.end_headers()
            elif path == "/feed":
                self.send_response(200)
                self.send_header("Content-Type", "application/rss+xml")
                self.end_headers()
                self.wfile.write(FEED)
            else:
                self.send_error(404)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        base = f"http://127.0.0.1:{httpd.server_port}"
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield base, requests
        finally:
            httpd.shutdown()
            thread.join()


@pytest.fixture
def feed(server, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    base, requests = server
    requests.clear()
    return base, requests


@pytest.mark.parametrize("path", ["/old", "/sub/start", "/hops/5"])
def test_redirect_matches_direct_feed(feed, path, caplog):
    base, requests = feed
    direct = RSSSource(name="news", url=base + "/feed")
    moved = RSSSource(name="news", url=base + path)
    fetcher = RSSFetcher(timeout=5)
    assert fetcher.fetch_raw(direct) == FEED.decode()
    with caplog.at_level(logging.INFO, logger="app.fetchers.rss"):
        xml = fetcher.fetch_raw(moved)
    assert xml == FEED.decode()
    assert len(RSSParser().parse(xml, moved)) == 2
    assert requests[-1] == "/feed"
    assert moved.url in caplog.text and direct.url in caplog.text
    assert "301" in caplog.text and "200" in caplog.text


@pytest.mark.parametrize("path", ["/loop", "/hops/6"])
def test_redirect_limit(feed, path):
    base, requests = feed
    with pytest.raises(NetworkError, match="redirect") as error:
        RSSFetcher().fetch_raw(RSSSource(name="bad", url=base + path))
    assert base + path in str(error.value)
    assert len(requests) == 6  # Original request plus at most five followed locations.
    assert "/feed" not in requests


def test_redirect_404_redacts_both_urls(feed, caplog):
    base, _ = feed
    url = base.replace("://", "://feed-user:feed-password@") + "/broken?token=source-secret"
    with caplog.at_level(logging.INFO), pytest.raises(HTTPStatusError, match="HTTP 404") as error:
        RSSFetcher().fetch_raw(RSSSource(name="bad", url=url))
    log = caplog.text + str(error.value)
    assert base + "/broken" in log and base + "/missing" in log
    for secret in ("feed-user", "feed-password", "source-secret", "target-secret"):
        assert secret not in log


@pytest.mark.parametrize(
    ("failure", "expected"),
    [(httpx.ReadTimeout, FetchTimeoutError), (httpx.ConnectError, NetworkError)],
)
def test_transport_error_preserves_timeout_and_hides_credentials(failure, expected, caplog):
    source = RSSSource(name="news", url="https://example.org/feed?token=private-value")
    with patch.object(
        httpx.HTTPTransport, "handle_request", side_effect=failure(source.url)
    ) as send:
        with pytest.raises(expected) as error:
            RSSFetcher(timeout=5.0).fetch_raw(source)
    assert send.call_args.args[0].extensions["timeout"]["read"] == 5.0
    assert "private-value" not in str(error.value) + caplog.text


def test_acquisition_keeps_good_feed_and_repeat_save_is_idempotent(feed, tmp_path):
    base, _ = feed
    rss, github, hf = Mock(), Mock(), Mock()
    github.get_all.return_value = hf.get_all.return_value = []
    with (
        patch("app.pipelines.acquisition.GitHubFetcher"),
        patch("app.pipelines.acquisition.HuggingFaceFetcher"),
    ):
        pipeline = DefaultAcquisitionPipeline(rss, github, hf)
    store = SQLiteKnowledgeStore(tmp_path / "feed.db")
    extraction = ExtractionResult(summary="News", topics=[], entities=[], relevance_score=0.8)
    try:
        for path, created in [("/old", 2), ("/feed", 0)]:
            rss.get_all.return_value = [
                RSSSource(name="bad", url=base + "/loop"),
                RSSSource(name="good", url=base + path),
            ]
            with patch("app.pipelines.acquisition.save_acquisition_result"):
                result = pipeline.run()
            assert (result.successful_sources, result.failed_sources) == (1, 1)
            assert [(e.source_name, e.error_type) for e in result.errors] == [
                ("bad", "NetworkError")
            ]
            assert [a.title for a in result.articles] == ["First", "Second"]
            assert all(a.source_name == "good" for a in result.articles)
            enriched = [
                EnrichedArticle(article=a, extraction=extraction, extraction_status="success")
                for a in FieldMapper().map(result.articles)
            ]
            saved = store.save_objects(ObjectBuilder().build(enriched))
            assert (saved.created, saved.skipped, store.count()) == (created, 2 - created, 2)
    finally:
        store.close()
