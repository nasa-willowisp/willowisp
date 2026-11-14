#!/bin/bash
# Run every 4_conditions/kvant1_*.fds in parallel (2 MPI ranks each) under runs/<scenario>/.
B=${FDS_BIN:-$HOME/FDS/FDS-6.11.1/bin}
export OPAL_PREFIX=$B/openmpi PATH=$B/openmpi/bin:$PATH
HERE=$(cd "$(dirname "$0")" && pwd)
NP=${NP:-2}
for f in "$HERE"/4_conditions/kvant1_*.fds; do
  s=$(basename "$f" .fds); d="$HERE/runs/${s#kvant1_}"
  rm -rf "$d"; mkdir -p "$d"; cp "$f" "$d/"
  ( cd "$d" && mpirun -n "$NP" --oversubscribe "$B/fds" "$(basename "$f")" > run.log 2>&1; echo "$s exit $?" ) &
done
wait
echo ALL DONE
