"""Continue seed.py in the disposable one-shot process."""

import os
import socket
import ssl
from pathlib import Path

import httpx

from app.storage.vector.base import VectorPoint
from app.storage.vector.qdrant_store import QdrantVectorStore
from scripts.backup import storage

PUBLIC = "f90ea80e-a0a1-4dcd-909b-15b77d92a014"
INTERNAL = "439d9ee2-f32f-4d16-ab05-813522cb4330"


def populate(seed):
    config, client = storage()
    with client:
        assert client.get("/collections").status_code == 200
        context = ssl.create_default_context(cafile=config.qdrant_ca_cert)
        for headers in ({}, {"api-key": "wrong"}):
            assert httpx.get(
                config.qdrant_url + "/collections", headers=headers, verify=context, trust_env=False
            ).status_code in (401, 403)
        for ctx, name in ((ssl.create_default_context(), "qdrant"), (context, "mismatch")):
            try:
                with socket.create_connection(("qdrant", 6333), timeout=4) as sock:
                    ctx.wrap_socket(sock, server_hostname=name)
            except ssl.SSLCertVerificationError:
                continue
            raise AssertionError("Storage certificate unexpectedly trusted")
    seed(
        config.sqlite_path,
        Path(os.environ["SCHEDULER_STATE_PATH"]),
        os.environ["SMOKE_PASSWORD"],
        identifiers={"Public": PUBLIC, "Internal": INTERNAL},
    )
    vectors = QdrantVectorStore(
        url=config.qdrant_url,
        api_key=config.qdrant_api_key,
        ca_cert=config.qdrant_ca_cert,
        collection_name=config.qdrant_collection,
    )
    try:
        vectors.ensure_collection(768)
        vectors.upsert_points(
            [
                VectorPoint(
                    i,
                    [1.0] + [0.0] * 767,
                    {"source_type": "rss", "source_name": name, "title": name},
                )
                for i, name in ((PUBLIC, "Public"), (INTERNAL, "Internal"))
            ]
        )
        assert vectors.count() == 2
    finally:
        vectors.close()
