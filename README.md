# 脉宽（pulsewide）

模块级可综合 Verilog · PWM 周期/占空/死区观测栈。

- 观测页 http://127.0.0.1:8300
- 控制面 http://127.0.0.1:13300
- `docker compose up -d --build`
- 页面只展示可读摘要与表格，不出现原始结构包。

## 中途改册生效时机验收

两种策略可切、落盘持久、冷启动照旧绑定：`mid_live`（当圈跟新）与 `mid_pin`（钉到回绕）。
五档样本（中途改矮/改高/更早拍位/紧贴期末/全程不改册对照）的逐拍台账与翻面互换证据见
[`验收报告.md`](验收报告.md)。

```sh
scripts/acceptance.sh     # 全序列：双策略五档 + 翻面互换 + 双绿灯 + 45 项跨页检查
scripts/check_pages.sh    # 栈已运行时的跨页口径契约检查
```

无 root 容器内手动起栈：`scripts/_toolenv.sh` 会补上解包在 `~/.local/prefix` 的
iverilog/yosys；后端用普通 `python3 -m uvicorn`（可见 user site-packages），
观测页用 `node scripts/serve_web.mjs 8300 http://127.0.0.1:13300`。

