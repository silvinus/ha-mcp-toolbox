"""Checks that the sensors come back after the MQTT connection is cut without a goodbye.

Usage: uv run --no-project --with amqtt --with paho-mqtt==2.1.0 python dev/test_publisher.py [publisher.py]
Runs a local broker, and a TCP relay in front of it that drops the publisher's connection.
"""

import asyncio
import importlib.util
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt
from amqtt.broker import Broker

BROKER, RELAY = 18830, 18831
SOURCE = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent.parent / "mcp_toolbox" / "publisher.py"


async def wait_for(check, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        await asyncio.sleep(0.1)
    return False


async def main() -> int:
    spec = importlib.util.spec_from_file_location("publisher", SOURCE)
    publisher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(publisher)

    broker = Broker({"listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{BROKER}"}},
                     "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}})
    await broker.start()
    writers = []

    async def relay(reader, writer):
        up_reader, up_writer = await asyncio.open_connection("127.0.0.1", BROKER)
        writers.extend((writer, up_writer))

        async def pump(source, target):
            try:
                while data := await source.read(4096):
                    target.write(data)
                    await target.drain()
            except OSError:
                pass

        await asyncio.gather(pump(reader, up_writer), pump(up_reader, writer))

    server = await asyncio.start_server(relay, "127.0.0.1", RELAY)

    seen = []
    watcher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="watcher")
    watcher.on_connect = lambda c, *_: c.subscribe(f"{publisher.PREFIX}/status")
    watcher.on_message = lambda _c, _u, m: seen.append(m.payload.decode())
    await asyncio.to_thread(watcher.connect, "127.0.0.1", BROKER)
    watcher.loop_start()
    await asyncio.sleep(1)

    client = await asyncio.to_thread(publisher._connect, {"host": "127.0.0.1", "port": RELAY})
    first = await wait_for(lambda: "online" in seen, 5)
    print("online at start:", first)

    for writer in writers:
        writer.transport.abort()
    offline = await wait_for(lambda: "offline" in seen, 10)
    print("offline after the cut:", offline)
    back = offline and await wait_for(lambda: "online" in seen[seen.index("offline"):], 15)
    print("online again:", back, seen)

    client.loop_stop()
    watcher.loop_stop()
    server.close()
    return 0 if first and offline and back else 1


sys.exit(asyncio.run(main()))
