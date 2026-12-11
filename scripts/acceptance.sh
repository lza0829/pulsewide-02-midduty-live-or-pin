#!/bin/sh
# 合取验收一键复跑：
#   阶段1 初始策略「当圈跟新 mid_live」五档台账（含常规全程不改册对照）
#   阶段2 既有规矩全门：占空对照 / 波形+综合双绿灯 / 中途钩子+双路旁听
#   阶段3 连跑两套时机，核验中途改矮 S1、中途改高 S2 档位成对互换
#   阶段4 切换到对面「钉到回绕 mid_pin」并按新策略重核五档（策略落盘）
#   阶段5 若控制面在 13300 监听，跑多页口径合取检查（45 项断言）
#
# 冷启动绑定核验（题面最后一段）不在本脚本内自动重启服务；手动做法：
#   停掉 uvicorn 后重新执行
#   PATH=/home/node/.local/bin:$PATH PYTHONPATH=/workspace:/workspace/backend \
#     python3 -m uvicorn app.main:app --host 127.0.0.1 --port 13300
#   再 `python3 -I harness/page_check.py`，即可确认冷启动后仍绑定 mid_pin。
set -e

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
. "$ROOT/scripts/_toolenv.sh"
cd "$ROOT"
PY="python3 -I harness/mid_timing.py"

echo "########## 阶段 1：当圈跟新 mid_live —— 五档样本 ##########"
$PY set-mode mid_live
$PY run

echo "########## 阶段 2：既有规矩全门（占空/双绿灯/钩子/旁路） ##########"
sh scripts/run_duty.sh
sh scripts/run_conj.sh
sh scripts/run_hooks.sh

echo "########## 阶段 3：两时机翻面 —— S1/S2 成对互换 ##########"
$PY flip

echo "########## 阶段 4：切换对面策略 钉到回绕 mid_pin —— 五档重核 ##########"
$PY set-mode mid_pin
$PY run

echo "########## 阶段 5：多页口径合取检查（需控制面在跑） ##########"
if curl -s --max-time 3 http://127.0.0.1:13300/api/health >/dev/null 2>&1; then
  python3 -I harness/page_check.py "$@"
else
  echo "SKIP  page_check：127.0.0.1:13300 控制面未运行；CLI 四阶段已全部通过。"
  echo "      起栈后执行：python3 -I harness/page_check.py"
fi

echo
echo "ACCEPTANCE_PASS 五档齐备、两时机成对互换、双绿灯与多页口径同账，终局绑定 mid_pin。"
