"""Inspect the selected release and its local Docker runtime without starting services."""

import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.version import VERSION
from scripts.backup import checksum
from scripts.deploy import STATE
from scripts.production_report import Report, arguments, client, load_plan
from scripts.validate_deployment import ARCH, output, release_images, require
from scripts.verify_deployment import API, body, runtime_image


def recent(folder, spec, now):
    item = spec["backup"]
    name = item["name"]
    require(re.fullmatch(r"radar-\d{8}T\d{12}Z\.gpg", name), "name")
    stamp = datetime.strptime(name, "radar-%Y%m%dT%H%M%S%fZ.gpg").replace(tzinfo=UTC)
    require(timedelta() <= now - stamp < timedelta(days=7), "age")
    if spec.get("upgrade_since"):
        require(stamp >= datetime.fromisoformat(spec["upgrade_since"]), "upgrade")
    archive = folder / name
    sums = archive.with_suffix(".sha256")
    require(not archive.is_symlink() and not sums.is_symlink() and archive.stat().st_size, "file")
    digest = checksum(archive)
    return digest == item["sha256"] and sums.read_text() == digest + "  " + name + "\n"


def backup(spec):
    folder = STATE / "offhost"
    require(
        output("findmnt", "-M", str(folder), "-no", "FSTYPE", timeout=5)
        in ("nfs", "nfs4", "cifs", "fuse.sshfs"),
        "offhost",
    )
    from scripts.backup import verified

    return recent(folder, spec, datetime.now(UTC)) and verified(
        folder / spec["backup"]["name"], STATE / "verified"
    )


def inspect_images(release, env, project):
    # Only a local Unix socket is permitted, even when DOCKER_HOST points elsewhere.
    require(
        not os.getenv("DOCKER_CONTEXT")
        and os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock").startswith("unix://"),
        "local",
    )
    expected = release_images(release)
    if project:
        require(
            re.fullmatch("s33[a-f0-9]{10}", project)
            and release["version"] == "staging"
            and os.getenv("RADAR_STAGING_TEST") == "1"
            and release["sha"] == os.environ["GITHUB_SHA"],
            "CI only",
        )
        expected = {"app": "ai-radar:ci", "proxy": "ai-radar-proxy:ci"}
    else:
        require(output("git", "rev-parse", "HEAD") == release["sha"], "checkout")
    for service, image in expected.items():
        cid = output(
            "docker",
            "ps",
            "-q",
            "--filter",
            "label=com.docker.compose.project=" + (project or "ai-radar"),
            "--filter",
            "label=com.docker.compose.service=" + service,
            timeout=10,
        )
        require(re.fullmatch("[0-9a-f]{12,64}", cid), "unique service")
        (container,) = json.loads(output("docker", "inspect", cid, timeout=10))
        runtime_image(container, image, release["sha"])
        require(
            output("docker", "image", "inspect", "--format", "{{.Architecture}}", image, timeout=10)
            == ARCH,
            "arch",
        )
        if project:
            require(container["Image"] == release["local_images"][service], "image")
        if service == "app":
            actual = dict(v.split("=", 1) for v in container["Config"]["Env"])
            require(all(actual.get(k) == v for k, v in env.items()), "configuration drift")
            require(
                any(
                    m["Destination"] == "/var/lib/ai-radar"
                    and m["RW"]
                    and m["Type"] == "volume"
                    and m["Name"] == (project or "ai-radar") + "_app_data"
                    for m in container["Mounts"]
                ),
                "volume",
            )
            app = cid
    return app


def collect(cid, spec, online):
    proc = subprocess.run(
        ["docker", "exec", "-i", cid, "python", "-B", "-m", "scripts.production_storage"],
        input=json.dumps(dict(spec=spec, online=online)),
        text=True,
        capture_output=True,
        check=True,
        timeout=75,
    )
    checks = json.loads(proc.stdout)
    required = {
        "runtime_version",
        "database",
        "identity",
        "sqlite_integrity",
        "sqlite_schema",
        "publication",
        "storage_paths",
        "disk_space",
        "bm25",
        "scheduler_state",
        "qdrant",
    }
    names = {c["id"] for c in checks}
    require(
        required <= names <= required | {"disk_reserve"} and len(names) == len(checks), "missing"
    )
    for check in checks:
        require(
            set(check) == {"id", "status", "critical", "detail", "duration_ms"}
            and check["detail"] in {"ok", "check_failed", "schedule_off", "offline", "low_space"}
            and type(check["critical"]) is bool
            and type(check["duration_ms"]) is int,
            "unexpected report",
        )
        allowed = {"pass", "fail"}
        if check["id"] in {"scheduler_state", "bm25", "disk_reserve"}:
            allowed.add("warning")
        if check["id"] == "scheduler_state":
            allowed.add("disabled")
        if check["id"] == "qdrant" and not online:
            allowed.add("skipped")
        require(check["status"] in allowed, "unexpected status")
    return checks


def ready(path, origin):
    with client(path, origin) as c:
        return body(c.get(API + "/ready")) == {"status": "ready"}


def run(args, report):
    plan = report.check("env_required", lambda: load_plan(args.manifest, args.base_url))
    if not plan:
        report.record("runtime", "skipped", "invalid_configuration")
        return
    release, spec, env = plan
    report.data.update(expected_version=spec["version"], observed_version=VERSION)
    report.check(
        "app_version",
        lambda: (
            VERSION
            == spec["version"]
            == json.loads((Path(__file__).resolve().parents[1] / "web/package.json").read_text())[
                "version"
            ]
        ),
    )
    for key in ("no_default_secrets", "web_security", "log_format", "metrics_enabled"):
        report.record(key, "pass", "validated_by_deployment_policy")
    report.record("mail", "disabled", "delivery_off", False)
    if args.first_install and not spec.get("backup") and not spec.get("upgrade_since"):
        report.record("backup_recent", "not_applicable", "initial_install", False)
    else:
        report.check("backup_recent", lambda: backup(spec))
    cid = report.check(
        "runtime_images", lambda: inspect_images(release, env, args.rehearsal_project)
    )
    if cid:
        checks = report.check("storage", lambda: collect(cid, spec, args.online))
        if checks:
            report.data["checks"].extend(checks)
    if args.online:
        report.check("ready", lambda: ready(args.manifest, args.base_url), limit=10000)
    else:
        report.record("ready", "skipped", "offline", False)


def main():
    parser = arguments()
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--first-install", action="store_true")
    parser.add_argument("--rehearsal-project")
    args = parser.parse_args()
    if args.online != bool(args.base_url):
        parser.error("online requires origin")
    report = Report(
        "rehearsal" if args.rehearsal_project else "online" if args.online else "offline",
        args.strict,
    )
    run(args, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
