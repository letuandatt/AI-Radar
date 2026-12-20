"""Small, deterministic native workloads for the isolated Compose rehearsal."""

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx

from scripts.verify_deployment import API, login

BATCH = """
import json,os,sqlite3,time
from app.core.logger import initialize_logging
from app.core.run_metrics import RunMetrics
from app.storage.search.bm25_index import BM25Index,BM25Document
initialize_logging()
with sqlite3.connect("file:"+os.environ["SQLITE_PATH"]+"?mode=ro",uri=True) as db:
    rows=db.execute("SELECT title,content_text FROM knowledge_objects").fetchall()
assert len(rows)==2
job=RunMetrics.start("analysis")
with job.context():
    batch=[BM25Document(str(i)," ".join(rows[i%2]),str(i)) for i in range(600)]
    rounds=0
    end=time.monotonic()+4
    while time.monotonic()<end:
        index=BM25Index()
        assert index.build(batch)==600
        assert index.search("container")
        rounds+=1
    job.set(status="success",articles_selected=len(batch))
    job.finish()
    job.save_jsonl(__import__("pathlib").Path("/tmp/fixture.jsonl"))
    print(json.dumps({"rounds":rounds,"items":len(batch),"seconds":job.duration_seconds}))
"""


def sample(dc, phase):
    result = {}
    for service in ("app", "proxy", "qdrant"):
        cid = dc("ps", "-q", service).stdout.decode().strip()
        result[service] = cid
    stats = subprocess.check_output(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}", *result.values()],
        text=True,
        timeout=20,
    )
    rows = [json.loads(line) for line in stats.splitlines()]
    safe = {}
    for name, cid in result.items():
        row = next(r for r in rows if cid.startswith(r["ID"]) or cid.startswith(r["Container"]))
        safe[name] = [row["CPUPerc"], row["MemUsage"].split("/")[0].strip(), row["NetIO"]]
    print("S34 sample", phase, datetime.now(UTC).isoformat(), json.dumps(safe))


def throttling(dc):
    readings = {}
    for name in ("app", "proxy", "qdrant"):
        proc = dc("exec", "-T", name, "cat", "/sys/fs/cgroup/cpu.stat", ok=False)
        values = dict(
            row.split() for row in proc.stdout.decode().splitlines() if len(row.split()) == 2
        )
        readings[name] = (
            [int(values["nr_throttled"]), int(values["throttled_usec"])]
            if proc.returncode == 0 and {"nr_throttled", "throttled_usec"} <= values.keys()
            else None
        )
    return readings


def volume(dc):
    result = {}
    for service, path in (("app", "/var/lib/ai-radar"), ("qdrant", "/qdrant/storage")):
        proc = dc("exec", "-T", service, "du", "-sk", path, ok=False)
        result[service] = int(proc.stdout.split()[0]) if proc.returncode == 0 else None
    return result


def exercise(dc, origin, ca):
    def client():
        return httpx.Client(
            base_url=origin,
            verify=ca,
            trust_env=False,
            timeout=25,
            headers={"Origin": origin, "X-Request-ID": "S34_SECRET"},
        )

    def ask():
        with client() as user:
            login(user, "user")
            quota = API + "/me/quota"
            before = user.get(quota).json()["used"]
            start = time.monotonic()
            reply = user.post(
                API + "/chat/query",
                json={"query": "container S34_SECRET"},
                headers={"Accept": "text/event-stream"},
            )
            latency = round(1000 * (time.monotonic() - start))
            if reply.status_code != 200 or "event: done" not in reply.text:
                raise AssertionError("controlled stream did not complete")
            assert user.get(quota).json()["used"] - before == 1
            assert user.post(API + "/auth/logout", json={}).status_code == 204
            return latency

    started = datetime.now(UTC).isoformat()
    initial_cpu = throttling(dc)
    before = volume(dc)
    sample(dc, "idle")
    with ThreadPoolExecutor(max_workers=1) as pool:
        batch = pool.submit(dc, "exec", "-T", "app", "python", "-", data=BATCH.encode())
        time.sleep(1)
        sample(dc, "batch")
        info = json.loads(batch.result().stdout)
        print("S34 batch", info)
        chat = pool.submit(ask)
        time.sleep(0.6)
        sample(dc, "chat")
        latency = chat.result()
    with client() as admin:
        login(admin, "admin")
        response = admin.get(API + "/metrics")
        assert len(response.headers["X-Request-ID"]) == 32
        data = response.json()["counters"]
        tokens = data["llm_tokens_total"]
        calls = sum(data["llm_requests_total"].values())
        assert (
            calls >= 1
            and tokens["direction=in"] == 32 * calls
            and tokens["direction=out"] == 8 * calls
        )
        assert admin.post(API + "/auth/logout", json={}).status_code == 204
    final_cpu = throttling(dc)
    cpu_delta = {
        name: [b - a for a, b in zip(first, final_cpu[name], strict=True)]
        if first and final_cpu[name]
        else None
        for name, first in initial_cpu.items()
    }
    print(
        "S34 controlled",
        json.dumps(
            dict(
                started=started,
                ended=datetime.now(UTC).isoformat(),
                before_kib=before,
                after_kib=volume(dc),
                chat_ms=latency,
                throttled_count_usec=cpu_delta,
                quota_used=1,
                fixture_tokens=tokens,
                calls=calls,
                rate_limits=sum(data.get("rate_limit_total", {}).values()),
            )
        ),
    )
