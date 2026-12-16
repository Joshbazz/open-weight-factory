#!/usr/bin/env bash
# fence.sh: cut the builder off from everything but the model, then prove it. Run as root on the pod.
# Two fences. The proofs run the way a builder session runs: as user builder, through jail.py.
#   A. iptables owner rule on uid 64010 (the production factory's own shape). Needs CAP_NET_ADMIN,
#      which a Runpod pod does not give (ledger S0). Tried first; skipped with a note when refused.
#   B. jail.py: Landlock + seccomp on the builder's process tree. Needs no capability. Always on: run-packet.sh
#      starts every builder session through it.
# Exit 0 = fenced and proven (the last line says which fences hold). Exit 3 = neither fence can be set up here.
# Exit 2 = a proof failed.
set -uo pipefail
JAIL=/usr/local/lib/lab/jail.py
asb() { runuser -u builder -- env HOME=/home/builder USER=builder LOGNAME=builder "$@"; }   # runuser keeps root's HOME otherwise
jb() { asb python3 $JAIL 9931 -- "$@"; }                                                    # as a builder session runs
U=64010
id builder >/dev/null 2>&1 || { echo "fence: no builder user (run session-up.sh first)"; exit 1; }
[ -f $JAIL ] || { echo "fence: no $JAIL (run session-up.sh first)"; exit 1; }
apply() {
  local ipt=$1
  $ipt -N LAB_FENCE 2>/dev/null || $ipt -F LAB_FENCE || return 1
  [ "$ipt" = iptables ] && { $ipt -A LAB_FENCE -o lo -p tcp -d 127.0.0.1 --dport 9931 -j ACCEPT || return 1; }
  $ipt -A LAB_FENCE -j REJECT || return 1
  $ipt -C OUTPUT -m owner --uid-owner $U -j LAB_FENCE 2>/dev/null || $ipt -I OUTPUT 1 -m owner --uid-owner $U -j LAB_FENCE || return 1
}
MODE="iptables+jail"
for ipt in iptables ip6tables; do
  if ! apply $ipt 2>/dev/null; then echo "== fence A refused: $ipt will not take a rule in this container"; MODE="jail"; break; fi
done
[ "$MODE" = "iptables+jail" ] && { echo "== rules"; iptables -S OUTPUT; iptables -S LAB_FENCE; ip6tables -S LAB_FENCE; }
echo "== fence B: $(JAIL_VERBOSE=1 jb true 2>&1 | tail -1)"
JAIL_VERBOSE=1 jb true >/dev/null 2>&1 || { echo "FENCE REFUSED: this kernel will not set up the jail either"; exit 3; }
fail=0
echo "== proof 1: the open internet must fail"
for url in https://example.com https://api.anthropic.com https://1.1.1.1 http://1.1.1.1; do
  if jb curl -s -m 6 -o /dev/null "$url"; then echo "!! REACHED $url"; fail=1; else echo "ok  blocked $url"; fi
done
if jb getent hosts example.com >/dev/null 2>&1; then echo "!! a name resolved"; fail=1; else echo "ok  no name resolution"; fi
jb python3 - <<'PY' || fail=1
import socket, sys
bad = 0
for name, fam, typ, proto in (("UDP", socket.AF_INET, socket.SOCK_DGRAM, 0), ("UDP v6", socket.AF_INET6, socket.SOCK_DGRAM, 0),
                              ("raw", socket.AF_INET, socket.SOCK_RAW, 1), ("netlink", 16, socket.SOCK_RAW, 0),
                              ("SCTP", socket.AF_INET, socket.SOCK_STREAM, 132), ("MPTCP", socket.AF_INET, socket.SOCK_STREAM, 262)):
    try:
        socket.socket(fam, typ, proto); print(f"!! opened a {name} socket"); bad = 1
    except OSError as e:
        print(f"ok  no {name} socket ({e.strerror})")
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    s.sendto(b"x", 0x20000000, ("1.1.1.1", 80)); print("!! TCP fast open sent"); bad = 1
except OSError as e:
    print(f"ok  no TCP fast open ({e.strerror})")
s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM); s.settimeout(5)
try:
    s.connect(("2606:4700:4700::1111", 443)); print("!! reached an IPv6 host"); bad = 1
except OSError as e:
    print(f"ok  no IPv6 connection ({e.strerror or e})")
sys.exit(bad)
PY
if jb bash -c 'bash -c "curl -s -m 6 -o /dev/null https://1.1.1.1"'; then echo "!! a grandchild process REACHED the internet"; fail=1; else echo "ok  a grandchild process is blocked too"; fi
echo "== proof 2: other loopback ports must fail, the model must answer"
if jb bash -c 'exec 3<>/dev/tcp/127.0.0.1/22' 2>/dev/null; then echo "!! REACHED 127.0.0.1:22"; fail=1; else echo "ok  blocked 127.0.0.1:22"; fi
if jb curl -sf -m 10 http://127.0.0.1:9931/health >/dev/null; then echo "ok  model answers on 127.0.0.1:9931"; else echo "!! the model does not answer for builder"; fail=1; fi
echo "== proof 3: the same checks outside the fence succeed (the control)"
if curl -s -m 8 -o /dev/null https://example.com; then echo "ok  root reaches the internet, so the failures above are the fence"; else echo "?? root cannot reach the internet either: proof 1 shows nothing"; fail=1; fi
if [ "$MODE" = "jail" ]; then
  if asb curl -s -m 8 -o /dev/null https://example.com; then echo "ok  builder outside the jail reaches the internet: the jail is the only fence, and it is what blocks"; else echo "?? builder outside the jail is blocked too"; fi
  echo "note: not stopped by the jail: TCP to port 9931 on another host, by literal address"
fi
[ $fail = 0 ] && echo "FENCE OK ($MODE)" || { echo "FENCE FAILED"; exit 2; }
