#!/bin/sh
# Download the public tau2-bench files these scripts read (MIT, Sierra Research). Plain JSON, nothing installed.
set -eu
cd "$(dirname "$0")"
mkdir -p tau2bench
B=https://raw.githubusercontent.com/sierra-research/tau2-bench/ac0d50e8897c12788a52b16cf57cc1d148715637  # pinned commit, checked 2026-12-16
for m in claude-3-7-sonnet-20250219 gpt-4.1-2025-04-14; do
  for d in airline retail; do
    f="${m}_${d}_default_gpt-4.1-2025-04-14_4trials.json"
    curl -fsSL -o "tau2bench/data_tau2_results_final_$f" "$B/data/tau2/results/final/$f"
  done
done
for d in airline retail; do
  curl -fsSL -o "tau2bench/data_tau2_domains_${d}_tasks.json" "$B/data/tau2/domains/$d/tasks.json"
done
curl -fsSL -o tau2bench/LICENSE "$B/LICENSE"
echo "fetched into $(pwd)/tau2bench"
