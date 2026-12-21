"""Stream aggregate host samples without authenticating users or generating workload."""

import json
import re
import time
from datetime import UTC, datetime

from scripts.production_check import inspect_images
from scripts.production_report import arguments, client, load_plan
from scripts.validate_deployment import ARCH, output, require
from scripts.verify_deployment import API, body


def stats():
    ids = {}
    for service in ("app", "proxy", "qdrant"):
        cid = output(
            "docker",
            "ps",
            "-q",
            "--filter",
            "label=com.docker.compose.project=ai-radar",
            "--filter",
            "label=com.docker.compose.service=" + service,
            timeout=4,
        )
        require(re.fullmatch("[a-f0-9]{12,64}", cid), "service")
        ids[service] = cid
    raw = output(
        "docker", "stats", "--no-stream", "--format", "{{json .}}", *ids.values(), timeout=15
    )
    rows = [json.loads(line) for line in raw.splitlines()]
    samples = {}
    for service, cid in ids.items():
        row = next(r for r in rows if r["ID"] and cid.startswith(r["ID"]))
        cpu = float(row["CPUPerc"].rstrip("%"))
        memory = row["MemUsage"].split("/")[0].strip()
        traffic = row["NetIO"]
        require(
            re.fullmatch(r"[\d.]+[a-zA-Z]+", memory)
            and re.fullmatch(r"[\d.]+[a-zA-Z]+ / [\d.]+[a-zA-Z]+", traffic),
            "stats",
        )
        started = output("docker", "inspect", "--format", "{{.State.StartedAt}}", cid, timeout=4)
        samples[service] = dict(
            cpu_pct=cpu,
            memory=memory,
            network=traffic,
            started=datetime.fromisoformat(started).isoformat(),
        )
    return samples


def volumes():
    result = {}
    for service, path in (("app", "/var/lib/ai-radar"), ("qdrant", "/qdrant/storage")):
        cid = output(
            "docker",
            "ps",
            "-q",
            "--filter",
            "label=com.docker.compose.project=ai-radar",
            "--filter",
            "label=com.docker.compose.service=" + service,
            timeout=4,
        )
        require(re.fullmatch("[a-f0-9]{12,64}", cid), "volume")
        result[service] = int(
            output("docker", "exec", cid, "du", "-sk", path, timeout=60).split()[0]
        )
    return result


def monitor(minutes, manifest, origin):
    release, _, env = load_plan(manifest, origin)
    start = time.monotonic()
    errors = 0
    with client(manifest, origin) as c:
        for i in range(minutes + 1):
            target = start + i * 60
            if target > time.monotonic():
                time.sleep(target - time.monotonic())
            row = dict(utc=datetime.now(UTC).isoformat(), minute=i, sha=release["sha"], arch=ARCH)
            try:
                require(time.monotonic() - target < 60, "missed sample")
                inspect_images(release, env, None)
                row["services"] = stats()
                if i in (0, minutes):
                    row["volumes_kib"] = volumes()
                for endpoint, expected in (("health", "ok"), ("ready", "ready")):
                    t = time.monotonic()
                    response = c.get(API + "/" + endpoint)
                    row[endpoint + "_ms"] = round(1000 * (time.monotonic() - t))
                    row[endpoint + "_code"] = response.status_code
                    require(body(response) == {"status": expected}, "unhealthy")
                row["ok"] = True
            except Exception:
                row["ok"] = False
                errors += 1
            print(json.dumps(row, allow_nan=False), flush=True)
    return int(errors > 0)


def main():
    parser = arguments()
    parser.add_argument("--hours", type=int, default=0, choices=range(0, 25))
    args = parser.parse_args()
    if not args.base_url:
        parser.error("missing origin")
    try:
        return monitor(args.hours * 60, args.manifest, args.base_url)
    except Exception:
        print('{"ok":false,"reason":"observation_unavailable"}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
