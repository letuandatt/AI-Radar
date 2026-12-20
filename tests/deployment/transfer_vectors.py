"""Transfer a test point from the disposable dev bind mount to a clean volume."""

import hashlib
import time

import httpx


def transfer():
    source = "http://source:6333/collections/upgrade_fixture"
    target = "http://qdrant:6333/collections/upgrade_fixture"
    with httpx.Client(timeout=30, trust_env=False) as client:
        for host in ("source", "qdrant"):
            for _ in range(40):
                try:
                    if client.get(f"http://{host}:6333/readyz").is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("Test Qdrant failed to start")
        client.put(source, json={"vectors": {"size": 2, "distance": "Dot"}}).raise_for_status()
        point = {"id": 32, "vector": [1.0, 0.0], "payload": {"sample": "upgrade"}}
        client.put(source + "/points?wait=true", json={"points": [point]}).raise_for_status()
        meta = client.post(source + "/snapshots").raise_for_status().json()["result"]
        binary = client.get(source + "/snapshots/" + meta["name"]).raise_for_status().content
        assert len(binary) == meta["size"] > 0
        if meta.get("checksum"):
            assert hashlib.sha256(binary).hexdigest() == meta["checksum"]
        client.post(
            target + "/snapshots/upload?priority=snapshot",
            files={"snapshot": (meta["name"], binary, "application/octet-stream")},
        ).raise_for_status()
        for url in (source, target):
            saved = client.get(url + "/points/32").raise_for_status().json()["result"]
            assert saved["id"] == point["id"] and saved["payload"] == point["payload"]


if __name__ == "__main__":
    transfer()
