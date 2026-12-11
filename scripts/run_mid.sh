#!/bin/sh
# 中途改册五档台账：按持久化生效时机（mid_live/mid_pin）编译跑 tb_pwm_mid_timing，
# 由 harness/mid_timing.py 做策略预言核对并写出 data/runs/mid_timing.json。
# 旧的单烟测 tb_pwm_mid.v 仍保留在 tb/，不再作为本页口径。
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
. "$ROOT/scripts/_toolenv.sh"
cd "$ROOT"
python3 -I harness/mid_timing.py run
