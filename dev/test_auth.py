"""Checks who needs a token: starts the server on this machine, then knocks on both ports.

Both ports are called from 127.0.0.1, set as a trusted network: same address on both sides, as on
the Pi where Tailscale clients and Home Assistant share one.

    .venv/Scripts/python.exe dev/test_auth.py [path/to/server.py]
"""

import asyncio
import json
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamablehttp_client

APP = pathlib.Path(__file__).resolve().parent.parent / "mcp_toolbox"
SERVER = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else APP / "server.py").resolve()
INTERNAL, PUBLISHED = 18765, 18766
TOKEN = secrets.token_urlsafe(24)
INIT = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {},
    "clientInfo": {"name": "test", "version": "0"}}}).encode()
# Runs the real server, but listening on this machine only (no firewall prompt).
LAUNCH = """
import runpy, socket, sys
bind = socket.socket.bind
socket.socket.bind = lambda s, a: bind(s, ("127.0.0.1", a[1]) if a[0] == "0.0.0.0" else a)
sys.path.insert(0, sys.argv[2])
runpy.run_path(sys.argv[1], run_name="__main__")
"""
failures = 0


def check(label: str, got, expected) -> None:
    global failures
    failures += got != expected
    print("ok  " if got == expected else "FAIL", label, "->", got)


def status(port: int, path: str, headers: dict | None = None) -> int | str:
    post = not path.endswith("/sse")
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=INIT if post else None,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError as error:
        return type(error).__name__


async def session(port: int, path: str, token: str | None) -> bool:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    client = sse_client if path.endswith("/sse") else streamablehttp_client
    async with client(f"http://127.0.0.1:{port}{path}", headers=headers) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            return len((await s.list_tools()).tools) > 0


def works(port: int, path: str, token: str | None) -> bool | str:
    try:
        return asyncio.run(asyncio.wait_for(session(port, path, token), 10))
    except BaseException as error:
        return type(error).__name__


def run(token: str) -> subprocess.Popen:
    folder = tempfile.mkdtemp()
    options = pathlib.Path(folder, "options.json")
    options.write_text(json.dumps({"token": token, "trusted_networks": ["127.0.0.0/8"]}))
    process = subprocess.Popen(
        [sys.executable, "-c", LAUNCH, str(SERVER), str(APP)],
        env={**os.environ, "OPTIONS_PATH": str(options), "SHARE_TOOLS": folder,
             "PORT": str(INTERNAL), "PUBLISHED_PORT": str(PUBLISHED)},
        stdout=open(pathlib.Path(folder, "server.log"), "w"), stderr=subprocess.STDOUT)
    for _ in range(60):
        if status(INTERNAL, "/mcp") == 200 or process.poll() is not None:
            break
        time.sleep(0.25)
    return process


process = run(TOKEN)
try:
    check("internal, no token, /ha/sse session (Home Assistant)", works(INTERNAL, "/ha/sse", None), True)
    check("internal, no token, /mcp session", works(INTERNAL, "/mcp", None), True)
    for path in ("/mcp", "/sse", "/ha/sse", "/messages/", "/ha/messages/"):
        check(f"published, no token, {path}", status(PUBLISHED, path), 401)
    for label, headers in {
        "wrong token": {"Authorization": "Bearer wrong"},
        "empty token": {"Authorization": "Bearer "},
        "forged Host": {"Host": f"0075c340-mcp-toolbox:{INTERNAL}"},
        "forged X-Forwarded-*": {"X-Forwarded-For": "172.30.32.1", "X-Forwarded-Port": str(INTERNAL)},
    }.items():
        check(f"published, {label}", status(PUBLISHED, "/mcp", headers), 401)
    for path in ("/mcp", "/sse", "/ha/sse"):
        check(f"published, right token, {path} session", works(PUBLISHED, path, TOKEN), True)
finally:
    process.kill()
    process.wait()

process = run("")
try:
    check("no token configured: published stays closed", status(PUBLISHED, "/mcp", {"Authorization": "Bearer "}), 401)
    check("no token configured: Home Assistant still in", works(INTERNAL, "/ha/sse", None), True)
finally:
    process.kill()
    process.wait()

print("FAILED:" if failures else "all good:", failures, "failure(s)")
sys.exit(bool(failures))
