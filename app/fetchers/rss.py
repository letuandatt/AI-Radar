"""RSS Feed Fetcher implementation.

This module provides the concrete implementation of the Fetcher protocol
for retrieving raw RSS feed content over HTTP.
"""

from contextvars import ContextVar

import httpx

from app.core import get_logger
from app.fetchers.exceptions import (
    FetchTimeoutError,
    HTTPStatusError,
    NetworkError,
)
from app.models.source import RSSSource

logger = get_logger(__name__)
_MAX_REDIRECTS = 5

# HTTPX logs the full URL before response hooks run. Only suppress those duplicate
# records during an RSS request in this context, leaving other clients untouched.
_fetching_rss = ContextVar("fetching_rss", default=False)
get_logger("httpx").addFilter(lambda record: not _fetching_rss.get())


def _log_url(url: httpx.URL) -> str:
    return str(url.copy_with(username=None, password=None, query=None, fragment=None))


class RSSFetcher:
    """Fetches raw RSS feed content using HTTP GET requests.

    This implementation uses the `httpx` library to perform synchronous
    HTTP requests. It handles network errors, timeouts, and HTTP status
    codes, translating them into domain-specific exceptions to decouple
    the business logic from the underlying HTTP library.
    """

    def __init__(self, timeout: float = 10.0) -> None:
        """Initialize the fetcher with a specific timeout.

        Args:
            timeout: The maximum time in seconds to wait for a response.
        """
        self._timeout = timeout

    def fetch_raw(self, source: RSSSource) -> str:
        """Fetch raw XML content from the given RSS source.

        Args:
            source: The RSS source to fetch from.

        Returns:
            The raw string content of the RSS feed.

        Raises:
            FetchTimeoutError: If the request exceeds the time limit.
            NetworkError: If the request fails or exceeds the redirect limit.
            HTTPStatusError: If the final HTTP response is unsuccessful.
        """
        try:
            origin = _log_url(httpx.URL(source.url))
        except httpx.InvalidURL:
            raise NetworkError("Invalid RSS feed URL") from None

        def log_response(response: httpx.Response) -> None:
            logger.info(
                "RSS source=%s url=%s status=%d",
                origin,
                _log_url(response.url),
                response.status_code,
            )

        token = _fetching_rss.set(True)
        try:
            with httpx.Client(
                timeout=self._timeout,
                follow_redirects=True,
                max_redirects=_MAX_REDIRECTS,
                event_hooks={"response": [log_response]},
            ) as client:
                response = client.get(source.url)
                response.raise_for_status()
                return response.text
        except httpx.TimeoutException:
            logger.error("Timeout while fetching %s", origin)
            raise FetchTimeoutError(f"Timeout fetching {origin}") from None
        except httpx.TooManyRedirects:
            logger.error("RSS redirect limit exceeded for %s", origin)
            raise NetworkError(f"Exceeded {_MAX_REDIRECTS} redirects fetching {origin}") from None
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            logger.error("HTTP error %d while fetching %s", status, origin)
            raise HTTPStatusError(f"HTTP {status} fetching {origin}") from None
        except (httpx.RequestError, httpx.InvalidURL) as error:
            logger.error("%s while fetching %s", type(error).__name__, origin)
            raise NetworkError(f"Request error fetching {origin}") from None
        finally:
            _fetching_rss.reset(token)
