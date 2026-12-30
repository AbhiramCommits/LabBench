#!/usr/bin/env bash
# Start or remove the virtual machines of labs/real-lab.yml.
#   sudo scripts/real_lab.sh up | down
# Needs Linux with KVM, qemu-system-x86, qemu-utils and cloud-image-utils.
# The root password of the machines is "labbench": they are meant to be thrown away,
# and only this computer can reach them.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
work="${LABBENCH_VM_DIR:-/var/tmp/labbench-real}"
image_url="https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img"
uplink="$(ip -j route get 1.1.1.1 | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["dev"])')"
nat=(POSTROUTING -s 10.77.0.0/24 -o "$uplink" -j MASQUERADE)

down() {
  set +e # some of it may already be gone
  for pid in "$work"/*.pid; do [ -e "$pid" ] && kill "$(cat "$pid")" 2>/dev/null; done
  for bridge in lbmgmt lbpatha lbpathb; do ip link del "$bridge" 2>/dev/null; done
  for tap in $(ip -br link | grep -o '^lbt[0-9]*[mab]'); do ip link del "$tap"; done
  iptables -t nat -D "${nat[@]}" 2>/dev/null
  iptables -D FORWARD -i lbmgmt -j ACCEPT 2>/dev/null
  iptables -D FORWARD -o lbmgmt -j ACCEPT 2>/dev/null
  rm -f "$work"/*.pid "$work"/vm-*
  return 0
}

vm() { # vm <last part of its addresses> <hostname>
  local n="$1" name="$2" net="" args=() letter mac bridge extra
  for letter in m a b; do
    case "$letter" in m) bridge=lbmgmt ;; a) bridge=lbpatha ;; b) bridge=lbpathb ;; esac
    mac="52:54:00:77:$(printf '%02x' "$n"):$(printf '%02x' "'$letter")"
    ip tuntap add "lbt$n$letter" mode tap
    ip link set "lbt$n$letter" master "$bridge" up
    args+=(-netdev "tap,id=$letter,ifname=lbt$n$letter,script=no,downscript=no"
      -device "virtio-net-pci,netdev=$letter,mac=$mac")
    case "$letter" in
      m) extra="addresses: [10.77.0.$n/24], routes: [{to: default, via: 10.77.0.1}], nameservers: {addresses: [1.1.1.1, 8.8.8.8]}" ;;
      a) extra="addresses: [172.28.0.$n/24]" ;;
      b) extra="addresses: [172.29.0.$n/24]" ;;
    esac
    net+="  path$letter: {match: {macaddress: '$mac'}, $extra}"$'\n'
  done
  printf 'version: 2\nethernets:\n%s' "$net" >"$work/vm-$n-net"
  printf 'instance-id: %s\nlocal-hostname: %s\n' "$name" "$name" >"$work/vm-$n-meta"
  cat >"$work/vm-$n-user" <<USER
#cloud-config
disable_root: false
ssh_pwauth: true
chpasswd: {expire: false, users: [{name: root, password: labbench, type: text}]}
write_files:
  - path: /etc/ssh/sshd_config.d/10-labbench.conf
    content: "PermitRootLogin yes\nPasswordAuthentication yes\n"
runcmd:
  - systemctl restart ssh
  - systemctl disable --now unattended-upgrades apt-daily.timer apt-daily-upgrade.timer
USER
  cloud-localds -N "$work/vm-$n-net" "$work/vm-$n-seed.img" "$work/vm-$n-user" "$work/vm-$n-meta"
  qemu-img create -q -f qcow2 -F qcow2 -b "$work/noble.img" "$work/vm-$n.qcow2" 20G
  qemu-system-x86_64 -name "$name" -machine q35,accel=kvm -cpu host -smp 1 -m 2048 \
    -drive "file=$work/vm-$n.qcow2,if=virtio,cache=unsafe" \
    -drive "file=$work/vm-$n-seed.img,if=virtio,format=raw" \
    "${args[@]}" -display none -serial "file:$work/$name.log" \
    -daemonize -pidfile "$work/$name.pid"
}

remote() { sshpass -p labbench ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=3 "root@10.77.0.$1" "$2"; }

up() {
  mkdir -p "$work"
  [ -s "$work/noble.img" ] || curl -fsSL -o "$work/noble.img" "$image_url"
  for bridge in lbmgmt lbpatha lbpathb; do
    ip link add "$bridge" type bridge
    ip link set "$bridge" up
  done
  # This computer has no address on the two storage networks, so they stay separate.
  ip addr add 10.77.0.1/24 dev lbmgmt
  sysctl -qw net.ipv4.ip_forward=1
  iptables -t nat -A "${nat[@]}"
  iptables -I FORWARD -i lbmgmt -j ACCEPT
  iptables -I FORWARD -o lbmgmt -j ACCEPT
  vm 10 storage-target
  vm 21 linux-host-1
  vm 22 linux-host-2
  for n in 10 21 22; do
    for _ in $(seq 60); do remote "$n" true 2>/dev/null && break; sleep 2; done
    remote "$n" "cloud-init status --wait" || true
  done
  # shellcheck disable=SC2016
  remote 10 'export DEBIAN_FRONTEND=noninteractive; apt-get update -q >/dev/null; apt-get install -yq "linux-modules-extra-$(uname -r)" targetcli-fb >/dev/null; modprobe iscsi_target_mod; modprobe target_core_file'
  remote 10 'cat >/opt/iscsi_sim.py' <"$here/docker/storage-target/iscsi_sim.py"
  remote 10 'systemd-run -q --unit labbench-target \
    -E LABBENCH_LUN_SIZES_GB=2,4 \
    -E LABBENCH_INITIATORS=iqn.2026-01.lab.labbench:linux-host-1,iqn.2026-01.lab.labbench:linux-host-2 \
    python3 /opt/iscsi_sim.py --mode real'
  for _ in $(seq 60); do curl -fs http://10.77.0.10:8080/health && echo && return 0; sleep 1; done
  remote 10 'journalctl -u labbench-target --no-pager | tail -30'
  return 1
}

"${1:?use: up or down}"
