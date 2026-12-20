"""Read-only streaming verification of a decrypted backup. Never extract or restore."""

import argparse
import hashlib
import json
import re
import sys
import tarfile

from scripts.validate_deployment import release_images, require

FILES = {
    "knowledge.db",
    "vectors.snapshot",
    "scheduler.json",
    "processing.json",
    "source_status.json",
    "history.json",
    "run_metrics.jsonl",
}


def verify(stream):
    hashes = {}
    sizes = {}
    metadata = {}
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        for item in archive:
            name = item.name
            require(
                item.isfile()
                and name not in hashes
                and name in FILES | {"manifest.json", "SHA256SUMS"},
                "unsafe archive entry",
            )
            src = archive.extractfile(item)
            if name in FILES:
                hashes[name] = hashlib.file_digest(src, "sha256").hexdigest()
                sizes[name] = item.size
            else:
                require(item.size < 65536, "metadata too large")
                metadata[name] = src.read()
                hashes[name] = hashlib.sha256(metadata[name]).hexdigest()
    del hashes["SHA256SUMS"]
    sums = "".join(f"{hashes[n]}  {n}\n" for n in sorted(hashes))
    require(metadata["SHA256SUMS"] == sums.encode(), "checksums")
    data = json.loads(metadata["manifest.json"])
    release_images(data["release"])
    require(
        data["format"] == 1
        and data["files"] == sizes
        and sizes["knowledge.db"] > 0
        and re.fullmatch("[0-9a-f]{64}", data["schema"])
        and data["collection"] == "knowledge_objects"
        and data["embedding"]["dimensions"] in (768, 1024)
        and data["qdrant"] == "1.19.1",
        "manifest",
    )
    require(
        sizes.get("vectors.snapshot", 0) > 0
        or data["counts"]["knowledge_objects"] == data["points"] == 0,
        "missing vectors",
    )
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", required=True, action="store_true")
    parser.add_argument("archive", type=argparse.FileType("rb"))
    args = parser.parse_args()
    try:
        info = verify(args.archive)
        print(json.dumps({"ok": True, "sha": info["release"]["sha"], "counts": info["counts"]}))
    except Exception:
        print('{"ok":false,"reason":"invalid backup"}')
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
