import hashlib
import io
import json
import subprocess
import tarfile
from datetime import date, timedelta

import httpx
import pytest

from scripts.backup import publish, retain, snapshot
from scripts.restore import verify


def test_snapshot_bytes(tmp_path):
    payload = b"vector contents"

    def handle(req):
        assert req.headers["api-key"] == "test"
        if req.method == "POST":
            assert req.url.path == "/collections/knowledge_objects/snapshots"
            return httpx.Response(
                200,
                json={
                    "result": {
                        "name": "a.snapshot",
                        "size": len(payload),
                        "checksum": hashlib.sha256(payload).hexdigest(),
                    }
                },
            )
        assert req.url.path.endswith("/snapshots/a.snapshot")
        return httpx.Response(200, content=payload)

    with httpx.Client(
        base_url="https://qdrant",
        headers={"api-key": "test"},
        transport=httpx.MockTransport(handle),
    ) as c:
        snapshot(c, "knowledge_objects", tmp_path / "snap")
        assert (tmp_path / "snap").read_bytes() == payload


def archive(file, bad=False):
    data = {
        "sha": "1" * 40,
        "version": "staging",
        "compose": "2.40.0",
        "images": {
            arch: dict(app="sha256:" + "a" * 64, proxy="sha256:" + "b" * 64)
            for arch in ("amd64", "arm64")
        },
    }
    meta = dict(
        files={"knowledge.db": 3, "vectors.snapshot": 4},
        format=1,
        schema="a" * 64,
        embedding={"dimensions": 768},
        collection="knowledge_objects",
        qdrant="1.19.1",
        counts={"knowledge_objects": 1},
        points=1,
        release=data,
    )
    files = {
        "knowledge.db": b"sql",
        "vectors.snapshot": b"snap",
        "manifest.json": json.dumps(meta).encode(),
    }
    files["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(files[n]).hexdigest()}  {n}\n" for n in sorted(files)
    ).encode()
    if bad:
        files["vectors.snapshot"] = b"lost"
    with tarfile.open(file, "w") as tar:
        for name, content in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            tar.addfile(entry, io.BytesIO(content))


def test_corrupt(tmp_path):
    archive(tmp_path / "bad", True)
    with (tmp_path / "bad").open("rb") as src, pytest.raises(ValueError):
        verify(src)


def test_retention(tmp_path):
    files = [
        tmp_path / (date(2026, 10, 1) + timedelta(i)).strftime("radar-%Y%m%dT000000000000Z.gpg")
        for i in range(50)
    ]
    keep = retain(files)
    assert set(files[-7:]) <= keep and 9 <= len(keep) <= 11 and files[0] not in keep


@pytest.mark.integration
def test_encrypted_roundtrip(tmp_path, monkeypatch):
    import shutil

    if not shutil.which("gpg"):
        pytest.skip("GPG required")
    monkeypatch.setenv("GNUPGHOME", str(tmp_path))
    if subprocess.run(["gpgconf", "--launch", "gpg-agent"]).returncode:
        pytest.skip("This environment cannot create the agent socket")
    cmd = ["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", ""]
    subprocess.run(
        [*cmd, "--quick-generate-key", "Test <fixture@example.org>", "rsa2048", "encr", "1d"],
        check=True,
        capture_output=False,
    )
    fingerprint = (
        subprocess.check_output([*cmd, "--with-colons", "--list-keys"], text=True)
        .split("fpr:::::::::")[1]
        .split(":")[0]
    )
    other = tmp_path / "isolated-copy"
    other.mkdir()
    archive(tmp_path / "bundle.tar")
    dest = publish(tmp_path / "bundle.tar", other, fingerprint)
    assert b"knowledge.db" not in dest.read_bytes()
    decrypted = subprocess.check_output([*cmd, "--decrypt", str(dest)])
    assert verify(io.BytesIO(decrypted))["points"] == 1
