"""Capture in the offline app container, then encrypt on the trusted host."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx

from scripts.restore import verify
from scripts.validate_deployment import (
    COMPOSE,
    PRIVATE,
    compose_env,
    output,
    release_images,
    require,
)


def checksum(file):
    with file.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def schema(path):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute(
            "SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name,sql"
        ).fetchall()
        return hashlib.sha256(
            json.dumps([db.execute("PRAGMA user_version").fetchone(), rows]).encode()
        ).hexdigest()


def storage():
    from app.config.settings import Settings
    from app.services.repository.bootstrap import build_repository_config
    from app.storage.qdrant_tls import tls_options

    config = build_repository_config(Settings(_env_file=None))
    require(
        config.qdrant_url == "https://qdrant:6333"
        and config.qdrant_ca_cert
        and config.qdrant_api_key,
        "private TLS required",
    )
    return config, httpx.Client(
        base_url=config.qdrant_url,
        timeout=120,
        headers={"api-key": config.qdrant_api_key},
        **tls_options(config.qdrant_ca_cert),
    )


def snapshot(client, collection, dest):
    route = f"/collections/{collection}/snapshots"
    desc = client.post(route, params={"wait": "true"}).raise_for_status().json()["result"]
    name = desc["name"]
    require(re.fullmatch(r"[\w.-]+\.snapshot", name) and desc["size"] > 0, "snapshot")
    with client.stream("GET", route + "/" + name) as response, dest.open("xb") as out:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            out.write(chunk)
    require(
        dest.stat().st_size == desc["size"]
        and (not desc.get("checksum") or checksum(dest) == desc["checksum"]),
        "snapshot integrity",
    )
    return name


def capture(folder, release):
    from app.services.feedback.migration import backup_and_check
    from app.storage.knowledge.identity_store import IdentityStore

    release_images(release)
    config, client = storage()
    store = IdentityStore(config.sqlite_path)
    with store.connection(write=True) as db, client:
        backup_and_check(store, folder / "knowledge.db")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        counts = {
            t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("knowledge_objects", "accounts", "user_feedback", "account_feedback")
            if t in tables
        }
        for key, name in (
            ("SCHEDULER_STATE", "scheduler.json"),
            ("PROCESSING_STATE", "processing.json"),
            ("HISTORY", "history.json"),
            ("SOURCE_STATUS", "source_status.json"),
            ("RUN_METRICS", "run_metrics.jsonl"),
        ):
            src = Path(os.environ[key + "_PATH"])
            if src.exists():
                require(src.is_file() and not src.is_symlink(), "state")
                shutil.copyfile(src, folder / name)
        collection = config.qdrant_collection
        version = client.get("/").raise_for_status().json()["version"]
        info = client.get("/collections/" + collection)
        cohere = config.embedding_provider_type == "cohere"
        embedding = dict(
            provider=config.embedding_provider_type,
            model="embed-multilingual-v3.0" if cohere else "nomic-embed-text-v2-moe",
            dimensions=1024 if cohere else 768,
        )
        points = 0
        if info.status_code != 404 or counts["knowledge_objects"]:
            details = info.raise_for_status().json()["result"]
            points = details["points_count"]
            require(
                details["config"]["params"]["vectors"]["size"] == embedding["dimensions"],
                "embedding mismatch",
            )
            snapshot(client, collection, folder / "vectors.snapshot")
        data = dict(
            format=1,
            created=datetime.now(UTC).isoformat(),
            release=release,
            schema=schema(config.sqlite_path),
            qdrant=version,
            embedding=embedding,
            counts=counts,
            collection=collection,
            points=points,
            bm25="Rebuild from SQLite with RepositoryInitializer on a clean index path",
            files={f.name: f.stat().st_size for f in folder.iterdir()},
        )
        (folder / "manifest.json").write_text(json.dumps(data, sort_keys=True))
        sums = "".join(f"{checksum(f)}  {f.name}\n" for f in sorted(folder.iterdir()))
        (folder / "SHA256SUMS").write_text(sums)
    with tarfile.open(mode="w|", fileobj=sys.stdout.buffer) as tar:
        for f in sorted(folder.iterdir()):
            tar.add(f, arcname=f.name)


def retain(files):
    daily = {}
    weekly = {}
    for item in sorted(files, reverse=True):
        if not re.fullmatch(r"radar-\d{8}T\d{12}Z\.gpg", item.name):
            continue
        stamp = datetime.strptime(item.name, "radar-%Y%m%dT%H%M%S%fZ.gpg")
        daily.setdefault(stamp.date(), item)
        weekly.setdefault(stamp.isocalendar()[:2], item)
    return set(list(daily.values())[:7] + list(weekly.values())[:4])


def publish(archive, remote, recipient):
    require(re.fullmatch("[A-F0-9]{40}", recipient), "recipient fingerprint")
    with archive.open("rb") as src:
        data = verify(src)
    encrypted = archive.with_suffix(".gpg")
    subprocess.run(
        [
            "gpg",
            "--batch",
            "--trust-model",
            "always",
            "--recipient",
            recipient,
            "--output",
            str(encrypted),
            "--encrypt",
            str(archive),
        ],
        check=True,
    )
    dest = remote / datetime.now(UTC).strftime("radar-%Y%m%dT%H%M%S%fZ.gpg")
    digest = checksum(encrypted)
    with encrypted.open("rb") as src, dest.open("xb") as out:
        shutil.copyfileobj(src, out)
        out.flush()
        os.fsync(out.fileno())
    require(checksum(dest) == digest, "remote copy")
    dest.with_suffix(".sha256").write_text(digest + "  " + dest.name + "\n")
    print(json.dumps({"file": dest.name, "sha256": digest, "schema": data["schema"]}))
    return dest


def receipt(archive, dest, inventory):
    """Record the independently protected approval before rotating off-host copies."""
    with archive.open("rb") as src:
        data = verify(src)
    target = inventory / (dest.name + ".json")
    with target.open("x") as out:
        json.dump(
            dict(
                name=dest.name,
                sha256=checksum(dest),
                archive_sha256=checksum(archive),
                created=data["created"],
                release_sha=data["release"]["sha"],
            ),
            out,
        )
        out.flush()
        os.fsync(out.fileno())


def verified(file, inventory):
    if not re.fullmatch(r"radar-\d{8}T\d{12}Z\.gpg", file.name):
        return False
    try:
        datetime.strptime(file.name, "radar-%Y%m%dT%H%M%S%fZ.gpg")
        proof = inventory / (file.name + ".json")
        sums = file.with_suffix(".sha256")
        if any(f.is_symlink() or not f.is_file() for f in (file, proof, sums)):
            return False
        data = json.loads(proof.read_text())
        digest = checksum(file)
        return (
            file.stat().st_size > 0
            and data["name"] == file.name
            and data["sha256"] == digest
            and sums.read_text() == digest + "  " + file.name + "\n"
        )
    except (OSError, KeyError, TypeError, ValueError):
        return False


def rotate(remote, inventory, dest):
    good = {f for f in remote.glob("radar-*.gpg") if verified(f, inventory)}
    require(dest in good, "off-host verification")
    for f in sorted(good - retain(good) - {dest}):
        require(verified(dest, inventory) and verified(f, inventory), "changed during rotation")
        f.unlink()
        f.with_suffix(".sha256").unlink()
        (inventory / (f.name + ".json")).unlink()


def host():
    from scripts.deploy import RUN, STATE

    remote = STATE / "offhost"
    require(
        output("findmnt", "-M", str(remote), "-no", "FSTYPE")
        in {"nfs", "nfs4", "cifs", "fuse.sshfs"},
        "independent storage required",
    )
    child = compose_env()
    require(
        not output(*COMPOSE, "ps", "--status", "running", "-q", "app", "proxy", env=child),
        "writers running",
    )
    with tempfile.TemporaryDirectory(dir=STATE) as temp:
        archive = Path(temp) / "backup.tar"
        with archive.open("xb") as out:
            subprocess.run(
                [*COMPOSE, *RUN, "-m", "scripts.backup", "--capture"],
                env=child,
                input=(PRIVATE / "release.json").read_bytes(),
                stdout=out,
                check=True,
            )
        dest = publish(archive, remote, (STATE / "recipient").read_text().strip())
        inventory = STATE / "verified"
        inventory.mkdir(exist_ok=True, mode=0o700)
        require(not inventory.is_symlink() and not inventory.stat().st_mode & 0o077, "inventory")
        receipt(archive, dest, inventory)
        rotate(remote, inventory, dest)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["--capture"] and not sys.stdout.isatty():
            with tempfile.TemporaryDirectory(
                dir=os.environ["BACKUP_PATH"]
                if Path(os.environ["BACKUP_PATH"]).is_dir()
                else Path(os.environ["SQLITE_PATH"]).parent
            ) as work:
                capture(Path(work), json.load(sys.stdin))
        elif sys.argv[1:] == ["--schema"]:
            print(schema(Path(os.environ["SQLITE_PATH"])))
        elif sys.argv[1:] == ["--offline"]:
            from scripts.deploy import check_release, maintenance, precheck

            require(os.environ.get("RADAR_ISOLATED") == "yes", "maintenance required")
            with maintenance():
                precheck()
                check_release(Path.cwd(), "current")
                host()
        else:
            raise SystemExit(2)
    except Exception:
        raise SystemExit("Backup verification failed") from None
