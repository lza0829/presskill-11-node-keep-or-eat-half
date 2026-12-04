import React, { useEffect, useState } from "react";
import { api } from "../api";

const OWNER_BY_NODE = "随主节点";
const OWNER_BY_VIEW = "随当前视图";

export default function Half() {
  const [data, setData] = useState(null);
  const [target, setTarget] = useState("手动半压");
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  // 对拍台账：切点记录（切前节点名 / 切前在途行号 / 目标串 / 切后列表是否含该行）
  const [cut, setCut] = useState(null);

  const load = () => api("/半压").then(setData).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);

  const rows = data?.半压 || [];
  const nodeName = data?.节点名 || "-";
  const owner = data?.归属 || "随主节点";

  const open = async () => {
    try {
      setErr(""); setNote("");
      const r = await api("/半压", { method: "POST", body: JSON.stringify({ kind: "升压", target }) });
      setNote(`开半压 行${r.行号} 目标「${r.目标}」 节点${r.节点}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  const finish = async (id, success) => {
    try {
      setErr(""); setNote("");
      const r = await api("/半压/收口", { method: "POST", body: JSON.stringify({ id, success }) });
      let msg = `行${id} 收口 ${r.结果}`;
      if (r.接管制) msg += ` · 接管收口：${r.提示}`;
      setNote(msg);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  const switchNode = async (nodeId) => {
    try {
      setErr(""); setNote("");
      const before = await api("/半压");
      const preName = before.节点名;
      const running = (before.半压 || []).filter((r) => r.state === "进行中");
      const r = await api("/节点/切换", { method: "POST", body: JSON.stringify({ node_id: nodeId }) });
      const after = await api("/半压");
      const afterIds = new Set((after.半压 || []).map((x) => String(x.id)));
      setCut({
        from: r.从,
        to: r.到,
        owner: r.归属,
        taken: r.接管 || [],
        preName,
        listName: after.节点名,
        rows: running.map((x) => ({
          id: x.id,
          target: x.target,
          preNode: x.原属节点 || preName,
          inAfter: afterIds.has(String(x.id)),
        })),
        empty: running.length === 0,
      });
      setData(after);
    } catch (e) { setErr(String(e.message || e)); }
  };

  return (
    <div>
      <h1>半压</h1>
      <p className="lead">升压过程中的在途行。归属听法由压规定：一次只听一种，两种听法不得出同一账。</p>
      {err && <div className="err">{err}</div>}
      {note && <div className="muted">{note}</div>}

      <div className="grid">
        <div className="card">
          <h2>当前节点</h2>
          <div className="metric" style={{ fontSize: 22 }}>{nodeName}</div>
          <div className="muted">节点 #{data?.节点 ?? "-"} · 在途 {rows.filter((r) => r.state === "进行中").length}</div>
        </div>
        <div className="card">
          <h2>归属听法</h2>
          <div className={owner === OWNER_BY_NODE ? "metric ok" : "metric bad"} style={{ fontSize: 18 }}>{owner}</div>
          <div className="muted">旁读须与切节点一致刷新</div>
        </div>
      </div>

      <div className="row">
        <input value={target} onChange={(e) => setTarget(e.target.value)} />
        <button className="primary" onClick={open}>开半压</button>
        <button className="ghost" onClick={() => switchNode(1)}>切主节点</button>
        <button className="ghost" onClick={() => switchNode(2)}>切备节点</button>
        <button onClick={load}>刷新</button>
      </div>

      {cut && (
        <div className="card" style={{ marginTop: 12 }}>
          <h2>切点对拍</h2>
          <div className="muted">
            切点 {cut.from}→{cut.to} · 归属 {cut.owner} · 接管行 {cut.taken.length ? cut.taken.join(",") : "无"}
          </div>
          <div className="muted">切前节点名 {cut.preName} · 切后列表节点 {cut.listName}</div>
          {cut.empty ? (
            <div className="muted" style={{ marginTop: 8 }}>空切子甲：切前无在途半压，两侧列表都空，只切节点。</div>
          ) : (
            <table style={{ marginTop: 8 }}>
              <thead>
                <tr><th>切前行号</th><th>目标串</th><th>切前原属</th><th>切后列表含该行</th></tr>
              </thead>
              <tbody>
                {cut.rows.map((x) => {
                  const listenOk =
                    (cut.owner === OWNER_BY_NODE && !x.inAfter) ||
                    (cut.owner === OWNER_BY_VIEW && x.inAfter);
                  return (
                    <tr key={x.id}>
                      <td>{x.id}</td>
                      <td>{x.target}</td>
                      <td>{x.preNode}</td>
                      <td className={listenOk ? "ok" : "bad"}>{x.inAfter ? "含" : "不含"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          {!cut.empty && cut.owner === OWNER_BY_NODE && cut.rows.some((x) => x.inAfter) && (
            <div className="err">红线：备节点列表出现主节点半压子，却又声称听随主节点。</div>
          )}
        </div>
      )}

      <div className="card" style={{ marginTop: 12 }}>
        <table>
          <thead><tr><th>ID</th><th>种类</th><th>目标</th><th>状态</th><th>起压分</th><th>原属</th><th>归属</th><th></th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.kind}</td><td>{r.target}</td><td>{r.state}</td><td>{r.score_at_start}</td>
                <td>{r.原属节点}</td>
                <td className={String(r.归属).startsWith("接管") ? "bad" : "ok"}>{r.归属}</td>
                <td>{r.state === "进行中" && (
                  <>
                    <button onClick={() => finish(r.id, true)}>完成</button>{" "}
                    <button onClick={() => finish(r.id, false)}>失败</button>
                  </>
                )}</td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={8} className="muted">本节点视图无半压行</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
