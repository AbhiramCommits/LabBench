# LabBench

LabBench sets up a small storage lab, connects its hosts to an iSCSI target over two networks, cuts one of them and
measures how long I/O stops. One pytest suite checks every host, and a report shows what failed and why. The lab can be
real Linux machines with a real iSCSI target, or a simulation in Docker that also covers Windows-style hosts.

The real lab ran on three virtual machines on a GitHub Actions runner. The simulated lab ran in Docker on the same kind of runner.

## Results

### Real iSCSI and multipath

Two Ubuntu 24.04 hosts, each with its own disks on a Linux (LIO) iSCSI target, over two separate networks. I shut down
the network interface that was carrying I/O, five times per host. Recovery is the time until a write and a read back
work again. Restore is the time until both paths are active after the interface comes back up.

| Settings | Cuts | Recovery, median | Recovery, range | Restore, median | Restore, range |
|---|---|---|---|---|---|
| Ubuntu defaults | 10 | 20.7 s | 15.2 to 21.7 s | 11.3 s | 10.2 to 12.5 s |
| Tuned | 10 | 8.4 s | 8.1 to 8.6 s | 3.6 s | 3.3 to 4.6 s |

The defaults are too slow for my limits of 9 s for recovery and 6 s for restore. The tuned lab stays inside both. It
notices a dead connection sooner, gives up on it after 5 s and checks each path every second. The settings are in
`labs/real-lab.yml`.

In all 20 cuts no I/O error reached the program that reads and writes, and a 64 MB file written before the cuts had
the same checksum afterwards. With the tuned settings, 24 of 24 checks passed. The first provisioning run made 18
changes, and repeating it with the same settings made none.

### Simulated lab

Four containers: two Linux hosts and two that answer Windows remoting (WinRM) with PowerShell on Linux. The target is a
program that imitates sessions and paths with timers, so these times say nothing about real storage. This lab tests the
automation on every push. 48 of 48 checks passed.

| Hosts | Cuts | Recovery, median | Recovery, range | Restore, median | Restore, range |
|---|---|---|---|---|---|
| Linux | 10 | 4.1 s | 3.7 to 4.7 s | 1.7 s | 1.4 to 1.8 s |
| Windows-style | 10 | 4.6 s | 4.1 to 5.5 s | 2.3 s | 1.8 to 2.3 s |

The files behind both tables are in `results/`.

## Validated and not validated

Validated:
- Provisioning over SSH, iSCSI login, multipath, I/O checks, failover and restore on real Linux kernels.
- The same steps in the simulated lab, for Linux and Windows-style hosts.

Not validated:
- Real Windows. The code for its iSCSI and MPIO commands has never run on a Windows machine.
- Physical servers, switches or storage arrays.
- Cutting both paths at once, or losing the target.

## How it works

```
labbench provision -> attach -> validate -> collect -> report
          Ansible     iSCSI     pytest      Bash/PS    HTML, Markdown

   linux-host-1 ---- path-a 172.28.0.0/24 ----+
                \--- path-b 172.29.0.0/24 --+ |
   linux-host-2 ---- path-a ----------------|-+-- storage-target
                \--- path-b ----------------+     (LIO, or iscsi_sim.py)
```

- A YAML file in `labs/` describes the hosts, target and networks. Ansible and the tests both read it.
- `src/labbench/drivers/` has one driver per operating system, so the tests are the same for all of them.
- On real hosts, `real_agent.py` runs `iscsiadm`, `multipathd` and direct disk I/O.
- `config/thresholds.yml` holds the limits.

## How to run

The simulated lab needs Docker, Python 3.11 or newer and Make:

```bash
make install
make e2e          # lab-up, provision, attach, validate, collect, report
make lab-down
```

The real lab needs a Linux computer with KVM and about 8 GB of free memory:

```bash
make install
sudo apt-get install qemu-system-x86 qemu-utils cloud-image-utils sshpass
sudo scripts/real_lab.sh up
for step in provision attach validate collect report; do
  .venv/bin/labbench --lab labs/real-lab.yml $step
done
sudo scripts/real_lab.sh down
```

The workflow `real-iscsi.yml` does the same on GitHub, and `make test` runs the unit tests. `docs/RUNBOOK.md` covers
common problems.

## Limitations

- The three machines share one computer, so the network and disks are virtual. The recovery times come mostly from the
  timeouts, but throughput here would mean nothing for real hardware.
- Ten cuts per setting is a small sample.
- The passwords in `labs/` are for throwaway machines that only the local computer can reach.

## What I learned

- TODO
- TODO
- TODO

MIT licensed, see `LICENSE`.
