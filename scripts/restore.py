"""Verify by default. Explicit recovery only publishes a separate isolated tree."""

import hashlib
import json
import os
import re
import sys
import tarfile
from pathlib import Path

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
    from scripts.production_report import Parser
    from scripts.recovery import execute, precheck

    parser = Parser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--yes", action="store_true")
    parser.add_argument("--stop-app", action="store_true")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("archive", nargs="?", type=Path)
    args = parser.parse_args()
    if args.archive:
        if args.yes or args.stop_app or args.manifest or args.target:
            parser.error("verify only")
    elif not args.manifest or not args.target or (args.stop_app and not args.yes):
        parser.error("incomplete recovery request")
    try:
        if args.archive:
            if str(args.archive) == "-":
                info = verify(sys.stdin.buffer)
            else:
                with args.archive.open("rb") as src:
                    info = verify(src)
        elif args.yes:
            previous = os.umask(0o077)
            try:
                info = execute(args.manifest, args.target, args.stop_app)
            finally:
                os.umask(previous)
        else:
            _, _, info = precheck(args.manifest, args.target)
        counts = {
            k: v
            for k, v in info["counts"].items()
            if k in ("knowledge_objects", "accounts", "user_feedback", "account_feedback")
            and type(v) is int
        }
        print(
            json.dumps(
                dict(
                    ok=True,
                    mode="isolated" if args.yes else "dry-run",
                    sha=info["release"]["sha"],
                    counts=counts,
                )
            )
        )
        return 0
    except Exception:
        print('{"ok":false,"reason":"recovery blocked, keep target isolated"}')
        return 1


if __name__ == "__main__":
    sys.exit(main())
