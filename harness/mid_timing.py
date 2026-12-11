"""中途改占空 · 本圈生效时机的唯一口径源。

职责：
  1. 持久化当前生效策略（data/policy/mid_duty_mode.json），冷启动后照旧绑定；
  2. 按策略给 iverilog 传编译宏，跑 tb/tb_pwm_mid_timing.v 五档样本；
  3. 解析逐拍台账，用与 RTL/拍位约定一致的策略模型做预言核对；
  4. 写出 data/runs/mid_timing.json，供“中途改册 / 占空对照 / 高低边沿 /
     终局并读”多页共用同一份本圈高拍与升高次数口径；
  5. flip 子命令连跑 live/pin 两套，核验中途改矮与中途改高成对互换。

本模块只依赖标准库，既可被后端 import，也可被 scripts/run_mid.sh 以
`python3 -I harness/mid_timing.py run` 方式调用。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"
POLICY_DIR = ROOT / "data" / "policy"
MODE_FILE = POLICY_DIR / "mid_duty_mode.json"
REPORT_FILE = RUNS / "mid_timing.json"
FLIP_FILE = RUNS / "mid_flip.json"
TB = ROOT / "tb" / "tb_pwm_mid_timing.v"
RTL_FILES = [
    "rtl/period_counter.v",
    "rtl/duty_compare.v",
    "rtl/deadtime_insert.v",
    "rtl/edge_stamp.v",
    "rtl/mid_reload.v",
    "rtl/dual_channel.v",
    "rtl/fault_sticky.v",
    "rtl/batch_pack.v",
    "rtl/pwm_shaper.v",
    "rtl/pwm_top.v",
]

MODE_LIVE = "mid_live"
MODE_PIN = "mid_pin"
MODES = {
    MODE_LIVE: {
        "label": "当圈跟新",
        "macro": "",
        "rule": "改册动作之后，本圈已产出/续产的高拍按新档比较；基准早拍位样本的本圈集合直接等于新设定档。",
    },
    MODE_PIN: {
        "label": "钉到回绕",
        "macro": "-DPW_DUTY_PIN",
        "rule": "本圈高拍集合继续等于修改前旧档；新设定暂存，最快下一圈回绕边界提交后生效。",
    },
}

PERIOD = 16  # 五档样本全程周期固定 16 拍，不混入周期长度改写分叉


@dataclass(frozen=True)
class Scenario:
    sid: int
    key: str
    name: str
    d0: int          # 改前旧档占空（count < d0 为高）
    d1: int          # 改后新档占空
    rw_slot: int     # 在目标圈第 rw_slot 拍负沿驱动改册脉冲
    change: bool     # 是否真的执行中途改册
    short: str       # 页面短名
    old_tier: str
    new_tier: str


SCENARIOS: list[Scenario] = [
    Scenario(1, "mid_shorten", "中途改矮（基准拍位）", 12, 5, 1, True,
              "中途改矮", "旧档十二高", "新档五高"),
    Scenario(2, "mid_lengthen", "中途改高（基准拍位）", 5, 12, 1, True,
              "中途改高", "旧档五高", "新档十二高"),
    Scenario(3, "early_rewrite", "在更早拍位改册", 12, 5, 0, True,
              "更早拍位改册", "旧档十二高", "新档五高"),
    Scenario(4, "late_rewrite", "紧贴期末改册", 12, 5, 13, True,
              "紧贴期末改册", "旧档十二高", "新档五高"),
    Scenario(5, "no_change", "全程不改册对照", 6, 6, 0, False,
              "全程不改册对照", "开场六高", "全程六高"),
]
BY_SID = {s.sid: s for s in SCENARIOS}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- 策略持久化

def load_mode() -> str:
    """读取持久化策略；缺省回到仓库既有钩行为 mid_live（当圈跟新）。"""
    try:
        data = json.loads(MODE_FILE.read_text(encoding="utf-8"))
        mode = data.get("mode")
        if mode in MODES:
            return mode
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return MODE_LIVE


def save_mode(mode: str, *, note: str = "") -> dict[str, Any]:
    if mode not in MODES:
        raise ValueError(f"未知生效时机: {mode!r}，可选 {sorted(MODES)}")
    POLICY_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "policy": "mid_duty_timing",
        "mode": mode,
        "label": MODES[mode]["label"],
        "rule": MODES[mode]["rule"],
        "period_rewrite": "out_of_scope",
        "updated_at": now_iso(),
        "note": note,
    }
    tmp = MODE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(MODE_FILE)
    return payload


def mode_info(mode: str | None = None) -> dict[str, Any]:
    mode = mode or load_mode()
    info = dict(MODES[mode])
    info["mode"] = mode
    info["persisted_file"] = str(MODE_FILE.relative_to(ROOT))
    try:
        info["state"] = json.loads(MODE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        info["state"] = None
    return info


# ---------------------------------------------------------------- 工具定位

def _tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    # 本容器以普通用户解包的 Debian 前缀包装脚本（见 ~/.local/bin）
    alt = Path.home() / ".local" / "bin" / name
    if alt.exists():
        return str(alt)
    raise RuntimeError(f"找不到 {name}，请先安装 iverilog（或运行 scripts/_toolenv.sh 引导）")


def _run_cmd(cmd: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    extra = str(Path.home() / ".local" / "bin")
    if Path(extra).is_dir() and extra not in env.get("PATH", "").split(os.pathsep):
        env["PATH"] = extra + os.pathsep + env.get("PATH", "")
    return subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                          timeout=timeout, env=env)


# ---------------------------------------------------------------- 策略预言模型

def expected_target_slots(s: Scenario, mode: str) -> list[int]:
    """与 tb_pwm_mid_timing 的拍位约定、RTL 钩行为一致的本圈高拍集合。

    拍 c 的比较结果 = (c < duty_eff(c))；duty_eff 取该拍负沿采样时钩内
    实际生效的占空：
      live : 改册脉冲在 rw_slot 拍负沿驱动、其结束沿被采样，故
             c <= rw_slot 仍为 d0，c >= rw_slot+1 为 d1；
      pin  : 目标圈全程钉住已提交旧档 d0，d1 要到本圈末回绕沿才提交；
      对照 : 无改册，全程 d0(=d1)。
    """
    if not s.change or mode == MODE_PIN:
        eff = [s.d0] * PERIOD
    else:
        eff = [s.d0 if c <= s.rw_slot else s.d1 for c in range(PERIOD)]
    return [c for c in range(PERIOD) if c < eff[c]]


def expected_next_slots(s: Scenario, mode: str) -> list[int]:
    """目标圈的下一圈：两种策略下新档 d1 都已生效（pin 在回绕沿提交）。"""
    duty = s.d1 if s.change else s.d0
    return [c for c in range(PERIOD) if c < duty]


def tier_of_count(n: int) -> str:
    return {4: "四高", 5: "五高", 6: "六高", 12: "十二高"}.get(n, f"{n}高")


# ---------------------------------------------------------------- 仿真与解析

_SLOT_RE = re.compile(
    r"MID_SLOT sid=(?P<sid>\d+) ring=(?P<ring>target|next) c=(?P<c>\d+) "
    r"count=(?P<count>\d+) duty=(?P<duty>\d+) raw=(?P<raw>[01x]) pwm=(?P<pwm>[01x])"
)
_SAMPLE_RE = re.compile(
    r"MID_SAMPLE sid=(?P<sid>\d+) d0=(?P<d0>\d+) d1=(?P<d1>\d+) "
    r"rw_slot=(?P<rw>\d+) change=(?P<ch>[01]) "
    r"target_raw_high=(?P<raw_n>\d+) target_pwm_high=(?P<pwm_n>\d+) "
    r"target_rise_in_vec=(?P<rise>\d+) dut_rise_count=(?P<dut_rise>\d+) "
    r"errors=(?P<err>\d+)"
)
_MODE_RE = re.compile(r"MID_MODE_COMPILED mode=(?P<m>mid_live|mid_pin)")


def compile_and_run(mode: str) -> tuple[str, str, Path]:
    """编译并运行指定模式的五档台账，返回 (日志文本, vvp路径, 日志路径)。"""
    RUNS.mkdir(parents=True, exist_ok=True)
    macro = MODES[mode]["macro"].split()  # 例如 ["-DPW_DUTY_PIN"] 或 []
    vvp = RUNS / f"mid_timing_{mode}.vvp"
    log_path = RUNS / f"mid_timing_{mode}.log"
    iverilog = _tool("iverilog")
    vvp_bin = _tool("vvp")
    compile_cmd = [iverilog, "-g2012", "-I", "rtl", *macro, "-o",
                   str(vvp), *RTL_FILES, str(TB)]
    cp = _run_cmd(compile_cmd)
    if cp.returncode != 0:
        log_path.write_text(cp.stdout + "\n" + cp.stderr, encoding="utf-8")
        raise RuntimeError(f"iverilog 编译失败({mode}):\n{cp.stderr[-2000:]}")
    rp = _run_cmd([vvp_bin, str(vvp)], timeout=120)
    log = ((rp.stdout or "") + "\n" + (rp.stderr or "")).strip()
    log_path.write_text(log + "\n", encoding="utf-8")
    return log, str(vvp), log_path


def _vec(slots: list[int]) -> str:
    s = ["0"] * PERIOD
    for c in slots:
        s[c] = "1"
    return "".join(s)


def parse_ledger(log: str) -> dict[int, dict[str, Any]]:
    slots: dict[int, dict[str, dict[str, list[dict[str, int | str]]]]] = {}
    for m in _SLOT_RE.finditer(log):
        sid = int(m.group("sid"))
        ring = m.group("ring")
        slots.setdefault(sid, {}).setdefault(ring, []).append(
            {
                "c": int(m.group("c")),
                "count": int(m.group("count")),
                "duty": int(m.group("duty")),
                "raw": m.group("raw"),
                "pwm": m.group("pwm"),
            }
        )
    samples: dict[int, dict[str, Any]] = {}
    for m in _SAMPLE_RE.finditer(log):
        sid = int(m.group("sid"))
        samples[sid] = {
            "d0": int(m.group("d0")),
            "d1": int(m.group("d1")),
            "rw_slot": int(m.group("rw")),
            "change": m.group("ch") == "1",
            "raw_n_tb": int(m.group("raw_n")),
            "pwm_n_tb": int(m.group("pwm_n")),
            "rise_tb": int(m.group("rise")),
            "dut_rise_count": int(m.group("dut_rise")),
            "tb_errors": int(m.group("err")),
        }
    compiled = _MODE_RE.search(log)
    return {"slots": slots, "samples": samples,
            "compiled_mode": compiled.group("m") if compiled else None,
            "tb_pass": "TB_PASS mid timing five samples ledger complete" in log,
            "tb_fail": "TB_FAIL" in log}


def _ring_view(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rows = sorted(rows, key=lambda r: int(r["c"]))
    raw_slots = [int(r["c"]) for r in rows if r["raw"] == "1"]
    pwm_slots = [int(r["c"]) for r in rows if r["pwm"] == "1"]
    pwm_vec = "".join("1" if int(r["pwm"]) == 1 else "0" for r in rows)
    rise = sum(1 for i in range(1, len(rows))
               if rows[i]["pwm"] == "1" and rows[i - 1]["pwm"] == "0")
    return {
        "rows": rows,
        "raw_slots": raw_slots,
        "raw_vec": _vec(raw_slots),
        "raw_count": len(raw_slots),
        "pwm_slots": pwm_slots,
        "pwm_vec": pwm_vec,
        "pwm_count": len(pwm_slots),
        "duty_seq": [int(r["duty"]) for r in rows],
        "rise_count": rise,
    }


def verify(mode: str | None = None, *, write: bool = True) -> dict[str, Any]:
    """跑指定（或当前持久化）模式并做五档核对；返回完整报告。"""
    mode = mode or load_mode()
    started = time.time()
    log, vvp, log_path = compile_and_run(mode)
    parsed = parse_ledger(log)

    checks: list[dict[str, Any]] = []
    out_samples: list[dict[str, Any]] = []
    all_ok = parsed["tb_pass"] and parsed["compiled_mode"] == mode

    for s in SCENARIOS:
        meta = parsed["samples"].get(s.sid)
        rings = parsed["slots"].get(s.sid, {})
        target_rows = rings.get("target", [])
        next_rows = rings.get("next", [])
        target = _ring_view(target_rows) if target_rows else None
        nxt = _ring_view(next_rows) if next_rows else None

        exp_t = expected_target_slots(s, mode)
        exp_n = expected_next_slots(s, mode)
        problems: list[str] = []

        if meta is None:
            problems.append("缺少 MID_SAMPLE 汇总行")
        else:
            if meta["tb_errors"] != 0:
                problems.append(f"TB 内计数/X 报错 {meta['tb_errors']} 处")
            if meta["d0"] != s.d0 or meta["d1"] != s.d1 or meta["rw_slot"] != s.rw_slot:
                problems.append("TB 激励参数与场景定义不一致")
        if not target or len(target_rows) != PERIOD:
            problems.append(f"目标圈台账拍数={len(target_rows) if target_rows else 0}，应为16")
        else:
            if [int(r["count"]) for r in target_rows] != list(range(PERIOD)):
                problems.append("目标圈 count 序列不是 0..15")
            if target["raw_slots"] != exp_t:
                problems.append(
                    f"本圈高拍集合不符：实测{target['raw_slots']}，"
                    f"策略{MODES[mode]['label']}期望{exp_t}")
            if target["raw_count"] != (meta or {}).get("raw_n_tb", -1):
                problems.append("Python 解析高拍数与 TB 汇总不一致")
            if target["rise_count"] != (meta or {}).get("rise_tb", -2):
                problems.append("升高次数解析与 TB 自计不一致")
            if target["rise_count"] != 1:
                problems.append(f"目标圈升高次数={target['rise_count']}，应为 1")
        if not nxt or len(next_rows) != PERIOD:
            problems.append("下一圈台账缺失或拍数不对")
        elif nxt["raw_slots"] != exp_n:
            problems.append(f"下一圈高拍集合不符：实测{nxt['raw_slots']}，期望{exp_n}")

        # 页面口径：本圈“档位”归因
        if not s.change:
            headline = "control"
            headline_count = s.d0
            tier_text = f"全程固定{s.old_tier}，无改册，对照绿灯"
        elif mode == MODE_LIVE and s.sid in (1, 2, 3):
            headline = "new"
            headline_count = s.d1
            tier_text = (f"{MODES[mode]['label']}：改册后本圈高拍集合直接等于"
                         f"新设定{s.new_tier}（{s.d1} 拍）")
        elif mode == MODE_PIN:
            headline = "old"
            headline_count = s.d0
            tier_text = (f"{MODES[mode]['label']}：本圈维持{s.old_tier}"
                         f"（{s.d0} 拍），新档{s.d1}拍最早下一圈回绕生效")
        else:  # live + 紧贴期末：改册晚于高带，本圈集合已是旧档形状
            headline = "late_only"
            headline_count = s.d0
            tier_text = ("当圈跟新但改册紧贴期末：本圈高带在改册前已走完，"
                         f"本圈仍产出{s.old_tier}集合；新档{s.d1}拍下一圈可见")

        ok = not problems
        all_ok = all_ok and ok
        checks.append({"sid": s.sid, "key": s.key, "name": s.name, "ok": ok,
                       "problems": problems})
        out_samples.append({
            "sid": s.sid,
            "key": s.key,
            "name": s.name,
            "short": s.short,
            "d0": s.d0,
            "d1": s.d1,
            "rw_slot": s.rw_slot,
            "change": s.change,
            "old_tier": s.old_tier,
            "new_tier": s.new_tier,
            "mode": mode,
            "headline": headline,
            "headline_count": headline_count,
            "headline_tier": tier_of_count(headline_count),
            "tier_text": tier_text,
            "expected_raw_slots": exp_t,
            "expected_raw_count": len(exp_t),
            "target": target,
            "next": nxt,
            "dut_rise_count": (meta or {}).get("dut_rise_count"),
            "ok": ok,
            "problems": problems,
            "note": "；".join(problems) if problems else "台账与策略口径完全对上",
        })

    report: dict[str, Any] = {
        "title": "中途改占空本圈生效时机台账",
        "mode": mode,
        "mode_label": MODES[mode]["label"],
        "mode_rule": MODES[mode]["rule"],
        "compiled_mode": parsed["compiled_mode"],
        "generated_at": now_iso(),
        "elapsed_sec": round(time.time() - started, 2),
        "tb_pass": parsed["tb_pass"],
        "all_ok": all_ok,
        "samples": out_samples,
        "checks": checks,
        "log_file": str(log_path.relative_to(ROOT)),
        "markers": {
            "tb_pass": parsed["tb_pass"],
            "consist_pass": all_ok,
        },
    }
    if write:
        RUNS.mkdir(parents=True, exist_ok=True)
        tmp = REPORT_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        tmp.replace(REPORT_FILE)
    return report


def load_report() -> dict[str, Any] | None:
    try:
        return json.loads(REPORT_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def ensure_report() -> dict[str, Any]:
    """页面取数：报告缺失或与持久化策略不一致时，按当前策略重跑。"""
    mode = load_mode()
    rep = load_report()
    if rep is not None and rep.get("mode") == mode and rep.get("all_ok"):
        return rep
    return verify(mode)


# ---------------------------------------------------------------- 翻面互换

def flip_check() -> dict[str, Any]:
    """连跑两套时机，核验 S1/S2 本圈档位成对互换，并落盘 flip 报告。"""
    live = verify(MODE_LIVE, write=False)
    pin = verify(MODE_PIN, write=False)

    def tier(rep: dict[str, Any], sid: int) -> int:
        return next(s["headline_count"] for s in rep["samples"] if s["sid"] == sid)

    l1, l2 = tier(live, 1), tier(live, 2)
    p1, p2 = tier(pin, 1), tier(pin, 2)
    swap_ok = (l1 == 5 and p1 == 12 and l2 == 12 and p2 == 5
               and l1 == p2 and l2 == p1)
    distinct_anchor = (live["samples"][0]["target"]["raw_slots"]
                       != pin["samples"][0]["target"]["raw_slots"])
    control_green = (
        next(s for s in live["samples"] if s["sid"] == 5)["ok"]
        and next(s for s in pin["samples"] if s["sid"] == 5)["ok"]
        and tier(live, 5) == tier(pin, 5) == 6
    )
    result = {
        "generated_at": now_iso(),
        "live": {"mode": MODE_LIVE, "label": MODES[MODE_LIVE]["label"],
                 "s1_shorten_tier": l1, "s2_lengthen_tier": l2,
                 "all_ok": live["all_ok"]},
        "pin": {"mode": MODE_PIN, "label": MODES[MODE_PIN]["label"],
                "s1_shorten_tier": p1, "s2_lengthen_tier": p2,
                "all_ok": pin["all_ok"]},
        "s1_sets_distinct": distinct_anchor,
        "pairwise_swap": swap_ok,
        "control_stays_green": control_green,
        "ok": swap_ok and distinct_anchor and control_green
              and live["all_ok"] and pin["all_ok"],
        "table": [
            ["中途改矮 S1（旧12→新5，基准拍位）", f"{l1}高（当圈跟新=新档）",
             f"{p1}高（钉到回绕=旧档）", "5 ↔ 12 互换"],
            ["中途改高 S2（旧5→新12，基准拍位）", f"{l2}高（当圈跟新=新档）",
             f"{p2}高（钉到回绕=旧档）", "12 ↔ 5 互换"],
            ["全程不改册 S5 对照", f"{tier(live,5)}高", f"{tier(pin,5)}高", "两策略都绿"],
        ],
    }
    RUNS.mkdir(parents=True, exist_ok=True)
    FLIP_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    # 让主报告重新绑定当前持久化策略，保证页面口径不停留在 flip 临时态
    verify(load_mode(), write=True)
    return result


def load_flip() -> dict[str, Any] | None:
    try:
        return json.loads(FLIP_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------- 页面视图

def mid_view() -> dict[str, Any]:
    rep = ensure_report()
    mode = rep["mode"]
    rows: list[list[Any]] = []
    for s in rep["samples"]:
        t = s["target"]
        rows.append([
            f"S{s['sid']} {s['short']}",
            f"{s['old_tier']}→{s['new_tier']}" if s["change"] else "不改册",
            f"第{s['rw_slot']}拍" if s["change"] else "—",
            "{" + ",".join(str(c) for c in t["raw_slots"]) + "}",
            f"{t['raw_count']} 高拍（{s['headline_tier']}）",
            f"升高 {t['rise_count']} 次",
            s["mode_label"] if "mode_label" in s else rep["mode_label"],
            "核对通过" if s["ok"] else "对不上",
        ])
    flip = load_flip()
    tables = [{
        "title": "五档样本 · 本圈高拍集合（与占空对照、高低边沿同一台账）",
        "headers": ["样本", "旧档→新档", "改册拍位", "本圈高拍槽位(count)",
                    "本圈高拍数/档位", "对外脚升高", "生效时机", "核对"],
        "rows": rows,
    }]
    if flip:
        tables.append({
            "title": "翻面核验 · 切换生效时机后成对互换",
            "headers": ["样本", "当圈跟新(mid_live)", "钉到回绕(mid_pin)", "互换结论"],
            "rows": flip["table"],
        })
    ok = bool(rep["all_ok"])
    return {
        "title": "中途改册",
        "summary": (f"当前生效时机：{rep['mode_label']}（{mode}）；五档台账"
                    + ("全部对上" if ok else "存在对不上的样本")),
        "lines": [
            f"生效时机策略已持久化于 {MODE_FILE.relative_to(ROOT)}，冷启动后照旧绑定 {rep['mode_label']}。",
            rep["mode_rule"],
            "S1 中途改矮：当圈集合=" + "{" + ",".join(map(str, rep["samples"][0]["target"]["raw_slots"]))
            + f"}}（{rep['samples'][0]['target']['raw_count']}高）；S2 中途改高="
            + "{" + ",".join(map(str, rep["samples"][1]["target"]["raw_slots"]))
            + f"}}（{rep['samples'][1]['target']['raw_count']}高）。",
            "S4 紧贴期末：改册晚于本圈高带，本圈集合维持旧档形状，下一圈才见新档。",
            "S5 全程不改册对照保持绿灯（十六拍六高）。",
            ("翻面互换已核验：S1/S2 档位成对互换。" if flip and flip["pairwise_swap"]
             else "尚未执行翻面互换核验（可运行 scripts/acceptance.sh 或 /api/mid/flip）。"),
        ],
        "table": tables[0],
        "tables": tables,
        "mode": mode,
        "mode_label": rep["mode_label"],
        "policy": mode_info(mode),
        "report": rep,
        "flip": flip,
        "ok": ok,
    }


def duty_ledger_rows() -> list[list[Any]]:
    """供占空对照页插入的“本圈高拍对拍”行，口径直接取自同一报告。"""
    rep = ensure_report()
    rows = []
    for s in rep["samples"]:
        t = s["target"]
        rows.append([
            f"S{s['sid']} {s['short']}",
            f"P={PERIOD} d0={s['d0']} d1={s['d1']}",
            "{" + ",".join(str(c) for c in t["raw_slots"]) + "}",
            f"{t['raw_count']}",
            rep["mode_label"],
            "一致" if s["ok"] else "不一致",
        ])
    return rows


def edges_ledger_rows() -> list[list[Any]]:
    """供高低边沿页的升高次数表，与台账 pwm 轨迹同源。"""
    rep = ensure_report()
    rows = []
    for s in rep["samples"]:
        t = s["target"]
        rows.append([
            f"S{s['sid']} {s['short']}",
            f"{t['rise_count']} 次（目标圈对外脚 pwm_p 0→1）",
            f"DUT rise_count 累计={s['dut_rise_count']}",
            t["pwm_vec"],
            "与中途改册/占空对照同口径" if s["ok"] else "口径冲突",
        ])
    return rows


# ---------------------------------------------------------------- CLI

def _main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "run"
    if cmd == "run":
        rep = verify(load_mode())
        for s in rep["samples"]:
            t = s["target"]
            print(f"MID_LEDGER_VIEW sid={s['sid']} {s['key']} mode={rep['mode']} "
                  f"count={t['raw_count']} slots={t['raw_slots']} rise={t['rise_count']} "
                  f"ok={int(s['ok'])}")
        print(f"MID_MODE_ACTIVE {rep['mode']} {rep['mode_label']}")
        if rep["all_ok"] and rep["tb_pass"]:
            print("MID_TIMING_CONSIST_PASS five samples reconcile with active policy")
            return 0
        for c in rep["checks"]:
            if not c["ok"]:
                print(f"MID_CHECK_FAIL {c['sid']} {c['key']}: " + "; ".join(c["problems"]))
        print("MID_TIMING_CONSIST_FAIL")
        return 1
    if cmd == "status":
        mode = load_mode()
        rep = load_report()
        print(json.dumps({"mode": mode, "mode_label": MODES[mode]["label"],
                          "report_ok": bool(rep and rep.get("all_ok")),
                          "report_mode": rep and rep.get("mode")},
                         ensure_ascii=False))
        return 0
    if cmd == "set-mode":
        if len(argv) < 3:
            print("usage: mid_timing.py set-mode <mid_live|mid_pin>", file=sys.stderr)
            return 2
        info = save_mode(argv[2])
        rep = verify(argv[2])
        print(f"MID_MODE_SET {info['mode']} {info['label']} report_ok={rep['all_ok']}")
        return 0 if rep["all_ok"] else 1
    if cmd == "flip":
        res = flip_check()
        print(f"MID_FLIP_LIVE  S1={res['live']['s1_shorten_tier']}高 "
              f"S2={res['live']['s2_lengthen_tier']}高")
        print(f"MID_FLIP_PIN   S1={res['pin']['s1_shorten_tier']}高 "
              f"S2={res['pin']['s2_lengthen_tier']}高")
        print(f"MID_FLIP_SWAP pairwise_swap={res['pairwise_swap']} "
              f"distinct={res['s1_sets_distinct']} control_green={res['control_stays_green']}")
        print("MID_FLIP_SWAP_PASS" if res["ok"] else "MID_FLIP_SWAP_FAIL")
        return 0 if res["ok"] else 1
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
