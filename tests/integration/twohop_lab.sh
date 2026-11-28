#!/bin/sh
# Three RNS instances over TCP, to reproduce "hub behind a local client, client 2 hops away":
#   A = shared instance with transport, rrcd attached to it as a local client (like the Mac Mini)
#   B = a transport in the middle                                 (like the solar relay)
#   C = the client, which sees the hub 2 hops away                (like mic)
# usage: twohop_lab.sh start|stop   (lab directory: ~/rrc-lab)
set -u
LAB=$HOME/rrc-lab
VENV=$LAB/.venv/bin
export PYTHONUNBUFFERED=1
# ps prints: pid, python, script, --config, path
pids() { ps -eo pid=,args= | awk -v lab="$LAB" '($3 ~ /\/rnsd$/ && $5 ~ lab"/net") || ($3 ~ /\/rrcd$/ && $5 ~ lab"/rrcd-netA") {print $1}'; }
case "${1:-}" in
  stop)
    for p in $(pids); do kill "$p"; done
    sleep 2
    echo "left: $(pids | wc -l)"
    ;;
  start)
    for n in A B C; do
      nohup "$VENV/rnsd" --config "$LAB/net$n" > "$LAB/net$n.log" 2>&1 &
      sleep 3
    done
    RRCD_HOME=$LAB/rrcd-netA nohup "$VENV/rrcd" --config "$LAB/rrcd-netA/rrcd.toml" \
      --identity "$LAB/rrcd-netA/hub_identity" --room-registry "$LAB/rrcd-netA/rooms.toml" \
      > "$LAB/rrcd-netA.log" 2>&1 &
    sleep 8
    for n in A B C; do
      echo "== net$n"
      "$VENV/rnstatus" --config "$LAB/net$n" 2>&1 | grep -E "Interface\[|Status|Serving" | head -6
    done
    ;;
  *) echo "usage: $0 start|stop"; exit 1 ;;
esac
