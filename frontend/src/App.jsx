import React, { useCallback, useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.summary || data.detail || res.statusText);
  return data;
}

// 底栏字链：避开串帧顶栏芯片 / 场序右侧索引 / 纹深左栏 / 热格顶栏步骤
const NAV = [
  ["/", "脉册开场"],
  ["/period", "周期刻度"],
  ["/duty", "占空对照"],
  ["/edges", "高低边沿"],
  ["/dead", "死区空隙"],
  ["/mid", "中途改册"],
  ["/neighbor", "双路旁听"],
  ["/batch", "合装名册"],
  ["/wave", "波形巡检"],
  ["/synth", "综合晒单"],
  ["/suite", "终局并读"],
  ["/guide", "入门导读"],
];

function DataTable({ table }) {
  if (!table?.headers) return null;
  return (
    <div className="tablewrap">
      {table.title && <h4 className="table-title">{table.title}</h4>}
      <table>
        <thead>
          <tr>
            {table.headers.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {(table.rows || []).map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Panel({ title, data, err, busy, onRefresh, extra }) {
  const tables = data?.tables?.length ? data.tables : data?.table ? [data.table] : [];
  return (
    <section className="panel">
      <div className="panel-tools">
        {onRefresh && (
          <button type="button" disabled={busy} onClick={onRefresh}>
            {busy ? "处理中…" : "刷新"}
          </button>
        )}
        {extra}
      </div>
      {err && <p className="err">{err}</p>}
      {data?.ok === true && <span className="chip ok">本项过关</span>}
      {data?.ok === false && <span className="chip bad">本项未过</span>}
      {data?.mode_label && (
        <span className={`chip mode-${data.mode || "x"}`}>
          生效时机：{data.mode_label}（{data.mode}）
        </span>
      )}
      <h2>{data?.title || title}</h2>
      <p className="summary">{data?.summary || (busy ? "读取中…" : "暂无数据")}</p>
      {!!data?.lines?.length && (
        <ol className="facts">
          {data.lines
            .filter((line) => {
              if (typeof line !== "string") return false;
              const t = line.trim();
              return t && !t.startsWith("{") && !t.startsWith("[");
            })
            .map((line, i) => (
              <li key={i}>{line}</li>
            ))}
        </ol>
      )}
      {typeof data?.report === "string" && data.report && (
        <pre className="memo">{data.report}</pre>
      )}
      {tables.map((t, i) => (
        <DataTable key={i} table={t} />
      ))}
    </section>
  );
}

function useUi(path, method = "GET") {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setBusy(true);
    setErr("");
    try {
      const d = await api(path, method === "POST" ? { method: "POST", body: "{}" } : undefined);
      setData(d);
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  }, [path, method]);
  useEffect(() => {
    if (method === "GET") load();
  }, [load, method]);
  return { data, err, busy, load, setData };
}

function Page({ title, path, method = "GET", runLabel }) {
  const { data, err, busy, load } = useUi(path, method);
  return (
    <Panel
      title={title}
      data={data}
      err={err}
      busy={busy}
      onRefresh={method === "GET" ? load : undefined}
      extra={
        method === "POST" ? (
          <button type="button" disabled={busy} onClick={load}>
            {busy ? "处理中…" : runLabel || "跑一次"}
          </button>
        ) : null
      }
    />
  );
}

// 中途改册页：在通用面板之外，加“生效时机切换”和“翻面互换核验”。
function MidPage() {
  const { data, err, busy, load } = useUi("/api/mid", "POST");
  const [mode, setMode] = useState(null);
  const [switchBusy, setSwitchBusy] = useState("");
  const [actionErr, setActionErr] = useState("");

  // 进入中途改册页即跑一次五档台账，不必先点按钮
  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    api("/api/policy/mode")
      .then((d) => setMode(d.mode))
      .catch(() => {});
  }, []);

  const switchMode = async (next) => {
    setActionErr("");
    setSwitchBusy(next);
    try {
      await api("/api/policy/mode", { method: "POST", body: JSON.stringify({ mode: next }) });
      setMode(next);
      await load();
    } catch (e) {
      setActionErr(String(e.message || e));
    } finally {
      setSwitchBusy("");
    }
  };

  const runFlip = async () => {
    setActionErr("");
    setSwitchBusy("flip");
    try {
      await api("/api/mid/flip", { method: "POST", body: "{}" });
      await load();
    } catch (e) {
      setActionErr(String(e.message || e));
    } finally {
      setSwitchBusy("");
    }
  };

  const toolBar = (
    <div className="mode-switch" role="group" aria-label="占空本圈生效时机切换">
      <span className="mode-switch-label">本圈生效时机：</span>
      <button
        type="button"
        className={mode === "mid_live" ? "seg active" : "seg"}
        disabled={!!switchBusy}
        onClick={() => switchMode("mid_live")}
        title="改册动作后本圈即按新设定档"
      >
        当圈跟新 mid_live
      </button>
      <button
        type="button"
        className={mode === "mid_pin" ? "seg active" : "seg"}
        disabled={!!switchBusy}
        onClick={() => switchMode("mid_pin")}
        title="本圈钉住旧档，新档最快下一圈回绕生效"
      >
        钉到回绕 mid_pin
      </button>
      <button
        type="button"
        className="flip-btn"
        disabled={!!switchBusy}
        onClick={runFlip}
        title="连跑两套时机，核验改矮/改高档位成对互换"
      >
        {switchBusy === "flip" ? "翻面核验中…" : "翻面互换核验"}
      </button>
      {switchBusy && switchBusy !== "flip" && <span className="switch-hint">正在重跑五档…</span>}
    </div>
  );

  return (
    <>
      {actionErr && <p className="err">{actionErr}</p>}
      <Panel
        title="中途改册"
        data={data}
        err={err}
        busy={busy || !!switchBusy}
        onRefresh={load}
        extra={toolBar}
      />
    </>
  );
}

export default function App() {
  return (
    <div className="shell">
      <aside className="brandrail" aria-label="品牌">
        <div className="brandmark">脉宽</div>
        <p>周期 · 占空 · 死区</p>
      </aside>
      <div className="maincol">
        <header className="hero">
          <h1>脉宽</h1>
          <p>把周期刻度、占空高低和死区空隙摊开核对。不是片选移位，也不是起止位成帧。</p>
        </header>
        <main>
          <Routes>
            <Route path="/" element={<Page title="脉册开场" path="/api/catalog" />} />
            <Route path="/period" element={<Page title="周期刻度" path="/api/period" />} />
            <Route path="/duty" element={<Page title="占空对照" path="/api/duty" method="POST" runLabel="跑占空" />} />
            <Route path="/edges" element={<Page title="高低边沿" path="/api/edges" />} />
            <Route path="/dead" element={<Page title="死区空隙" path="/api/dead" method="POST" runLabel="跑死区" />} />
            <Route path="/mid" element={<MidPage />} />
            <Route path="/neighbor" element={<Page title="双路旁听" path="/api/neighbor" method="POST" runLabel="跑旁听" />} />
            <Route path="/batch" element={<Page title="合装名册" path="/api/batch" method="POST" runLabel="跑合装" />} />
            <Route path="/wave" element={<Page title="波形巡检" path="/api/wave" method="POST" runLabel="跑波形" />} />
            <Route path="/synth" element={<Page title="综合晒单" path="/api/synth" method="POST" runLabel="跑综合" />} />
            <Route path="/suite" element={<Page title="终局并读" path="/api/suite" method="POST" runLabel="跑终局" />} />
            <Route path="/guide" element={<Page title="入门导读" path="/api/guide" />} />
          </Routes>
        </main>
        <nav className="bottomnav">
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"}>
              {label}
            </NavLink>
          ))}
        </nav>
      </div>
    </div>
  );
}
