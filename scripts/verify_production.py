"""Read-only HTTPS smoke by default. Explicit synthetic staging traffic is bounded."""

import asyncio
import os
import re
import time
from contextlib import contextmanager
from datetime import date

import httpx

from app.version import VERSION
from scripts.production_report import Report, arguments, client, load_plan
from scripts.validate_deployment import require
from scripts.verify_deployment import API, body, login


def probe(c, report, name, wanted, retry):
    started = time.monotonic()
    initial = None
    for index in range(3 if retry else 1):
        code = 0
        try:
            response = c.get(API + "/" + name)
            code = response.status_code
            if code not in (502, 503, 504):
                valid = body(response) == {"status": wanted}
                break
        except httpx.TransportError:
            pass
        except (TypeError, ValueError):
            valid = False
            break
        valid = False
        if initial is None:
            initial = code
        if not retry or index == 2:
            break
        time.sleep(1)
    ms = round(1000 * (time.monotonic() - started))
    slow = ms >= (1000 if name == "health" else 10000)
    status = "fail" if not valid else "warning" if slow else "pass"
    report.record(
        name,
        status,
        "unexpected_response" if not valid else "slow" if slow else "ok",
        ms=ms,
        attempts=index + 1,
        first_status=code if initial is None else initial,
        final_status=code,
    )
    return valid


def assets(c):
    home = c.get("/")
    require(
        home.status_code == 200 and home.headers["content-type"].startswith("text/html"), "page"
    )
    asset = re.search(r'src="(/assets/[\w.-]+\.js)"', home.text)
    require(asset, "asset")
    js = c.get(asset[1])
    return (
        js.status_code == 200
        and "javascript" in js.headers["content-type"]
        and bool(js.content)
        and not js.content.lstrip().startswith(b"<")
    )


def article(c, uid):
    from app.services.repository.browse_models import BrowseDetail

    return BrowseDetail.model_validate(body(c.get(API + "/knowledge/" + uid))).id == uid


def public(c, report, spec, retry):
    first = report.check("assets", lambda: assets(c))
    health = probe(c, report, "health", "ok", retry)
    ready = probe(c, report, "ready", "ready", retry)
    item = report.check("public_item", lambda: article(c, spec["public_id"]))
    return bool(first and health and ready and item)


def search(c, spec, method):
    res = body(
        c.post(API + "/retrieval/search", json=dict(query=spec["query"], method=method, top_k=1))
    )
    require(
        res["method"] == method
        and len(res["results"]) == 1
        and res["results"][0]["knowledge_id"] == spec["public_id"],
        "rank",
    )
    return True


def restricted(c, spec, expected):
    for path in ("/metrics", "/admin/readiness", "/notifications?limit=1", "/statistics"):
        require(c.get(API + path).status_code == expected, "access")
    require(c.get(API + "/knowledge/" + spec["internal_id"]).status_code == 404, "scope")


def guest(c, spec, report):
    session = body(c.get(API + "/auth/session"))
    require(session["viewer"] is None, "session")
    c.headers["X-CSRF-Token"] = session["csrf_token"]
    restricted(c, spec, 401)
    day = date.fromisoformat(spec["private_digest"]).isoformat()
    require(c.get(API + "/digest", params={"date": day}).status_code == 404, "digest")
    require(
        c.post(
            API + "/retrieval/search", json=dict(query=spec["query"], method="hybrid", top_k=1)
        ).status_code
        == 403,
        "hybrid",
    )
    return report.check("keyword", lambda: search(c, spec, "keyword"), limit=2000) is True


@contextmanager
def session(factory, account):
    with factory() as c:
        try:
            login(c, "admin" if account == "admin" else "user", account=account)
            yield c
        finally:
            if any(k.name == "__Host-ai_radar" for k in c.cookies.jar):
                require(c.post(API + "/auth/logout", json={}).status_code == 204, "logout")


def chat(c, spec):
    from app.services.qa.models import ChatResponse

    quota = API + "/me/quota"
    start = body(c.get(quota))
    require(start["used"] < start["limit"], "quota")
    data = body(
        c.post(
            API + "/chat/query",
            json={"query": spec["query"]},
            headers={"Accept": "application/json"},
            timeout=45,
        )
    )
    require(type(data["grounded"]) is bool, "grounding")
    parsed = ChatResponse.model_validate(data)
    require(
        all(x.knowledge_id == spec["public_id"] for x in parsed.citations)
        and (not parsed.grounded or parsed.citations),
        "scope",
    )
    return body(c.get(quota))["used"] == start["used"] + 1


def users(factory, spec, report, ask):
    require(
        os.environ["RADAR_TEST_USER_EMAIL"].strip().casefold()
        != os.environ["RADAR_TEST_USER_B_EMAIL"].strip().casefold(),
        "distinct accounts",
    )
    for name, expected in (("user", "useful"), ("user_b", None)):
        with session(factory, name) as c:
            restricted(c, spec, 403)
            rating = body(c.get(API + "/knowledge/" + spec["public_id"] + "/feedback"))["rating"]
            require(rating == expected, "scope")
            require(
                report.check(name + "_hybrid", lambda: search(c, spec, "hybrid"), limit=2000),
                "rank",
            )
            if ask and name == "user":
                require(report.check("chat", lambda: chat(c, spec), limit=30000), "chat")
    return True


def admin(factory, spec):
    from pydantic import TypeAdapter

    from app.api.v1.models import LLMStatus
    from app.api.v1.notifications import NotificationDeliveryView
    from app.api.v1.ops import MetricsView
    from app.services.ops.health import ReadinessReport
    from app.services.repository.query_models import RepositoryStatistics, SourceHealth

    with session(factory, "admin") as c:
        require(article(c, spec["internal_id"]), "internal")
        for path, model in (
            ("/statistics", RepositoryStatistics),
            ("/source-health", list[SourceHealth]),
            ("/llm/status", LLMStatus),
            ("/notifications?limit=1", list[NotificationDeliveryView]),
            ("/metrics", MetricsView),
            ("/admin/readiness", ReadinessReport),
        ):
            r = c.get(API + path)
            require(
                r.status_code == 200
                and r.headers["content-type"].split(";")[0] == "application/json",
                "contract",
            )
            view = TypeAdapter(model).validate_json(r.content)
            if path == "/statistics":
                require(view.total_items > 0, "empty")
            if path == "/metrics":
                require(
                    "no-store" in r.headers["cache-control"]
                    and view.counters["http_requests_total"]
                    and view.gauges["repository_items"][""] > 0,
                    "metrics",
                )
            if path == "/admin/readiness":
                require(
                    view.status == "ready"
                    and view.fresh
                    and r.json()["version"] == spec["version"]
                    and {"sqlite", "identity", "qdrant", "storage", "bm25"}
                    <= {x.name for x in view.checks if x.healthy},
                    "ready",
                )
    return True


async def mcp(spec):
    from mcp import ClientSession
    from mcp.shared.memory import create_connected_server_and_client_session

    from app.mcp.config import MCPConfig, RepositoryConfig
    from app.mcp.readonly import open_readonly_repository
    from app.mcp.server import create_mcp_server

    config = MCPConfig(_env_file=None)
    config.validate_boundary()
    require(config.enabled and not config.allow_remote_embedding, "local only")
    with open_readonly_repository(config, RepositoryConfig(_env_file=None)) as deps:
        server = create_mcp_server(*deps, config)
        async with (
            asyncio.timeout(45),
            create_connected_server_and_client_session(server._mcp_server) as connection,
        ):
            require(isinstance(connection, ClientSession), "session")
            for tool, params in (
                ("list_recent_items", {"limit": 1}),
                ("get_knowledge_item", {"item_id": spec["public_id"]}),
                ("search_knowledge", {"query": spec["query"], "top_k": 1}),
            ):
                reply = await connection.call_tool(tool, params)
                data = reply.structuredContent
                require(not reply.isError and data and "error" not in data, "tool")
                if tool == "search_knowledge":
                    require(data["results"][0]["knowledge_id"] == spec["public_id"], "search")
                elif tool == "get_knowledge_item":
                    require(data["item"]["id"] == spec["public_id"], "article")
                else:
                    require(data["items"] and data["items"][0]["id"] != spec["internal_id"], "list")
    return True


def permitted(args, release, spec):
    return (
        release["version"] == "staging"
        and os.environ.get("RADAR_STAGING_ORIGIN") == args.base_url
        and spec.get("synthetic") is True
        and 0 < len(spec["query"].strip()) <= 1000
        and (not args.chat or spec.get("allow_one_chat") is True)
    )


def run(args, report):
    plan = report.check("manifest", lambda: load_plan(args.manifest, args.base_url))
    if not plan:
        return
    release, spec, _ = plan
    report.data.update(expected_version=spec["version"], observed_version=VERSION)
    if not report.check("version", lambda: spec["version"] == VERSION):
        return
    if args.synthetic and not report.check("staging", lambda: permitted(args, release, spec)):
        return

    def factory():
        return client(args.manifest, args.base_url)

    with factory() as c:
        if not public(c, report, spec, args.after_deploy) or not args.synthetic:
            return
    with factory() as c:
        if not report.check("guest", lambda: guest(c, spec, report)):
            return
    report.check("users", lambda: users(factory, spec, report, args.chat))
    report.check("admin", lambda: admin(factory, spec))
    if args.mcp:
        report.check("mcp", lambda: asyncio.run(mcp(spec)))
    return True


def main():
    p = arguments()
    for flag in ("synthetic", "chat", "mcp", "after-deploy"):
        p.add_argument("--" + flag, action="store_true")
    args = p.parse_args()
    if not args.base_url or ((args.chat or args.mcp) and not args.synthetic):
        p.error("origin or synthetic required")
    report = Report("synthetic" if args.synthetic else "public", args.strict)
    try:
        run(args, report)
    except Exception:
        report.record("transport", "fail", "client_unavailable")
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
