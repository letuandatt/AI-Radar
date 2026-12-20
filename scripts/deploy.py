"""Host-side cutover. Every release has its own checkout and private configuration."""

import argparse
import hashlib
import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path

from scripts.validate_deployment import COMPOSE, compose_env, output, private_env, require

STATE = Path("/var/lib/ai-radar-deploy")
RUN = ["run", "--rm", "--no-deps", "-T", "--entrypoint", "python", "app"]
CHECK = [*RUN, "-m", "scripts.validate_deployment", "--runtime"]


@contextmanager
def maintenance():
    import fcntl

    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def fingerprint(directory):
    # Never disclose the checksum of private runtime configuration.
    h = hashlib.sha256()
    for name in (
        ".env.production",
        ".deploy/release.json",
        "docker-compose.yml",
        "docker-compose.prod.yml",
    ):
        data = (directory / name).read_bytes()
        h.update(len(data).to_bytes(8, "big"))
        h.update(data)
    return h.hexdigest()


def check_release(directory, label):
    require(
        (STATE / (label + "-config")).read_text() == fingerprint(directory),
        "release settings changed",
    )


def run(*args, **kw):
    subprocess.run(args, check=True, **kw)


def record(name, value):
    temp = STATE / (name + ".new")
    temp.write_text(str(value))
    temp.replace(STATE / name)


def compose(*args):
    run(*COMPOSE, *args, env=compose_env())


def precheck():
    run("python", "-m", "scripts.validate_deployment", "--production", "--json")


def frozen_backup():
    from scripts.backup import host

    host()


def schema():
    return output(*COMPOSE, *RUN, "-m", "scripts.backup", "--schema", env=compose_env())


def compatible(actual, expected):
    require(len(actual) == 64 and actual == expected, "incompatible schema, stay isolated")


def switch(args):
    current, prepared = STATE / "current", STATE / "prepared"
    target = Path.cwd()
    if args.rollback and not args.dry_run:
        target = Path((STATE / "previous").read_text())
    old = Path(current.read_text()) if current.exists() else None
    if args.rollback and prepared.exists():
        old = Path(prepared.read_text())
    if args.dry_run:
        print("rollback" if args.rollback else "upgrade" if old else "first installation")
        print("validate -> freeze writers -> backup -> accounts -> liveness -> HTTPS")
        return
    require(os.environ.get("RADAR_ISOLATED") == "yes", "isolate traffic and external jobs")
    os.chdir(target)
    precheck()
    if args.rollback:
        check_release(target, "previous")
    if args.activate:
        check_release(target, "prepared")
        require(prepared.read_text() == str(target), "not prepared")
    else:
        require(args.rollback or not prepared.exists(), "pending cutover")
        if old:
            require(old != target, "use a separate immutable checkout")
            check_release(old, "prepared" if prepared.exists() else "current")
            os.chdir(old)
            precheck()
            before = private_env()
            os.chdir(target)
            after = private_env()
            require(
                all(
                    before[k] == after[k]
                    for k in ("QDRANT_API_KEY", "EMBEDDING_PROVIDER", "RADAR_HOST")
                ),
                "separate migration needed",
            )
        else:
            require(
                args.prepare and (STATE / "native-fallback").is_file(),
                "prepare native fallback first",
            )
            require(not output(*COMPOSE, "ps", "-aq", env=compose_env()), "unmanaged installation")
        compose("pull", "app", "proxy", "qdrant")
        compose(*CHECK)
        if old:
            os.chdir(old)
            compose("stop", "proxy", "app")
            live = schema()
            if args.rollback:
                compatible(live, (STATE / "previous-schema").read_text())
            frozen_backup()
            if not args.rollback:
                record("previous-config", fingerprint(old))
                record("previous-schema", live)
                record("previous", old)
            os.chdir(target)
        record("prepared-config", fingerprint(target))
        record("prepared", target)
        compose("up", "-d", "qdrant")
        if args.prepare:
            print(
                "Keep traffic isolated. Complete the offline accounts checklist before --activate."
            )
            return
    compose(*CHECK, "--active")
    if args.activate:
        frozen_backup()
    compose("up", "-d", "--no-deps", "app")
    run("deploy/wait_healthy.sh", *COMPOSE, env=compose_env())
    compose("up", "-d", "--no-deps", "--force-recreate", "proxy")
    run(
        "python",
        "-m",
        "scripts.verify_deployment",
        "--base-url",
        private_env()["WEB_PUBLIC_ORIGIN"],
        "--compose",
        "--json",
    )
    check_release(target, "prepared")
    record("current-config", fingerprint(target))
    record("current", target)
    prepared.unlink()
    print("Verified. Traffic remains isolated until operator approval.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    for flag in ("prepare", "activate", "upgrade", "rollback"):
        mode.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if not any(vars(args).values()):
        parser.error("choose an operation")
    try:
        if args.dry_run:
            switch(args)
        else:
            with maintenance():
                switch(args)
    except Exception:
        print(json.dumps({"ok": False, "reason": "cutover stopped, keep traffic isolated"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
