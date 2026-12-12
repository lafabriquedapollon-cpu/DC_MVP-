#!/usr/bin/env bash
# Disposable CI namespace only. Caller owns namespace cleanup.
set -euo pipefail
trap 'echo "CB06_NETWORK_SETUP_FAILED line=$LINENO" >&2' ERR
ns="${1:?namespace required}"
[[ "$ns" =~ ^cb06-(preflight|audit)-[0-9]+-[0-9]+$ ]]
test "${GITHUB_ACTIONS:-}" = true
test "$(id -u)" -ne 0
sudo ip netns exec "$ns" ip link set lo up
sudo ip netns exec "$ns" ip link add dc-lab0 type veth peer name dc-lab1
sudo ip netns exec "$ns" ip addr add 192.0.2.1/30 dev dc-lab0
sudo ip netns exec "$ns" ip link set dc-lab0 up
sudo ip netns exec "$ns" ip link set dc-lab1 up
# Both peers stay inside the isolated namespace; no physical or host-facing link.
for fw in iptables ip6tables; do
  sudo ip netns exec "$ns" "$fw" -P OUTPUT DROP
  sudo ip netns exec "$ns" "$fw" -P INPUT DROP
  sudo ip netns exec "$ns" "$fw" -P FORWARD DROP
  sudo ip netns exec "$ns" "$fw" -A OUTPUT -o lo -j ACCEPT
  sudo ip netns exec "$ns" "$fw" -A INPUT -i lo -j ACCEPT
  sudo ip netns exec "$ns" "$fw" -A OUTPUT -j REJECT
  sudo ip netns exec "$ns" "$fw" -S
  sudo ip netns exec "$ns" "$fw" -S | /usr/bin/python3 -c 'import sys; actual=set(sys.stdin.read().splitlines()); expected={"-P INPUT DROP","-P FORWARD DROP","-P OUTPUT DROP","-A INPUT -i lo -j ACCEPT","-A OUTPUT -o lo -j ACCEPT"}; assert expected <= actual and len(actual)==6 and sum(x.startswith("-A OUTPUT -j REJECT") for x in actual)==1,actual'
done
sudo ip netns exec "$ns" sysctl -w net.ipv4.ip_forward=0 net.ipv6.conf.all.forwarding=0
sudo ip netns exec "$ns" ip route add default via 192.0.2.2 dev dc-lab0
# Parse structured route fields, not spacing or kernel-added textual attributes.
sudo ip netns exec "$ns" runuser -u "$USER" -- env -i PATH="$PATH" GIO_USE_NETWORK_MONITOR=netlink /usr/bin/python3 - <<'PY'
import ctypes, errno, json, pathlib, socket, subprocess
assert {n for _,n in socket.if_nameindex()} == {"lo","dc-lab0","dc-lab1"}
routes=json.loads(subprocess.check_output(["ip","-j","-4","route","show","default"]))
assert len(routes)==1 and routes[0].get("gateway")=="192.0.2.2" and routes[0].get("dev")=="dc-lab0",routes
assert json.loads(subprocess.check_output(["ip","-j","-6","route","show","default"]))==[]
assert pathlib.Path("/proc/sys/net/ipv4/ip_forward").read_text().strip()=="0"
assert pathlib.Path("/proc/sys/net/ipv6/conf/all/forwarding").read_text().strip()=="0"
with socket.socket() as probe:
    probe.settimeout(2)
    rc=probe.connect_ex(("198.51.100.1",443))
    assert rc in (errno.ECONNREFUSED,errno.EHOSTUNREACH,errno.ENETUNREACH,errno.EACCES,errno.EPERM),rc
print("CB06_EGRESS_REJECTED_NATIVE_ROUTE",flush=True)
# Native GLib/GIO, no browser JS override and no outbound traffic.
gio=ctypes.CDLL("libgio-2.0.so.0")
gio.g_network_monitor_get_default.restype=ctypes.c_void_p
gio.g_network_monitor_get_network_available.argtypes=[ctypes.c_void_p]
gio.g_network_monitor_get_network_available.restype=ctypes.c_int
monitor=gio.g_network_monitor_get_default()
assert monitor and gio.g_network_monitor_get_network_available(monitor)==1,"GIO_NATIVE_OFFLINE"
print("CB06_NATIVE_GIO_ONLINE",flush=True)
PY
echo CB06_NETWORK_NATIVE_ROUTE_LOOPBACK_FIREWALL
