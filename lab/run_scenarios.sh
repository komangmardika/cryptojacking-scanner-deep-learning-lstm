#!/bin/sh
# Menjalankan semua sesi eksperimen. Sesi train dan test memakai seed, nama samaran,
# tingkat throttling, dan workload sah yang berbeda (lihat lab/orchestrate.py).
set -e
cd "$(dirname "$0")/.."
DUR=${DUR:-240}
rm -rf data/raw data/runs; mkdir -p data/raw data/runs
docker compose up -d --build --force-recreate
sleep 15
for i in 1 2 3 4 5 6 7 8; do
  echo "== train_$i"; docker compose exec -T victim python3 /opt/lab/orchestrate.py --session train_$i --split train --seed $i --duration $DUR
  sleep 10
done
for i in 1 2 3 4 5; do
  echo "== test_$i"; docker compose exec -T victim python3 /opt/lab/orchestrate.py --session test_$i --split test --seed $((100+i)) --duration $DUR
  sleep 10
done
docker compose stop collector
echo done
