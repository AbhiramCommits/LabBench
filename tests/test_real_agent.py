"""The parts of the real-mode agent that need no iSCSI host."""

from __future__ import annotations

from labbench.drivers.real_agent import parse_in_use, parse_paths
from labbench.topology import load_lab

SHOW_PATHS = """\
sda|active|ready|mpatha
sdb|failed|faulty|mpatha
vda|undef|undef|[orphan]
"""

MULTIPATH_LL = """\
mpatha (36001405aaaa) dm-0 LIO-ORG,linux-host-1-lun
size=8.0G features='1 queue_if_no_path' hwhandler='1 alua' wp=rw
|-+- policy='service-time 0' prio=0 status=enabled
| `- 2:0:0:0 sda 8:0  failed faulty running
`-+- policy='service-time 0' prio=50 status=active
  `- 3:0:0:0 sdb 8:16 active ready running
"""


def test_paths_by_device() -> None:
    table = parse_paths(SHOW_PATHS)
    assert set(table) == {"sda", "sdb"}
    assert table["sda"] == {"dm": "active", "checker": "ready", "map": "mpatha"}
    assert table["sdb"]["dm"] == "failed"


def test_path_in_use_is_the_active_group() -> None:
    assert parse_in_use(MULTIPATH_LL) == ["sdb"]


def test_lab_remembers_its_file() -> None:
    lab = load_lab("labs/real-lab.yml")
    assert lab.path is not None and lab.path.endswith("labs/real-lab.yml")
    assert [h.name for h in lab.hosts] == ["linux-host-1", "linux-host-2"]
