"""Container-local probes. Do not follow redirects or use environment proxies."""

import json
import os
import ssl
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_json(url):
    handlers = [ProxyHandler({}), DirectOnly()]
    request = Request(url)
    if url == "https://qdrant:6333/collections":
        handlers.append(
            HTTPSHandler(context=ssl.create_default_context(cafile=os.environ["QDRANT_CA_CERT"]))
        )
        request.add_header("api-key", os.environ["QDRANT_API_KEY"])
    with build_opener(*handlers).open(request, timeout=3) as response:
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("Unexpected probe response")
        return json.loads(response.read(65536))


def main(action):
    if action == "live":
        if read_json("http://127.0.0.1:8000/_internal/live") != {"status": "ok"}:
            raise SystemExit(1)
    elif action == "storage":
        for key in (
            "SQLITE_PATH",
            "BM25_INDEX_PATH",
            "RUN_METRICS_PATH",
            "HISTORY_PATH",
            "SOURCE_STATUS_PATH",
            "PROCESSING_STATE_PATH",
            "SCHEDULER_STATE_PATH",
        ):
            directory = Path(os.environ[key]).parent
            directory.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=directory):
                pass
    elif action == "wait":
        url = os.environ["QDRANT_URL"].rstrip("/")
        if urlsplit(url).hostname != "qdrant":
            raise SystemExit("Expected the Compose Qdrant service")
        for _ in range(30):
            try:
                if read_json(url + "/collections").get("status") == "ok":
                    return
            except (URLError, OSError, ValueError):
                pass
            time.sleep(1)
        raise SystemExit("Qdrant did not become ready")
    else:
        raise SystemExit(2)


if __name__ == "__main__":
    main(sys.argv[1])
