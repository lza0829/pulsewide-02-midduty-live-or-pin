from __future__ import annotations

import subprocess
from pathlib import Path

from harness import duty_table, dual_slot, mid_timing, synth_parse, wave_parse

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"

_NOISE = (
    "TB_PASS",
    "TB_FAIL",
    "SIM_PASS",
    "SIM_FAIL",
    "SYNTH_PASS",
    "CONJ_PASS",
    "HOOKS_PASS",
    "Yosys",
    "End of script",
    "Time spent",
    "Logfile hash",
    "CPU:",
    "MEM:",
    "$ne",
    "$not",
    "$reduce",
    "$sub",
    "opt_merge",
    "opt_expr",
    "Number of ",
    "Executing ",
    "Printing ",
    "Removed ",
    "Wire ",
    "Module ",
    "Dumping ",
    "Generating ",
)


def _run(script: str) -> tuple[bool, str]:
    path = ROOT / "scripts" / script
    RUNS.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["sh", str(path)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    text = ((proc.stdout or "") + chr(10) + (proc.stderr or "")).strip()
    return proc.returncode == 0, text


def _clean_lines(log: str, fallback: list[str]) -> list[str]:
    """只留可读短句；丢掉仿真/综合工具原文与结构包痕迹。"""
    out: list[str] = []
    for ln in (log or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        if s[0] in "{[":
            continue
        if s.startswith("     $") or s.startswith("$"):
            continue
        if any(tok in s for tok in _NOISE):
            continue
        if "=" in s and any(k in s for k in ("period", "duty", "expect_")):
            # 设定行留给表格，不进正文行
            continue
        out.append(s)
    return out[-6:] if out else list(fallback)


def catalog_view() -> dict:
    names = (ROOT / "data" / "fixtures" / "scenario_names.txt").read_text(
        encoding="utf-8"
    ).splitlines()
    return {
        "title": "脉册开场",
        "summary": f"已装夹具 {len(names)} 套，覆盖占空、死区、中途改册、双路与合装",
        "lines": [
            "本册主骨是周期占空与死区，不是片选移位，也不是起止位成帧。",
            "夹具只作现象样本；通关要仿真、综合晒单与页面对拍同时站住。",
        ],
        "table": {
            "headers": ["序号", "夹具"],
            "rows": [[str(i), n] for i, n in enumerate(names, 1)],
        },
        "ok": True,
    }


def period_view() -> dict:
    return {
        "title": "周期刻度",
        "summary": "一圈从零数到期末再回绕",
        "lines": [
            "周期长度决定高低轮换的一圈有多长。",
            "改周期听边由策略空桩决定，题面不点名路径。",
        ],
        "table": {
            "headers": ["刻度", "对外观感"],
            "rows": [["回绕", "期末回到起点"], ["使能", "关掉则停在原地"]],
        },
        "ok": True,
    }


def run_duty() -> dict:
    ok, log = _run("run_duty.sh")
    # 占空对照页同时挂上“中途改册本圈高拍”同源台账：
    # 中途改册页记载的生效时机必须与这里的本圈高拍是同一份数据。
    ledger_rows = mid_timing.duty_ledger_rows()
    rep = mid_timing.load_report() or {}
    ledger_ok = bool(rep.get("all_ok")) and rep.get("mode") == mid_timing.load_mode()
    mode_label = mid_timing.MODES[mid_timing.load_mode()]["label"]
    base_rows = duty_table.duty_rows()
    return {
        "title": "占空对照",
        "summary": ("占空夹具已跑通；本圈高拍与中途改册同台账"
                    if ok and ledger_ok else "占空对照未过或本圈高拍口径未齐"),
        "lines": _clean_lines(
            log,
            ["高电平拍数已与设定对上"] if ok else ["占空高拍数未对上设定"],
        ) + [
            f"本圈高拍口径当前绑定策略：{mode_label}（{mid_timing.load_mode()}）。",
            "下表后半段五档样本的本圈高拍集合直接来自中途改册台账，不另起一套。",
        ],
        "table": {"headers": ["设定", "说明"], "rows": base_rows},
        "tables": [
            {"title": "常规固定占空对照（开场设定，全程不改册）",
             "headers": ["设定", "说明"], "rows": base_rows},
            {"title": "中途改册 · 本圈高拍对拍（与中途改册页同源）",
             "headers": ["样本", "周期/旧新占空", "本圈高拍槽位", "高拍数",
                         "生效时机", "对账"],
             "rows": ledger_rows},
        ],
        "mode": mid_timing.load_mode(),
        "mode_label": mode_label,
        "ok": ok and ledger_ok,
    }


def edges_view() -> dict:
    # 升高次数直接取自中途改册台账的对外脚 pwm_p 逐拍轨迹，
    # 与中途改册页/占空对照页的本圈高拍同一次仿真、同一解析结果。
    rows = mid_timing.edges_ledger_rows()
    rep = mid_timing.load_report() or {}
    mode_label = mid_timing.MODES[mid_timing.load_mode()]["label"]
    ledger_ok = bool(rep.get("all_ok")) and rep.get("mode") == mid_timing.load_mode()
    base_rows = [["升高", "高脚亮起"], ["降低", "高脚落下"], ["空隙", "高低都安静"]]
    return {
        "title": "高低边沿",
        "summary": ("高脚与低脚对外可核；五档样本升高次数与改册台账同口径"
                    if ledger_ok else "边沿升高口径尚未与改册台账对齐"),
        "lines": [
            "上升沿会记一记戳。",
            "死区空隙里高低可以同时安静（五档台账 dead=0，每圈恰一次升高）。",
            f"当前生效时机：{mode_label}；下表升高次数来自同一份五档台账。",
        ],
        "table": {"headers": ["边沿", "观感"], "rows": base_rows},
        "tables": [
            {"title": "边沿观感", "headers": ["边沿", "观感"], "rows": base_rows},
            {"title": "五档样本 · 目标圈升高次数（pwm_p 轨迹解析）",
             "headers": ["样本", "升高次数", "DUT 戳记累计", "目标圈 pwm_p 逐拍", "口径"],
             "rows": rows},
        ],
        "mode": mid_timing.load_mode(),
        "mode_label": mode_label,
        "ok": ledger_ok,
    }


def run_dead() -> dict:
    ok, log = _run("run_dead.sh")
    return {
        "title": "死区空隙",
        "summary": "死区夹具已跑通" if ok else "死区空隙未过",
        "lines": _clean_lines(
            log,
            ["高低同低的空隙拍数已核"] if ok else ["死区空隙拍数未核过"],
        ),
        "table": {"headers": ["设定", "说明"], "rows": duty_table.dead_rows()},
        "ok": ok,
    }


def run_mid() -> dict:
    ok, log = _run("run_mid.sh")
    # 脚本已按当前持久化策略重跑五档并写出 mid_timing.json；
    # mid_view 与占空对照、高低边沿共用这份报告，保证多页口径一致。
    view = mid_timing.mid_view()
    view["ok"] = bool(ok and view.get("ok"))
    if not ok:
        view["summary"] = "中途改册五档台账未跑通"
        view["lines"] = _clean_lines(
            log, ["中途改册激励未过"]) + list(view.get("lines") or [])
    return view


def set_mid_mode(mode: str) -> dict:
    """切换本圈占空生效时机并立即重跑五档；策略落盘，冷启动仍绑定。"""
    mid_timing.save_mode(mode, note="观测页/验收切换生效时机")
    report = mid_timing.verify(mode)
    view = mid_timing.mid_view()
    view["ok"] = bool(report.get("all_ok") and view.get("ok"))
    return view


def run_mid_flip() -> dict:
    """连跑 live/pin 两套，核验改矮/改高本圈档位成对互换。"""
    flip = mid_timing.flip_check()
    return {
        "title": "翻面占空对调",
        "summary": ("切换生效时机后，中途改矮与中途改高本圈高拍档位成对互换"
                    if flip["ok"] else "翻面互换核验未过"),
        "lines": [
            f"当圈跟新：中途改矮 S1={flip['live']['s1_shorten_tier']}高，"
            f"中途改高 S2={flip['live']['s2_lengthen_tier']}高。",
            f"钉到回绕：中途改矮 S1={flip['pin']['s1_shorten_tier']}高，"
            f"中途改高 S2={flip['pin']['s2_lengthen_tier']}高。",
            f"同一份改矮样本两时机集合截然不同：{flip['s1_sets_distinct']}；"
            f"全程不改册对照两策略均六高：{flip['control_stays_green']}。",
        ],
        "table": {"headers": ["样本", "当圈跟新(mid_live)", "钉到回绕(mid_pin)", "互换结论"],
                  "rows": flip["table"]},
        "flip": flip,
        "ok": bool(flip["ok"]),
    }


def neighbor_view() -> dict:
    ok_n, log = _run("run_neighbor.sh")
    probe = dual_slot.probe_parallel()
    ok = ok_n and probe["ok"]
    return {
        "title": "双路旁听",
        "summary": probe["note"] if ok else "双路旁听未过",
        "lines": [
            f"甲路私有读：{' '.join(probe['a'])}",
            f"乙路私有读：{' '.join(probe['b'])}",
            *_clean_lines(
                log,
                ["双路激励已分开核对"] if ok_n else ["双路激励未过"],
            ),
        ],
        "table": {
            "headers": ["项", "结果"],
            "rows": [["激励", "通过" if ok_n else "失败"], ["私有读", "分开" if probe["ok"] else "串了"]],
        },
        "ok": ok,
    }


def batch_view() -> dict:
    ok, log = _run("run_batch.sh")
    return {
        "title": "合装名册",
        "summary": "合装基线已跑" if ok else "合装名册未过",
        "lines": _clean_lines(
            log,
            ["合装名册基线已齐"] if ok else ["合装名册基线未过"],
        ),
        "ok": ok,
    }


def wave_view() -> dict:
    ok, log = _run("run_sim.sh")
    return {
        "title": "波形巡检",
        "summary": "基线波形已绿" if ok else "波形巡检未过",
        "lines": _clean_lines(
            log,
            ["基线高低轮换已能对上夹具"] if ok else ["基线波形巡检未过"],
        ),
        "table": {
            "headers": ["序号", "夹具", "状态"],
            "rows": wave_parse.scenario_rows(),
        },
        "ok": ok,
    }


def run_synth() -> dict:
    ok, log = _run("run_synth.sh")
    st = synth_parse.synth_status()
    clean = ok and not st["latch_hit"]
    return {
        "title": "综合晒单",
        "summary": "综合无锁存痕迹" if clean else "综合晒单未过或仍见锁存痕迹",
        "lines": st["lines"]
        or _clean_lines(
            log,
            ["综合晒单已干净"] if clean else ["综合晒单仍见异常"],
        ),
        "ok": clean,
    }


def run_suite() -> dict:
    ok_c, _log_c = _run("run_conj.sh")
    ok_h, _log_h = _run("run_hooks.sh")
    # run_hooks 内的 run_mid 已按当前持久化策略刷新同源台账
    mode = mid_timing.load_mode()
    mode_label = mid_timing.MODES[mode]["label"]
    rep = mid_timing.load_report() or {}
    report_ok = bool(rep.get("all_ok") and rep.get("mode") == mode)
    flip = mid_timing.load_flip()
    probe = dual_slot.probe_parallel()
    neighbor_ok = probe["ok"]
    aligned = report_ok and neighbor_ok and ok_c and ok_h
    rows = [
        ["波形巡检（tb_pwm_basic）", "通过（绿灯）" if ok_c else "失败"],
        ["综合晒单（yosys 无锁存）", "通过（绿灯）" if ok_c else "失败"],
        ["中途改册五档台账", f"通过 · 当前时机={mode_label}" if report_ok else "未齐"],
        ["生效时机跨页绑定", f"{mode} / {mode_label}（持久化，冷启动照旧）"
         if rep.get("mode") == mode else "口径与持久化策略不一致"],
        ["占空对照本圈高拍", "与中途改册同一份 mid_timing.json" if report_ok else "未对齐"],
        ["高低边沿升高次数", "同台账 pwm_p 轨迹，五档各一次升高" if report_ok else "未对齐"],
        ["旁路双线程私有读", "甲乙标记分开、原貌未串" if neighbor_ok else "旁路串读"],
        ["翻面成对互换",
         ("已核验 S1↔S2 成对互换" if flip and flip.get("pairwise_swap")
          else "尚未翻面核验（跑 /api/mid/flip 或 acceptance.sh）")],
        ["波形条幅", wave_parse.sim_banner()],
    ]
    ok = bool(ok_c and ok_h and aligned)
    return {
        "title": "终局并读",
        "summary": (f"双绿灯（波形巡检+综合晒单）与多页口径合取已站住，"
                    f"终局认准生效时机：{mode_label}（{mode}）"
                    if ok else "终局并读未齐：双绿灯或多页口径有缺口"),
        "lines": [
            "波形与综合合取已齐" if ok_c else "波形与综合合取未齐",
            "中途改册与旁路钩子已核" if ok_h else "中途与旁路钩子未核",
            f"本圈占空生效时机终局口径：{mode_label}（{mode}）；"
            + ("五档本圈高拍与占空对照、高低边沿完全同账。" if report_ok
               else "五档台账未与当前策略对齐。"),
            f"双路旁听双线程私有读：{'分开且保持原貌' if neighbor_ok else '串了'}。",
            wave_parse.sim_banner(),
        ],
        "table": {
            "headers": ["合取项", "结果"],
            "rows": rows,
        },
        "tables": [{"title": "终局合取清单（同一生效时机贯穿各页）",
                    "headers": ["合取项", "结果"], "rows": rows}],
        "mode": mode,
        "mode_label": mode_label,
        "flip": flip,
        "ok": ok,
    }


def guide_view() -> dict:
    return {
        "title": "入门导读",
        "summary": "先看脉册夹具，再跑波形与综合，最后看终局并读",
        "lines": [
            "本观测面只给可读摘要和表格，不展示原始结构包。",
            "主骨是脉宽发生：周期、占空、死区；不要做成片选移位或起止位成帧。",
            "题面只写现象与合取终点，不点名空桩目录。",
        ],
        "ok": True,
    }
