"""Generic MCP server: loads tool plugins and serves them over Streamable HTTP and SSE.

A plugin is a .py file exposing ``register(mcp)`` and, optionally, ``sensors()`` (values
published to Home Assistant over MQTT, see publisher.py). Plugins are loaded from the built-in
``tools/`` folder and from ``/share/mcp-tools`` (editable on the Pi).

Two audiences:
- ``/mcp`` and ``/sse``: every tool (Claude, token required outside trusted networks);
- ``/ha/sse``: the same tools minus ``ha_exclude`` (Home Assistant's voice assistant, whose
  small local model gets slower with each extra tool).

Two ports, because behind Docker the Tailscale clients and Home Assistant arrive from the
same address, so the address alone cannot tell them apart:
- ``PORT`` (8765): not published by the app, only reachable from Home Assistant's internal
  network. ``trusted_networks`` applies here;
- ``PUBLISHED_PORT`` (8766, published as 8765 on the Pi): always needs the token.
"""

import hmac
import importlib.util
import ipaddress
import json
import logging
import os
import pathlib
import socket
import sys

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.routing import Mount

from publisher import start_publisher

OPTIONS_PATH = pathlib.Path(os.environ.get("OPTIONS_PATH", "/data/options.json"))
BUILTIN_TOOLS = pathlib.Path(__file__).parent / "tools"
SHARE_TOOLS = pathlib.Path(os.environ.get("SHARE_TOOLS", "/share/mcp-tools"))
PORT = int(os.environ.get("PORT", "8765"))
PUBLISHED_PORT = int(os.environ.get("PUBLISHED_PORT", "8766"))

options = json.loads(OPTIONS_PATH.read_text()) if OPTIONS_PATH.exists() else {}
logging.basicConfig(
    level=options.get("log_level", "info").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("mcp_toolbox")

# Plugin settings: "KEY=VALUE" entries from the app options become environment variables.
for entry in options.get("env", []):
    key, sep, value = entry.partition("=")
    if sep and key.strip():
        os.environ[key.strip()] = value.strip()

INSTRUCTIONS = "Outils maison de Sylvain, hébergés sur le Raspberry Pi."
mcp = FastMCP("toolbox", instructions=INSTRUCTIONS, host="0.0.0.0", port=PORT, stateless_http=True)
plugins: list = []


def load_plugins(folder: pathlib.Path) -> None:
    if not folder.is_dir():
        log.info("No plugin folder at %s", folder)
        return
    sys.path.insert(0, str(folder))  # lets plugins import shared "_helpers" from their folder
    for path in sorted(folder.glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"plugin_{path.stem}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.register(mcp)
            plugins.append(module)
            log.info("Loaded plugin %s", path)
        except Exception:  # a broken plugin must not take the server down
            log.exception("Failed to load plugin %s", path)


def build_ha_server(excluded: list[str]) -> FastMCP:
    """Same tools as the main server, minus the excluded ones."""
    ha = FastMCP("toolbox-ha", instructions=INSTRUCTIONS, host="0.0.0.0", stateless_http=True)
    for name, tool in mcp._tool_manager._tools.items():  # FastMCP 1.x internals (version pinned)
        if name not in excluded:
            ha._tool_manager._tools[name] = tool
    log.info("Voice assistant tools: %s", sorted(ha._tool_manager._tools))
    return ha


class AuthMiddleware:
    """Trusted networks pass on the internal port; everything else needs
    ``Authorization: Bearer <token>``."""

    def __init__(self, app, token: str, trusted: list[str], internal_port: int):
        self.app = app
        self.token = token
        self.internal_port = internal_port
        self.trusted = [ipaddress.ip_network(n, strict=False) for n in trusted]

    def _is_trusted(self, host: str | None) -> bool:
        if not host:
            return False
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False
        return any(ip in net for net in self.trusted)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        client = scope.get("client")
        server = scope.get("server")  # the socket's own address, not the Host header
        internal = bool(server) and server[1] == self.internal_port
        if internal and self._is_trusted(client[0] if client else None):
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode()
        if self.token and hmac.compare_digest(auth, f"Bearer {self.token}"):
            return await self.app(scope, receive, send)
        log.warning("Rejected request from %s to %s", client, scope.get("path"))
        await send({"type": "http.response.start", "status": 401,
                    "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"Unauthorized"})


def build_app():
    app = mcp.streamable_http_app()                  # /mcp (+ session manager lifespan)
    app.router.routes.extend(mcp.sse_app().routes)   # /sse and /messages/
    ha = build_ha_server(options.get("ha_exclude", []))
    app.router.routes.insert(0, Mount("/ha", app=ha.sse_app()))  # /ha/sse and /ha/messages/
    return AuthMiddleware(app, options.get("token", ""), options.get("trusted_networks", []), PORT)


def listen(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "posix":  # on Windows this option would let two servers share the port
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    return sock


if __name__ == "__main__":
    load_plugins(BUILTIN_TOOLS)
    load_plugins(SHARE_TOOLS)
    if not options.get("token"):
        log.warning("No token set: only Home Assistant's internal network can connect")
    start_publisher(plugins, interval_minutes=float(options.get("sensor_interval_minutes", 30)))
    config = uvicorn.Config(build_app(), log_level=options.get("log_level", "info"))
    log.info("Listening on %d (internal) and %d (published, token required)", PORT, PUBLISHED_PORT)
    # One server for both ports: the MCP session manager can only be started once.
    uvicorn.Server(config).run(sockets=[listen(PORT), listen(PUBLISHED_PORT)])
