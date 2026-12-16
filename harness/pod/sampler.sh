#!/usr/bin/env bash
# sampler.sh [EVERY_S=5]: what the card and the model server are doing, all session long. Run as root, detached.
# Writes under /root/metrics/:
#   gpu.csv           one line per sample: epoch, util %, mem used MiB, mem total MiB, power W, temp C
#   server.prom.jsonl one line per sample: {"ts": epoch, "m": {metric{labels}: value}} from the server's /metrics,
#                     every series the engine names its own ("vllm:...", "sglang:...", "llamacpp:...": a name with
#                     a colon is the engine's, whichever engine it is) but the histogram buckets (sums and counts are kept, so means can be taken
#                     between any two samples: time to first token, per-token time, queue time, prompt and
#                     generation tokens, running and waiting requests, cache use, prefix-cache hits)
#   host.csv          epoch, load1, mem used MiB, mem total MiB, builder processes, agent sessions (dsh's are the ones counted)
#   cpu.csv           epoch, this container's CPU use in cores over the last sample, its CPU limit in cores (empty:
#                     none read), CI jobs running, Postgres connections. load1 above is the HOST's: in S46 it read
#                     about 65 with nothing of ours running (224 host CPUs, other tenants), so it says nothing about
#                     our CI. The container's own counter (cgroup cpu.stat, or cpuacct.usage on cgroup v1) does.
#   procs.txt         a `ps` of the builder's processes once a minute
# Earlier sessions kept none of this: card speed, queueing and idle time were read off the server log by hand.
N=${1:-5}; D=/root/metrics; mkdir -p $D
echo "ts,util_pct,mem_used_mib,mem_total_mib,power_w,temp_c" > $D/gpu.csv
echo "ts,load1,mem_used_mib,mem_total_mib,builder_procs,dsh_sessions" > $D/host.csv
echo "ts,cpu_used_cores,cpu_limit_cores,ci_jobs,pg_connections" > $D/cpu.csv
cpu_usec() {   # this container's CPU time so far, in microseconds
  if [ -r /sys/fs/cgroup/cpu.stat ]; then awk '/^usage_usec/{print $2}' /sys/fs/cgroup/cpu.stat
  elif [ -r /sys/fs/cgroup/cpuacct/cpuacct.usage ]; then echo $(( $(cat /sys/fs/cgroup/cpuacct/cpuacct.usage) / 1000 ))
  fi
}
cpu_limit() {  # this container's CPU limit in cores, or nothing
  if [ -r /sys/fs/cgroup/cpu.max ]; then awk '$1 != "max" {printf "%.1f", $1 / $2}' /sys/fs/cgroup/cpu.max
  elif [ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us ]; then
    q=$(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us); per=$(cat /sys/fs/cgroup/cpu/cpu.cfs_period_us)
    [ "$q" -gt 0 ] && awk -v q="$q" -v p="$per" 'BEGIN{printf "%.1f", q / p}'
  fi
}
LIMIT=$(cpu_limit); U0=$(cpu_usec); T0=$(date +%s.%N)
k=0
while true; do
  T=$(date +%s)
  G=$(nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
  echo "$T,$G" >> $D/gpu.csv
  curl -s -m 3 http://127.0.0.1:9931/metrics 2>/dev/null | python3 -c '
import json, re, sys, time
m = {}
for line in sys.stdin:
    if re.match(r"[a-z_]+:", line) and "_bucket{" not in line:
        k, _, v = line.rstrip().rpartition(" ")
        try: m[k] = float(v)
        except ValueError: pass
if m: print(json.dumps({"ts": round(time.time(), 1), "m": m}))' >> $D/server.prom.jsonl
  M=$(free -m | awk '/^Mem:/{print $3","$2}')
  echo "$T,$(cut -d' ' -f1 /proc/loadavg),$M,$(pgrep -u builder -c 2>/dev/null; true),$(pgrep -u builder -fc 'dsh headless' 2>/dev/null; true)" >> $D/host.csv
  U1=$(cpu_usec); T1=$(date +%s.%N)
  USED=$( [ -n "$U0" ] && [ -n "$U1" ] && awk -v a="$U0" -v b="$U1" -v s="$T0" -v e="$T1" 'BEGIN{printf "%.2f", (b - a) / 1e6 / (e - s)}')
  PG=$(runuser -u postgres -- psql -Atc "select count(*) from pg_stat_activity where backend_type = 'client backend'" 2>/dev/null)
  echo "$T,$USED,$LIMIT,$(pgrep -fc 'lab/ci-job.sh' 2>/dev/null; true),$PG" >> $D/cpu.csv
  U0=$U1; T0=$T1
  k=$((k+1)); [ $((k % (60 / N))) -eq 0 ] && { echo "== $T"; ps -u builder -o pid,etimes,pcpu,rss,args --no-headers 2>/dev/null | cut -c1-200; } >> $D/procs.txt
  sleep "$N"
done
