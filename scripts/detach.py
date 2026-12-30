"""Unmount the lab disk, log out of the target and forget it, on every Linux host.

Use it after changing iSCSI settings: a stored target keeps its old ones.
    python scripts/detach.py labs/real-lab.yml
"""

import sys

from labbench.drivers import driver_for
from labbench.topology import load_lab
from labbench.workflows.attach import MOUNT_PATH

lab = load_lab(sys.argv[1])
for host in lab.hosts_by_family("linux"):
    driver = driver_for(host, lab)
    print(host.name, driver.unmount(MOUNT_PATH), driver.logout(lab.targets[0].iqn))
    driver.close()
