"""Access to the photo folder of the NAS, through one SSH key limited to list, get and put."""
import asyncio
import base64
import os
import re
import time
from pathlib import Path

SSH = os.environ.get("SSH", "ssh")
OLD_SERVER = ["-o", "HostKeyAlgorithms=+ssh-rsa", "-o", "PubkeyAcceptedAlgorithms=+ssh-rsa"]


class NasError(Exception):
    pass


class Nas:
    def __init__(self, host, user, data, command=None):
        self.host, self.user, self.data = host, user, Path(data)
        self.key = self.data / "nas_key"
        self.command = command  # tests run the gate directly instead of ssh

    @property
    def configured(self):
        return bool(self.command or self.host)

    async def public_key(self):
        """RSA because the SSH server of the NAS is too old for anything newer."""
        if not self.key.exists():
            process = await asyncio.create_subprocess_exec(
                "ssh-keygen", "-q", "-t", "rsa", "-b", "3072", "-N", "", "-C", "phototheque-ha", "-f", str(self.key))
            if await process.wait():
                raise NasError("clé SSH impossible à créer")
        return self.key.with_suffix(".pub").read_text().strip()

    async def reachable(self):
        if self.command:
            return Path(self.command[-1]).is_dir()
        try:
            # The web port, not SSH: every SSH probe is written to a log, which would wake the disk.
            _, writer = await asyncio.wait_for(asyncio.open_connection(self.host, 80), 4)
            writer.close()
            return True
        except ConnectionRefusedError:
            return True
        except (OSError, asyncio.TimeoutError):
            return False

    async def _start(self, words, stdin=asyncio.subprocess.DEVNULL):
        request, env = " ".join(words), None
        if self.command:
            args, env = self.command, {**os.environ, "SSH_ORIGINAL_COMMAND": request}
        else:
            args = [SSH, "-i", str(self.key), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
                    "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3", "-o", "StrictHostKeyChecking=accept-new",
                    "-o", f"UserKnownHostsFile={self.data / 'known_hosts'}", *OLD_SERVER, f"{self.user}@{self.host}", request]
        return await asyncio.create_subprocess_exec(
            *args, stdin=stdin, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env, limit=1 << 20)

    @staticmethod
    def _name(path):
        return base64.b64encode(path.encode("utf-8", "surrogateescape")).decode()

    @staticmethod
    async def _stop(process):
        if process.returncode is None:
            process.kill()
            await process.wait()

    async def _failed(self, process):
        message = (await process.stderr.read()).decode(errors="replace").strip()[-200:]
        return NasError(message or f"code {process.returncode}")

    async def list(self):
        """{path: (bytes, mtime)}. Only a listing that ended normally is returned."""
        process = await self._start(["list"])
        try:
            out, err = await asyncio.wait_for(process.communicate(), 900)
        except BaseException:
            await self._stop(process)
            raise
        if process.returncode:
            raise NasError(err.decode(errors="replace").strip()[-200:] or f"code {process.returncode}")
        files = {}
        for line in out.split(b"\0"):
            if line:
                size, mtime, path = line.split(b"\t", 2)
                files[path.decode("utf-8", "surrogateescape")] = (int(size), int(float(mtime)))
        return files

    async def status(self):
        process = await self._start(["status"])
        try:
            out, _ = await asyncio.wait_for(process.communicate(), 60)
        except BaseException:
            await self._stop(process)
            raise
        if process.returncode:
            raise NasError("état illisible")
        result = {}
        for line in out.decode(errors="replace").splitlines():
            key, found, value = line.partition("=")
            if found:
                result[key] = int(value) if value.isdigit() else value[:80]
        if "now" in result:
            now = time.time()
            result["drift_min"] = round((result["now"] - now) / 60)
            if "uptime" in result:
                result["booted"] = int(now - result["uptime"]) // 60 * 60
        result["fan"] = {"STOP": "Arrêté", "LOW": "Lent", "HIGH": "Rapide"}.get(result.get("fan"), result.get("fan"))
        return result

    async def ttl(self):
        """Time to live of a ping answer, None without an answer. dlink-park sets it to 99 once the disks are released."""
        if self.command:
            return 64 if await self.reachable() else None
        process = await asyncio.create_subprocess_exec(
            "ping", "-n", "-c", "1", "-W", "2", self.host, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(process.communicate(), 6)
        except asyncio.TimeoutError:
            return None
        finally:
            await self._stop(process)
        found = re.search(rb"ttl=(\d+)", out)
        return int(found[1]) if found else None

    async def off(self, every=3, limit=240):
        """Stops the NAS. "pret": its disks are released, cut its power now, giving it back will start it again.
        "eteint": it has left the network by itself."""
        ready = missed = asked = 0
        end = time.time() + limit
        while time.time() < end:
            ttl, there = await self.ttl(), await self.reachable()
            if ttl and 90 <= ttl <= 99:  # each router on the way takes one off
                ready, missed = ready + 1, 0
                if ready >= 2:
                    return "pret"
            elif ttl or there:
                ready = missed = 0
                if not asked:
                    if not ttl:
                        raise NasError("le NAS ne répond pas au ping, je ne saurais pas quand couper")
                    process = await self._start(["off"])
                    try:
                        out, err = await asyncio.wait_for(process.communicate(), 30)
                    except BaseException:
                        await self._stop(process)
                        raise
                    if process.returncode or out.strip() != b"OK":
                        raise NasError(err.decode(errors="replace").strip()[-200:] or "arrêt refusé")
                    asked = 1
            else:
                ready, missed = 0, missed + 1
                if missed >= 4:  # once could be a hiccup of the network
                    return "eteint"
            await asyncio.sleep(every)
        raise NasError("le NAS est toujours allumé")

    async def get(self, path):
        """Yields the content of a file; raises if the transfer did not end normally."""
        process = await self._start(["get", self._name(path)])
        try:
            while block := await asyncio.wait_for(process.stdout.read(1 << 18), 120):
                yield block
            if await process.wait():
                raise await self._failed(process)
        finally:
            await self._stop(process)

    async def put(self, file, path, md5, mtime):
        """'OK' only when the copy on the NAS was read back and is identical; 'DIFFERENT' when the name is taken."""
        process = await self._start(["put", self._name(path), md5, str(int(mtime))], asyncio.subprocess.PIPE)
        try:
            with open(file, "rb") as source:
                try:
                    while block := source.read(1 << 18):
                        process.stdin.write(block)
                        await asyncio.wait_for(process.stdin.drain(), 120)
                    process.stdin.close()
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the gate answers without reading when the file is already there
            answer = (await asyncio.wait_for(process.stdout.read(), 900)).decode().strip()
            if await process.wait() or answer not in ("OK", "DIFFERENT"):
                raise NasError(answer or str(await self._failed(process)))
            return answer
        finally:
            await self._stop(process)
