"""脉宽控制面：只回 title/summary/lines/table/report，禁止把原始结构包甩给页面。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from harness import mid_timing, suite

app = FastAPI(title="脉宽", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 允许穿过 ui_only 给观测页的结构化字段（仍是可读摘要/表格，不含工具原文）
_UI_EXTRA = ("tables", "mode", "mode_label", "policy", "flip")


def ui_only(payload: dict) -> dict:
    out: dict[str, Any] = {
        "title": payload.get("title") or "",
        "summary": payload.get("summary") or "",
        "lines": list(payload.get("lines") or []),
    }
    if payload.get("table") is not None:
        out["table"] = payload["table"]
    if payload.get("report"):
        out["report"] = payload["report"]
    for key in _UI_EXTRA:
        if key in payload and payload[key] is not None:
            out[key] = payload[key]
    if "ok" in payload:
        out["ok"] = bool(payload["ok"])
    return out


class ModeIn(BaseModel):
    mode: Literal["mid_live", "mid_pin"]


@app.get("/api/health")
def health():
    return ui_only(
        {
            "title": "健康",
            "summary": "脉宽控制面可用",
            "lines": ["周期占空观测就绪"],
            "ok": True,
        }
    )


@app.get("/api/policy/mode")
def api_policy_mode():
    info = mid_timing.mode_info()
    flip = mid_timing.load_flip()
    rep = mid_timing.load_report()
    return ui_only({
        "title": "占空改册生效时机",
        "summary": f"当前绑定：{info['label']}（{info['mode']}）",
        "lines": [info["rule"], "切换通过 POST /api/policy/mode {'mode': ...}，策略落盘并立即重跑五档。"],
        "mode": info["mode"],
        "mode_label": info["label"],
        "policy": info,
        "flip": flip,
        "ok": bool(rep and rep.get("all_ok") and rep.get("mode") == info["mode"]),
    })


@app.post("/api/policy/mode")
def api_set_policy_mode(body: ModeIn):
    return ui_only(suite.set_mid_mode(body.mode))


@app.get("/api/catalog")
def api_catalog():
    return ui_only(suite.catalog_view())


@app.get("/api/period")
def api_period():
    return ui_only(suite.period_view())


@app.post("/api/duty")
def api_duty():
    return ui_only(suite.run_duty())


@app.get("/api/edges")
def api_edges():
    return ui_only(suite.edges_view())


@app.post("/api/dead")
def api_dead():
    return ui_only(suite.run_dead())


@app.post("/api/mid")
def api_mid():
    return ui_only(suite.run_mid())


@app.post("/api/mid/flip")
def api_mid_flip():
    return ui_only(suite.run_mid_flip())


@app.post("/api/neighbor")
def api_neighbor():
    return ui_only(suite.neighbor_view())


@app.post("/api/batch")
def api_batch():
    return ui_only(suite.batch_view())


@app.post("/api/wave")
def api_wave():
    return ui_only(suite.wave_view())


@app.post("/api/synth")
def api_synth():
    return ui_only(suite.run_synth())


@app.post("/api/suite")
def api_suite():
    return ui_only(suite.run_suite())


@app.get("/api/guide")
def api_guide():
    return ui_only(suite.guide_view())
