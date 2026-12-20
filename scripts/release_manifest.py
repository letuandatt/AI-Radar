"""Validate dispatch and promote only the images exercised on staging."""

import json
import os
import re
import sys
from pathlib import Path

from scripts.validate_deployment import IMAGES, VERSION, output, release_images, require


def gate(branch, sha, revision, tier, tag, run):
    require(re.fullmatch("[a-f0-9]{40}", sha) and revision == sha, "revision")
    require(
        branch in {"refs/heads/main", "refs/heads/develop", "refs/heads/feature/deployment"},
        "branch",
    )
    if tier == "staging":
        require(not tag and not run, "staging parameters")
    else:
        require(
            tier == "production"
            and branch == "refs/heads/main"
            and re.fullmatch(VERSION, tag)
            and re.fullmatch("[1-9][0-9]*", run),
            "promotion",
        )
        require(output("git", "rev-parse", "refs/tags/" + tag + "^{commit}") == sha, "tag")


def assemble(sha, tag):
    path = Path("release.json")
    if tag:
        data = json.loads(path.read_text())
        require(data["sha"] == sha and data["version"] == "staging", "staged evidence")
        data["version"] = tag
    else:
        images = {"amd64": {}, "arm64": {}}
        for service, repo in IMAGES.items():
            index = json.loads(Path(service + ".json").read_text())["containerimage.digest"]
            require(re.fullmatch("sha256:[a-f0-9]{64}", index), "index")
            manifest = json.loads(
                output("docker", "buildx", "imagetools", "inspect", "--raw", repo + "@" + index)
            )
            for arch in images:
                (digest,) = [
                    item["digest"]
                    for item in manifest["manifests"]
                    if item["platform"]["os"] == "linux"
                    and item["platform"]["architecture"] == arch
                ]
                images[arch][service] = digest
        data = dict(
            sha=sha,
            version="staging",
            images=images,
            compose=output("docker", "compose", "version", "--short"),
        )
    release_images(data)
    path.write_text(json.dumps(data, sort_keys=True) + "\n")


if __name__ == "__main__":
    e = os.environ
    gate(e["GITHUB_REF"], e["GITHUB_SHA"], e["REVISION"], e["TIER"], e["TAG"], e["STAGING_RUN"])
    if sys.argv[1:] == ["assemble"]:
        assemble(e["REVISION"], e["TAG"])
