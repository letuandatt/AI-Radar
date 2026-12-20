"""Safe, shared release checks. Never serialize provider payloads or exceptions."""

import argparse
import json
import os
import re
import ssl
import time
from pathlib import Path
from uuid import UUID

import httpx

from scripts.validate_deployment import VERSION, private_env, release_images, require


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"ok":false,"reason":"invalid arguments"}\n')


class Report:
    def __init__(self, mode, strict=False):
        self.strict = strict
        self.data = dict(mode=mode, expected_version=None, observed_version=None, checks=[])

    def record(self, key, status, detail, critical=True, ms=0, **numbers):
        self.data["checks"].append(
            dict(id=key, status=status, detail=detail, critical=critical, duration_ms=ms, **numbers)
        )

    def check(self, key, test, *, critical=True, limit=None):
        start = time.monotonic()
        try:
            result = test()
            require(result is not False, "failed")
        except Exception:
            self.record(
                key,
                "fail" if critical else "warning",
                "check_failed",
                critical,
                round(1000 * (time.monotonic() - start)),
            )
            return None
        ms = round(1000 * (time.monotonic() - start))
        slow = limit is not None and ms >= limit
        self.record(key, "warning" if slow else "pass", "slow" if slow else "ok", critical, ms)
        return result

    def finish(self):
        checks = self.data["checks"]
        self.data["ok"] = bool(checks) and all(
            c["status"] in ("pass", "disabled", "not_applicable")
            or (c["status"] == "warning" and not self.strict)
            or (c["status"] == "skipped" and not c["critical"])
            for c in checks
        )
        print(json.dumps(self.data, allow_nan=False))
        return int(not self.data["ok"])


def load_plan(path, origin=None):
    # Samples are operational metadata supplied by the owner, never API responses.
    plan = path.with_name("verification.json")
    for f in (path, plan):
        require(
            f.is_file()
            and not f.is_symlink()
            and f.stat().st_uid == os.geteuid()
            and not f.stat().st_mode & 0o022,
            "manifest permissions",
        )
    release = json.loads(path.read_text())
    release_images(release)
    spec = json.loads(plan.read_text())
    require(spec["sha"] == release["sha"] and re.fullmatch(VERSION, spec["version"]), "revision")
    require(release["version"] in ("staging", spec["version"]), "version")
    for k in ("public_id", "internal_id"):
        require(str(UUID(spec[k])) == spec[k], "sample")
    require(
        spec["public_id"] != spec["internal_id"]
        and type(spec["points"]) is int
        and spec["points"] >= 2,
        "samples",
    )
    require(
        type(spec["reserve_bytes"]) is int
        and spec["reserve_bytes"] > 0
        and type(spec.get("warn_bytes", 1)) is int
        and spec.get("warn_bytes", 1) > 0,
        "reserve",
    )
    env = private_env(path.parent.parent / ".env.production")
    if origin is not None:
        require(origin == env["WEB_PUBLIC_ORIGIN"], "origin")
    return release, spec, env


def client(path, origin):
    ca = path.parent / "web-ca.crt"
    return httpx.Client(
        base_url=origin,
        verify=ssl.create_default_context(cafile=str(ca) if ca.exists() else None),
        trust_env=False,
        follow_redirects=False,
        headers={"Origin": origin},
        timeout=15,
    )


def arguments():
    p = Parser()
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--base-url")
    for flag in ("strict", "json"):
        p.add_argument("--" + flag, action="store_true")
    return p
