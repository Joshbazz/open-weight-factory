#!/usr/bin/env bash
# restart-test.sh: what makes a server start slow? Three restarts of the Inkling server on a pod that has just run a
# session, each timed (S39). Whichever model the pod was prepared with; the S39 run was Inkling's. A: as it is. B: without the FlashInfer cache (~/.cache/flashinfer). C: cache back, the
# page cache dropped (the weights are read from disk again), if the container may do that. Run as root, detached.
set -uo pipefail
export LAB_MTP=1 LAB_VLLM_EFFORT=medium      # the model is the session's: /root/kit/model.env (it was Inkling, S39)
one() {  # one LABEL
  local t0=$(date +%s)
  bash /root/kit/serve-vllm.sh 8 262144 > /root/restart-$1.out 2>&1
  echo "$1: wall $(( $(date +%s) - t0 )) s; $(grep -o 'vllm up after [0-9]*s' /root/restart-$1.out | tail -1); $(grep -o 'init engine.*took [0-9.]* s' /root/vllm.log | tail -1); $(grep -o 'Graph capturing finished in [0-9]* secs' /root/vllm.log | tail -1)"
  grep -E "Autotuning process (starts|ends)" /root/vllm.log | tail -2 | cut -c1-30 | tr '\n' ' '; echo
}
echo "== $(date -u +%FT%TZ) restart test; cache $(du -sh /root/.cache/flashinfer | cut -f1); free: $(free -g | awk '/Mem/{print $2" GB total, "$6" GB cached"}')"
one A-as-is
mv /root/.cache/flashinfer /root/flashinfer.saved
one B-no-flashinfer-cache
echo "B wrote a new cache: $(du -sh /root/.cache/flashinfer 2>/dev/null | cut -f1)"
rm -rf /root/.cache/flashinfer; mv /root/flashinfer.saved /root/.cache/flashinfer
pkill -f "vllm serv[e]"; sleep 3
if sync && echo 3 > /proc/sys/vm/drop_caches 2>/dev/null; then echo "page cache dropped; cached now $(free -g | awk '/Mem/{print $6}') GB"; one C-cold-page-cache; else echo "C skipped: the container may not drop the page cache"; fi
echo "== $(date -u +%FT%TZ) RESTART TEST DONE"
