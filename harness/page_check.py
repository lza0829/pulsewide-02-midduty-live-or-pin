#!/usr/bin/env python3 -I
"""合取验收的页面口径检查：对运行中的观测栈逐页核对同一生效时机。

用法：python3 -I harness/page_check.py [api_base] [web_base]
默认：http://127.0.0.1:13300  http://127.0.0.1:8300（web 可选，不通则跳过）

检查项对应题面合取要求：
  - 五档样本在 /api/mid 全部核对通过，且本圈高拍数符合当前持久化策略；
  - /api/duty 的本圈高拍对拍表与 /api/mid 同源同数；
  - /api/edges 的升高次数与台账 pwm 轨迹一致（每档目标圈一次升高）；
  - /api/neighbor 旁路双线程私有读保持分开、标记原貌；
  - /api/wave 波形巡检绿灯、/api/synth 综合晒单绿灯，缺一不可；
  - /api/suite 终局并读 ok，且认准的 mode 与持久化策略、mid 报告一致；
  - 若 web 端口在听，8300 反代 /api 与静态首页同样可用。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXPECTED = {
    "mid_live": {1: 5, 2: 12, 3: 5, 4: 12, 5: 6},
    "mid_pin":  {1: 12, 2: 5, 3: 12, 4: 12, 5: 6},
}
MODE_LABEL = {"mid_live": "当圈跟新", "mid_pin": "钉到回绕"}

failures: list[str] = []
passes: list[str] = []


def check(cond: bool, ok_msg: str, fail_msg: str) -> None:
    if cond:
        passes.append(ok_msg)
        print(f"  PASS  {ok_msg}")
    else:
        failures.append(fail_msg)
        print(f"  FAIL  {fail_msg}")


def call(base: str, method: str, path: str, body: dict | None = None,
         timeout: int = 300) -> dict:
    url = base.rstrip("/") + path
    data = None
    headers = {"Content-Type": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:13300"
    web = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8300"
    print(f"合取页面口径检查：api={api} web={web}")

    # 0. 健康与持久化策略
    health = call(api, "GET", "/api/health", timeout=15)
    check(health.get("ok") is True, "控制面健康", "控制面健康检查失败")

    policy = call(api, "GET", "/api/policy/mode", timeout=15)
    mode = policy.get("mode")
    check(mode in EXPECTED, f"持久化生效时机合法：{mode}（{policy.get('mode_label')}）",
          f"策略 mode 非法：{mode!r}")
    mode_file = ROOT / "data" / "policy" / "mid_duty_mode.json"
    file_mode = None
    if mode_file.exists():
        file_mode = json.loads(mode_file.read_text(encoding="utf-8")).get("mode")
    check(file_mode == mode, f"策略文件与接口一致（{file_mode}）",
          f"策略文件 {file_mode} 与接口 {mode} 不一致（冷启动绑定会错位）")

    # 1. 中途改册页五档
    mid = call(api, "POST", "/api/mid", {}, timeout=300)
    check(mid.get("ok") is True, "中途改册页整体绿灯（五档全部核对通过）",
          "中途改册页 ok=false")
    check(mid.get("mode") == mode, f"中途改册页认准 {mode}",
          f"中途改册页 mode={mid.get('mode')} 与持久化 {mode} 不一致")
    rep = mid.get("report") or {}
    samples = {s["sid"]: s for s in rep.get("samples", [])}
    check(set(samples) == {1, 2, 3, 4, 5}, "五档样本齐全（改矮/改高/更早/贴末/对照）",
          f"样本不全：{sorted(samples)}")
    for sid in (1, 2, 3, 4, 5):
        s = samples.get(sid)
        if not s:
            continue
        exp_n = EXPECTED[mode][sid]
        check(s["target"]["raw_count"] == exp_n and s["ok"],
              f"S{sid} {s['short']} 本圈高拍={s['target']['raw_count']} 符合 {mode} 期望 {exp_n}，集合={s['target']['raw_slots']}",
              f"S{sid} 实测 {s['target']['raw_count']} 高拍/ok={s['ok']}，期望 {exp_n}；problems={s.get('problems')}")
        check(s["target"]["rise_count"] == 1,
              f"S{sid} 目标圈升高 1 次",
              f"S{sid} 升高次数={s['target']['rise_count']}")
    # 同一份改矮样本两时机集合必须截然不同（用 flip 报告的双模式证据）
    flip = mid.get("flip") or {}
    if flip:
        check(flip.get("s1_sets_distinct") is True,
              "同一份中途改矮样本在两时机下本圈集合截然不同",
              "flip 报告缺少 S1 两时机集合互异证据")
        check(flip.get("pairwise_swap") is True,
              "翻面后 S1 改矮 / S2 改高 档位成对互换",
              "翻面成对互换未成立")
        check(flip.get("control_stays_green") is True,
              "全程不改册对照两策略均保持六高绿灯",
              "不改册对照未保持绿灯")

    # 2. 占空对照页同源
    duty = call(api, "POST", "/api/duty", {}, timeout=300)
    check(duty.get("ok") is True, "占空对照页绿灯（常规夹具 + 本圈对拍）",
          "占空对照页 ok=false")
    duty_tables = duty.get("tables") or []
    ledger_table = next((t for t in duty_tables if "同源" in (t.get("title") or "")), None)
    check(ledger_table is not None and len(ledger_table["rows"]) == 5,
          "占空对照页挂出五档本圈高拍对拍表",
          "占空对照页缺少五档同源对拍表")
    if ledger_table:
        for row in ledger_table["rows"]:
            sid = int(row[0].split()[0][1:])
            s = samples.get(sid)
            slots_text = "{" + ",".join(str(c) for c in s["target"]["raw_slots"]) + "}"
            check(row[2] == slots_text and int(row[3]) == s["target"]["raw_count"]
                  and row[4] == MODE_LABEL[mode] and row[5] == "一致",
                  f"占空对照 S{sid} 与中途改册同集合同口径（{row[2]} / {row[3]}高）",
                  f"占空对照 S{sid} 行 {row} 与台账 {slots_text}/{s['target']['raw_count']} 对不上")

    # 3. 高低边沿页同口径
    edges = call(api, "GET", "/api/edges", timeout=120)
    check(edges.get("ok") is True, "高低边沿页绿灯（升高次数已与台账对齐）",
          "高低边沿页 ok=false")
    edge_table = next((t for t in (edges.get("tables") or [])
                       if "升高次数" in (t.get("title") or "")), None)
    check(edge_table is not None and len(edge_table["rows"]) == 5,
          "高低边沿页挂出五档升高次数表", "高低边沿页缺少五档升高次数表")
    if edge_table:
        for row in edge_table["rows"]:
            sid = int(row[0].split()[0][1:])
            s = samples.get(sid)
            check(row[1].startswith("1 次") and row[3] == s["target"]["pwm_vec"],
                  f"边沿页 S{sid} 升高次数/pwm 轨迹与台账一致（{row[1]}）",
                  f"边沿页 S{sid} 行 {row} 与台账 pwm_vec={s['target']['pwm_vec']} 不一致")

    # 4. 双路旁听：旁路未执行改册那一路不受牵连，双线程私有读原貌
    neighbor = call(api, "POST", "/api/neighbor", {}, timeout=300)
    check(neighbor.get("ok") is True, "双路旁听页绿灯（激励分开 + 私有读分开）",
          "双路旁听页 ok=false")
    ntable = {r[0]: r[1] for r in (neighbor.get("table") or {}).get("rows", [])}
    check(ntable.get("私有读") == "分开", "双线程私有读取甲乙标记保持原貌、未串",
          f"私有读结果异常：{ntable}")
    marks_a = (ROOT / "data" / "fixtures" / "slot_a_line" / "marks.txt").read_text().split()
    marks_b = (ROOT / "data" / "fixtures" / "slot_b_line" / "marks.txt").read_text().split()
    check(marks_a == ["A_HIGH", "A_LOW"] and marks_b == ["B_HIGH", "B_LOW"],
          "旁路标记文件原貌未被改册逻辑牵连",
          f"旁路标记被改动：A={marks_a} B={marks_b}")

    # 5. 双绿灯：波形巡检 + 综合晒单
    wave = call(api, "POST", "/api/wave", {}, timeout=300)
    check(wave.get("ok") is True, "波形巡检绿灯", f"波形巡检未过：{wave.get('summary')}")
    synth = call(api, "POST", "/api/synth", {}, timeout=300)
    check(synth.get("ok") is True, "综合晒单绿灯（无锁存痕迹）",
          f"综合晒单未过：{synth.get('summary')}")

    # 6. 终局并读认准同一时机
    suite = call(api, "POST", "/api/suite", {}, timeout=300)
    check(suite.get("ok") is True, "终局并读合取绿灯", f"终局并读 ok=false：{suite.get('summary')}")
    check(suite.get("mode") == mode, f"终局并读认准同一策略 {mode}",
          f"终局 mode={suite.get('mode')} 与当前 {mode} 不一致")
    suite_rows = {r[0]: r[1] for r in suite.get("table", {}).get("rows", [])}
    check("通过（绿灯）" in suite_rows.get("波形巡检（tb_pwm_basic）", ""),
          "终局表内波形巡检为绿灯", "终局表波形巡检非绿")
    check("通过（绿灯）" in suite_rows.get("综合晒单（yosys 无锁存）", ""),
          "终局表内综合晒单为绿灯", "终局表综合晒单非绿")
    check(mode in suite_rows.get("生效时机跨页绑定", ""),
          "终局表记载的生效时机与持久化策略同套", "终局表未绑定当前策略")

    # 7. 观测页 web 端口（可选）
    try:
        with urllib.request.urlopen(web + "/", timeout=10) as r:
            html = r.read().decode("utf-8", "replace")
        check(r.status == 200 and '<div id="root"></div>' in html,
              f"观测页 {web} 首页可访问且挂载点存在", f"观测页首页异常 status={r.status}")
        proxied = call(web, "GET", "/api/policy/mode", timeout=15)
        check(proxied.get("mode") == mode, "8300 反代 /api 口径与控制面一致",
              "web 反代 /api/policy/mode 口径不一致")
    except (urllib.error.URLError, OSError) as e:
        print(f"  SKIP  观测页 {web} 未在监听（{e}）；API 口径检查已全部完成")

    print(f"\n合取检查结果：{len(passes)} 通过，{len(failures)} 失败")
    if failures:
        print("失败项：")
        for f in failures:
            print("  - " + f)
        return 1
    print("PAGE_CONJ_CHECK_PASS 多页口径与双绿灯同时站住，且认准同一生效时机")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
