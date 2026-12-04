import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Rules() {
  const [data, setData] = useState(null);
  const [trigger, setTrigger] = useState(85);
  const [sortKey, setSortKey] = useState("oom_score");
  const [err, setErr] = useState("");
  const [switchMsg, setSwitchMsg] = useState("");
  const load = () => api("/压规").then((d) => {
    setData(d);
    const r = d.压规 || {};
    setTrigger(r.trigger_score); setSortKey(r.sort_key);
  }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const patch = async (body) => {
    try {
      setErr("");
      await api("/压规", { method: "POST", body: JSON.stringify(body) });
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };
  const switchNode = async (nodeId, label) => {
    try {
      setErr(""); setSwitchMsg("");
      const r = await api("/节点/切换", { method: "POST", body: JSON.stringify({ node_id: nodeId }) });
      const taken = (r.接管 || []).length ? r.接管.join(",") : "无";
      setSwitchMsg(`切节点 ${r.从}→${r.到} · 归属 ${r.归属} · 接管行 ${taken}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };
  const r = data?.压规 || {};
  const owner = r.inflight_owner || "随主节点";
  return (
    <div>
      <h1>压规</h1>
      <p className="lead">触发分、排序键、是否允许处决、冻结；半压归属一页只选一种听法。</p>
      {err && <div className="err">{err}</div>}
      {switchMsg && <div className="muted">{switchMsg}</div>}
      <div className="grid">
        <div className="card"><h2>触发分</h2><div className="metric">{r.trigger_score ?? "-"}</div></div>
        <div className="card"><h2>排序键</h2><div className="metric" style={{ fontSize: 20 }}>{r.sort_key || "-"}</div></div>
        <div className="card"><h2>允许处决</h2><div className="metric">{r.allow_kill || "-"}</div></div>
        <div className="card"><h2>冻结</h2><div className="metric">{r.frozen || "-"}</div></div>
      </div>
      <div className="row">
        <input type="number" value={trigger} onChange={(e) => setTrigger(e.target.value)} />
        <select value={sortKey} onChange={(e) => setSortKey(e.target.value)}>
          <option value="oom_score">oom_score</option>
          <option value="rss_mb">rss_mb</option>
          <option value="started_at">started_at</option>
        </select>
        <button className="primary" onClick={() => patch({ trigger_score: Number(trigger), sort_key: sortKey })}>写入</button>
        <button onClick={() => patch({ frozen: r.frozen === "是" ? "否" : "是" })}>{r.frozen === "是" ? "解冻" : "冻结"}</button>
        <button onClick={() => patch({ allow_kill: r.allow_kill === "是" ? "否" : "是", throttle_only: r.allow_kill === "是" ? "是" : "否" })}>切换仅限流</button>
        <button onClick={load}>刷新</button>
      </div>
      <div className="card" style={{ marginTop: 12 }}>
        <h2>半压归属</h2>
        <div className="muted" style={{ marginBottom: 10 }}>
          当前听法：<span className={owner === "随主节点" ? "ok" : "bad"}>{owner}</span>
          （一次只听一种；两种听法不出同一账）
        </div>
        <div className="row">
          <button
            className={owner === "随主节点" ? "primary" : ""}
            onClick={() => patch({ inflight_owner: "随主节点" })}
          >随主节点</button>
          <button
            className={owner === "随当前视图" ? "primary" : ""}
            onClick={() => patch({ inflight_owner: "随当前视图" })}
          >随当前视图</button>
        </div>
        <div className="muted">随主节点：半压子留原节点，备列表不得出现它。随当前视图：切走时被新视图接管，回切后不得假装仍完好。</div>
      </div>
      <div className="card" style={{ marginTop: 12 }}>
        <h2>节点切换</h2>
        <div className="row">
          <button className="ghost" onClick={() => switchNode(1, "主节点")}>切到主节点</button>
          <button className="ghost" onClick={() => switchNode(2, "备节点")}>切到备节点</button>
        </div>
        <div className="muted">切点会落在杀迹，半压页并排对读切前行号与切后列表。</div>
      </div>
    </div>
  );
}
