"""Linux host driver over SSH (paramiko).

In ``mode: simulated`` every operation is delegated to the on-host
``sim_agent.py`` (which speaks the LabBench simulator API). In ``mode: real``
it copies ``real_agent.py`` to the host, which uses the native tools
(``iscsiadm``, ``multipathd``, ``mount``) and real direct I/O.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

from .base import CommandResult, DriverError, HostDriver

AGENT = "/opt/labbench/sim_agent.py"
REAL_AGENT = "/run/labbench-real-agent.py"
MOUNT_PATH = "/mnt/labbench/lun0"


class LinuxSSHDriver(HostDriver):
    os_family = "linux"

    def __init__(self, host: Any, lab: Any, mode: str = "simulated") -> None:
        super().__init__(host, lab, mode)
        self._client_obj = None
        self._agent_copied = False

    # -- connection ------------------------------------------------------- #
    def _client(self):
        if self._client_obj is not None:
            return self._client_obj
        import paramiko

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            hostname=self.host.address,
            port=self.host.port,
            username=self.host.user,
            password=self.host.tags.get("password"),
            timeout=15,
            banner_timeout=30,
            auth_timeout=30,
            look_for_keys=False,
            allow_agent=False,
        )
        self._client_obj = client
        return client

    def close(self) -> None:
        if self._client_obj is not None:
            self._client_obj.close()
            self._client_obj = None

    def run(self, cmd: str) -> CommandResult:
        client = self._client()
        stdin, stdout, stderr = client.exec_command(cmd, timeout=300)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        rc = stdout.channel.recv_exit_status()
        return CommandResult(out, err, rc)

    # -- agent helper ----------------------------------------------------- #
    def _agent(self, action: str, **params: Any) -> dict[str, Any]:
        parts = [
            f"python3 {AGENT} {action}",
            f"--sim {self.simulator_url}",
            f"--initiator {self.initiator}",
        ]
        for key, value in params.items():
            if value is None:
                continue
            parts.append(f"--{key.replace('_', '-')} {value}")
        res = self.run(" ".join(parts))
        text = res.stdout.strip()
        if not text:
            raise DriverError(
                f"{self.name}: agent {action} produced no output: {res.stderr.strip()}"
            )
        try:
            return json.loads(text.splitlines()[-1])
        except json.JSONDecodeError as exc:
            raise DriverError(
                f"{self.name}: agent {action} returned non-JSON: {text[:300]}"
            ) from exc

    def _real(self, action: str, **params: Any) -> dict[str, Any]:
        """Run one action of ``real_agent.py`` on the host; raise if it failed."""

        if not self._agent_copied:
            sftp = self._client().open_sftp()
            sftp.put(str(Path(__file__).with_name("real_agent.py")), REAL_AGENT)
            sftp.close()
            self._agent_copied = True
        res = self.run(f"python3 {REAL_AGENT} {action} {shlex.quote(json.dumps(params))}")
        try:
            result = json.loads(res.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError) as exc:
            raise DriverError(f"{self.name}: {action}: {res.stdout[-200:]} {res.stderr}") from exc
        if not result.get("ok"):
            raise DriverError(f"{self.name}: {action} failed: {result}")
        return result

    # -- inventory -------------------------------------------------------- #
    def os_info(self) -> dict[str, Any]:
        return self._agent("info") if self.mode == "simulated" else self._real("info")

    def disk_topology(self) -> dict[str, Any]:
        return self._agent("disks") if self.mode == "simulated" else self._real("disks")

    # -- iSCSI / multipath ----------------------------------------------- #
    def discover_targets(self, portal: str | None = None) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("discover")
        if not portal:
            raise DriverError(f"{self.name}: portal required for real discovery")
        # "-o show" leaves the stored node records, and the sessions using them, alone.
        res = self.run(f"iscsiadm -m discovery -t sendtargets -p {portal} -o show")
        return {"ok": res.ok, "stdout": res.stdout, "stderr": res.stderr}

    def login(self, target: str, portals: list[str] | None = None) -> dict[str, Any]:
        if self.mode == "simulated":
            if portals and len(portals) == 1:
                return self._agent("login", portal=portals[0])
            return self._agent("login")
        return self._real("login", target=target, portals=portals or [])

    def sessions(self) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("sessions")
        res = self.run("iscsiadm -m session")
        return {"ok": res.ok, "stdout": res.stdout}

    def paths(self, target: str | None = None) -> dict[str, Any]:
        return self._agent("paths") if self.mode == "simulated" else self._real("paths")

    def mount(self, lun: int, path: str) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("mount", lun=lun, path=path)
        return self._real("mount", lun=lun, path=path)

    def write_verify(self, path: str, size_mb: int) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("write", path=path, size_mb=size_mb)
        return self._real("write", path=path, size_mb=size_mb)

    def stored_checksum(self, path: str) -> str | None:
        if self.mode == "simulated":
            return None
        return self._real("verify", path=path)["checksum"]

    def unmount(self, path: str) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("unmount", path=path)
        res = self.run(f"umount {path}")
        return {"ok": res.ok, "unmounted": path, "stderr": res.stderr}

    def logout(self, target: str) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("logout")
        return self._real("logout", target=target)

    # -- failover --------------------------------------------------------- #
    def fail_path(self, portal: str) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("fail", portal=portal)
        return self._real("fail", portal=portal)

    def restore_path(self, portal: str) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("restore", portal=portal)
        return self._real("restore", portal=portal)

    def io_probe(self) -> dict[str, Any]:
        if self.mode == "simulated":
            return self._agent("probe")
        return self._real("probe", path=MOUNT_PATH)
