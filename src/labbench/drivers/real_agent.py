#!/usr/bin/env python3
"""Runs on a Linux host in ``mode: real`` and talks to the native storage tools.

The SSH driver copies this file to the host and calls it as
``python3 real_agent.py <action> '<json arguments>'``. It needs root and only the
standard library. Every action prints one JSON object.
"""

from __future__ import annotations

import glob
import hashlib
import json
import mmap
import os
import random
import re
import subprocess
import sys
import time

STATE_DIR = "/run/labbench"
MIB = 1024 * 1024


def sh(*argv: str, check: bool = True) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise RuntimeError(f"{' '.join(argv)}: rc={done.returncode} {done.stderr.strip()[-300:]}")
    return done.stdout


# -- parsing (unit tested without a host) ---------------------------------- #
def parse_paths(text: str) -> dict[str, dict[str, str]]:
    """Parse ``multipathd show paths raw format "%d|%t|%T|%m"`` by device name."""

    out = {}
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) == 4 and re.fullmatch(r"sd[a-z]+", parts[0]):
            out[parts[0]] = {"dm": parts[1], "checker": parts[2], "map": parts[3]}
    return out


def parse_in_use(text: str) -> list[str]:
    """Devices in the path group that carries I/O, from ``multipath -ll``."""

    devices, in_active_group = [], False
    for line in text.splitlines():
        if "policy=" in line:
            in_active_group = "status=active" in line
        elif in_active_group:
            match = re.search(r"\d+:\d+:\d+:\d+\s+(sd[a-z]+)\s", line)
            if match:
                devices.append(match.group(1))
    return devices


# -- state ------------------------------------------------------------------ #
def devices_by_portal(lun: int) -> dict[str, str]:
    out = {}
    for link in glob.glob(f"/dev/disk/by-path/ip-*-iscsi-*-lun-{lun}"):
        portal = re.match(r"ip-(.+?)-iscsi-", os.path.basename(link)).group(1)
        out[portal] = os.path.basename(os.path.realpath(link))
    return out


def paths(lun: int = 0) -> dict:
    table = parse_paths(sh("multipathd", "show", "paths", "raw", "format", "%d|%t|%T|%m"))
    in_use = parse_in_use(sh("multipath", "-ll", check=False))
    out = []
    for portal, device in sorted(devices_by_portal(lun).items()):
        row = table.get(device, {})
        up = row.get("dm") == "active" and row.get("checker") == "ready"
        out.append(
            {
                "portal": portal,
                "device": device,
                "state": "active" if up else "failed",
                "in_use": device in in_use,
                "map": row.get("map"),
            }
        )
    return {
        "ok": True,
        "paths": out,
        "active_paths": sum(p["state"] == "active" for p in out),
        "total_paths": len(out),
    }


def map_name(lun: int) -> str:
    names = {p["map"] for p in paths(lun)["paths"] if p["map"] and p["map"] != "[orphan]"}
    if len(names) != 1:
        raise RuntimeError(f"LUN {lun} has no single multipath device: {sorted(names)}")
    return names.pop()


def initiator() -> str:
    text = open("/etc/iscsi/initiatorname.iscsi").read()
    return re.search(r"^InitiatorName=(\S+)", text, re.M).group(1)


def info() -> dict:
    release = dict(line.strip().split("=", 1) for line in open("/etc/os-release") if "=" in line)
    return {
        "ok": True,
        "os_family": "linux",
        "os_version": release["PRETTY_NAME"].strip('"'),
        "kernel": os.uname().release,
        "cpu_count": os.cpu_count(),
        "initiator": initiator(),
    }


def disks() -> dict:
    config = sh("multipathd", "show", "config", "local")

    def setting(name: str) -> str | None:
        match = re.search(rf'^\s*{name}\s+"?([^"\n]+?)"?\s*$', config, re.M)
        return match.group(1) if match else None

    found = []
    for lun in range(8):
        state = paths(lun)
        if not state["paths"]:
            continue
        name = map_name(lun)
        row = json.loads(
            sh("lsblk", "-J", "-b", "-d", "-o", "SIZE,MOUNTPOINT", f"/dev/mapper/{name}")
        )
        device = state["paths"][0]["device"]
        found.append(
            {
                "name": name,
                "size_gb": int(row["blockdevices"][0]["size"]) // 1024**3,
                "model": open(f"/sys/block/{device}/device/model").read().strip(),
                "path_count": state["active_paths"],
                "paths": [p["portal"] for p in state["paths"]],
                "mountpoint": row["blockdevices"][0]["mountpoint"],
            }
        )
    running = subprocess.run(["systemctl", "is-active", "-q", "multipathd"], check=False)
    return {
        "ok": True,
        "disks": found,
        "multipath": {
            "enabled": running.returncode == 0 and bool(found),
            "path_grouping_policy": setting("path_grouping_policy"),
            "no_path_retry": setting("no_path_retry"),
            "failback": setting("failback"),
        },
    }


# -- iSCSI ------------------------------------------------------------------- #
def login(target: str, portals: list[str], timeout_s: float = 30) -> dict:
    sessions = sh("iscsiadm", "-m", "session", check=False)
    known = sh("iscsiadm", "-m", "node", check=False)
    for portal in portals:
        if f"{portal}," in sessions and target in sessions:
            continue
        if f"{portal}," not in known:
            sh("iscsiadm", "-m", "discovery", "-t", "sendtargets", "-p", portals[0])
        sh("iscsiadm", "-m", "node", "-T", target, "-p", portal, "--login")
    deadline = time.monotonic() + timeout_s
    while paths()["active_paths"] < len(portals):
        if time.monotonic() > deadline:
            raise RuntimeError(f"paths did not come up: {paths()}")
        time.sleep(0.2)
    return {"ok": True, "logged_in": portals}


def logout(target: str) -> dict:
    """Leave the target and forget it, so the next login reads the settings again."""

    for name in {p["map"] for lun in range(8) for p in paths(lun)["paths"] if p["map"]}:
        sh("multipath", "-f", name, check=False)
    sh("iscsiadm", "-m", "node", "-T", target, "--logout")
    sh("iscsiadm", "-m", "node", "-T", target, "-o", "delete")
    return {"ok": True}


def mount(lun: int, path: str) -> dict:
    device = f"/dev/mapper/{map_name(lun)}"
    current = sh("findmnt", "-n", "-o", "SOURCE", "--mountpoint", path, check=False).strip()
    if current and current != device:
        raise RuntimeError(f"{path} already holds {current}")
    if not current:
        os.makedirs(path, exist_ok=True)
        if not sh("blkid", device, check=False).strip():
            sh("mkfs.ext4", "-q", device)
        sh("mount", device, path)
    return {"ok": True, "mounted": path, "device": device}


# -- I/O ----------------------------------------------------------------------- #
def read_direct(name: str) -> tuple[str, float]:
    """MD5 and seconds of a full read that bypasses the page cache."""

    digest, buffer = hashlib.md5(), mmap.mmap(-1, 4 * MIB)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECT)
    start = time.perf_counter()
    try:
        while count := os.readv(fd, [buffer]):
            digest.update(buffer[:count])
    finally:
        os.close(fd)
    return digest.hexdigest(), time.perf_counter() - start


def write(path: str, size_mb: int) -> dict:
    # The same random bytes every time, so runs can be compared by checksum.
    data = random.Random(size_mb).randbytes(size_mb * MIB)
    name = os.path.join(path, "labbench_io.bin")
    start = time.perf_counter()
    with open(name, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    seconds = time.perf_counter() - start
    checksum = hashlib.md5(data).hexdigest()
    verify, read_seconds = read_direct(name)
    return {
        "ok": checksum == verify,
        "bytes": len(data),
        "size_mb": size_mb,
        "seconds": round(seconds, 4),
        "mbps": round(size_mb / seconds, 2),
        "read_mbps": round(size_mb / read_seconds, 2),
        "checksum": checksum,
        "verify_checksum": verify,
    }


def verify(path: str) -> dict:
    checksum, _ = read_direct(os.path.join(path, "labbench_io.bin"))
    return {"ok": True, "checksum": checksum}


def probe(path: str) -> dict:
    """Write one random block straight to the disk and read it back.

    While the path is dead the kernel holds the request, so this call returns only
    when I/O works again.
    """

    block, back = mmap.mmap(-1, 4096), mmap.mmap(-1, 4096)
    block[:] = os.urandom(4096)
    start = time.perf_counter()
    fd = os.open(
        os.path.join(path, "labbench_probe.bin"), os.O_RDWR | os.O_CREAT | os.O_DIRECT | os.O_DSYNC
    )
    try:
        os.pwritev(fd, [block], 0)
        os.preadv(fd, [back], 0)
    finally:
        os.close(fd)
    return {
        "ok": back[:] == block[:],
        "latency_ms": round((time.perf_counter() - start) * 1000, 3),
    }


# -- faults ---------------------------------------------------------------------- #
def _state_file(portal: str) -> str:
    os.makedirs(STATE_DIR, exist_ok=True)
    return os.path.join(STATE_DIR, "down-" + portal.replace(":", "_"))


def fail(portal: str) -> dict:
    """Take down the network interface that leads to the portal."""

    device = json.loads(sh("ip", "-j", "route", "get", portal.rpartition(":")[0]))[0]["dev"]
    with open(_state_file(portal), "w") as fh:  # the route is gone once the link is down
        fh.write(device)
    sh("ip", "link", "set", device, "down")
    return {"ok": True, "portal": portal, "device": device}


def restore(portal: str) -> dict:
    device = open(_state_file(portal)).read()
    sh("ip", "link", "set", device, "up")
    os.remove(_state_file(portal))
    return {"ok": True, "portal": portal, "device": device}


ACTIONS = {
    f.__name__: f
    for f in (info, disks, paths, login, logout, mount, write, verify, probe, fail, restore)
}


def main() -> None:
    try:
        result = ACTIONS[sys.argv[1]](**json.loads(sys.argv[2]))
    except Exception as exc:  # noqa: BLE001 - reported to the driver as JSON
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
