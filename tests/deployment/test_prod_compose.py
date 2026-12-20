from pathlib import Path

import pytest

from scripts.validate_deployment import release_images


def test_release_must_have_two_immutable_images_for_both_platforms():
    data = {
        "sha": "1" * 40,
        "version": "staging",
        "compose": "2.40.0",
        "images": {
            arch: dict(app="sha256:" + "a" * 64, proxy="sha256:" + "b" * 64)
            for arch in ("amd64", "arm64")
        },
    }
    assert release_images(data, "arm64")["app"].startswith("ghcr.io/letuandatt/ai-radar@sha256:")
    data["images"]["amd64"]["proxy"] = "latest"
    with pytest.raises(ValueError):
        release_images(data, "arm64")


def test_https_proxy_drops_untrusted_forwarding_headers():
    conf = Path("docker/proxy.prod.conf").read_text()
    assert "8443 ssl" in conf and "proxy_buffering off" in conf
    assert 'Forwarded ""' in conf and "X-Forwarded-For $remote_addr" in conf
    assert "X-Forwarded-Proto $scheme" in conf and "access_log off" in conf
    assert "location ^~ /_internal { return 404; }" in conf
