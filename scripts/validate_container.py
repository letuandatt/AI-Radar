"""Build, inspect and exercise the local S32 images without production credentials."""

import argparse
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVISION = "org.opencontainers.image.revision"
IMPORT_CHECK = """
from pathlib import Path
import app.main, app.api.factory, app.storage.knowledge.identity_store
for name in ('web/dist/index.html', 'web/dist/theme-init.js',
             'app/templates/email/digest.html.jinja2'):
    assert Path(name).is_file()
assert not Path('app/storage/knowledge/knowledge.db').exists()
"""


def run(*args, env=None, timeout=120):
    """Never relay raw command output to a JSON report."""
    return subprocess.run(
        args, check=True, capture_output=True, text=True, env=env, cwd=ROOT, timeout=timeout
    ).stdout.strip()


def validate(args):
    """Bind all checks, including browser smoke, to the requested local image tags."""
    checks = []
    report = {
        "ok": False,
        "image": args.image,
        "proxy": args.proxy_image,
        "sha": None,
        "platform": args.platform,
        "execution": args.execution,
        "size_bytes": None,
        "checks": checks,
    }
    step = "revision"
    try:
        sha = run("git", "rev-parse", "HEAD")
        report["sha"] = sha
        step = "compose_config"
        run("docker", "compose", "config", "-q")
        checks.append({"name": step, "status": "pass"})
        for target, tag in (("runtime", args.image), ("proxy", args.proxy_image)):
            if not args.skip_build:
                step = "build_" + target
                run(
                    "docker",
                    "buildx",
                    "build",
                    "--load",
                    "--platform",
                    args.platform,
                    "--target",
                    target,
                    "--label",
                    f"{REVISION}={sha}",
                    "-t",
                    tag,
                    ".",
                    timeout=1200,
                )
                checks.append({"name": step, "status": "pass"})
            step = "inspect_" + target
            meta = json.loads(run("docker", "image", "inspect", tag))[0]
            cfg = meta["Config"]
            if (
                cfg["User"] != "10001:10001"
                or (cfg.get("Labels") or {}).get(REVISION) != sha
                or meta["Os"] + "/" + meta["Architecture"] != args.platform
            ):
                raise ValueError("Image mismatch")
            if target == "runtime":
                if cfg["Entrypoint"] != ["/entrypoint.sh"] or cfg["Cmd"] != ["web"]:
                    raise ValueError("Unexpected entrypoint")
                report["size_bytes"] = meta["Size"]
            checks.append({"name": step, "status": "pass", "id": meta["Id"]})
        step = "import_and_assets"
        run(
            "docker",
            "run",
            "--rm",
            "--network=none",
            "--read-only",
            "--entrypoint",
            "python",
            args.image,
            "-c",
            IMPORT_CHECK,
        )
        checks.append({"name": step, "status": "pass"})
        step = "container_smoke"
        env = {**os.environ, "RADAR_TEST_IMAGE": args.image, "RADAR_TEST_PROXY": args.proxy_image}
        results = run(
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-s",
            "tests/deployment/test_image_metadata.py",
            "tests/deployment/test_container_smoke.py",
            "-m",
            "integration",
            env=env,
            timeout=800,
        )
        for line in results.splitlines():
            if "RADAR_SAMPLE " in line:
                report["sample"] = json.loads(line.partition("RADAR_SAMPLE ")[2])
        if not report.get("sample") or "RADAR_UPGRADE_OK" not in results:
            raise ValueError("Missing either the upgrade or the stack smoke evidence")
        checks.append({"name": step, "status": "pass"})
        report["ok"] = True
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
    ) as exc:
        checks.append({"name": step, "status": "fail", "reason": type(exc).__name__})
    return report


def main(argv=None):
    """Exit 0 for a verified build, 1 for failure, 2 for invalid input."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="ai-radar:ci")
    parser.add_argument("--proxy-image", default="ai-radar-proxy:ci")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--json", action="store_true")
    native = "linux/arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "linux/amd64"
    parser.add_argument("--platform", choices=("linux/amd64", "linux/arm64"), default=native)
    parser.add_argument("--execution", choices=("native", "emulated"), default="native")
    args = parser.parse_args(argv)
    if args.image == args.proxy_image or not all(
        x and not x.startswith("-") for x in (args.image, args.proxy_image)
    ):
        parser.error("two distinct image references required")
    if args.platform != native and args.execution == "native":
        parser.error("cross-architecture checks require --execution emulated")
    report = validate(args)
    print(json.dumps(report, indent=None if args.json else 2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
