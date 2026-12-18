"""Launch with python -m scripts.mcp_server."""

import logging
import sys

from app.mcp.config import MCPConfig, MCPEnabled


def main() -> int:
    try:
        if not MCPEnabled().enabled:
            print("MCP disabled", file=sys.stderr)
            return 0
        config = MCPConfig()
        config.validate_boundary()
    except Exception:
        print("invalid_mcp_configuration", file=sys.stderr)
        return 2

    # Keep SDK diagnostics (including malformed requests) out of logs and protocol output.
    logging.disable(logging.CRITICAL)
    from app.mcp.readonly import RepositoryUnavailable, open_readonly_repository
    from app.mcp.server import authenticated_http, create_mcp_server

    try:
        with open_readonly_repository(config) as dependencies:
            server = create_mcp_server(*dependencies, config)
            if config.transport == "stdio":
                server.run(transport="stdio")
            else:
                import uvicorn

                guarded = authenticated_http(server, config)
                uvicorn.run(
                    guarded,
                    host=config.host,
                    port=config.port,
                    proxy_headers=False,
                    access_log=False,
                    log_config=None,
                )
    except RepositoryUnavailable:
        print("repository_unavailable", file=sys.stderr)
        return 1
    except Exception:
        print("mcp_unavailable", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
