from __future__ import annotations
import sqlite3
from app.services.common import now, row_dict


OWNER_BY_NODE = "随主节点"
OWNER_BY_VIEW = "随当前视图"
OWNER_MODES = (OWNER_BY_NODE, OWNER_BY_VIEW)


def active_node_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM nodes WHERE active='是' ORDER BY id LIMIT 1").fetchone()
    if not row:
        raise RuntimeError("无活动节点")
    return int(row["id"])


def node_name(conn: sqlite3.Connection, node_id: int) -> str:
    row = conn.execute("SELECT name FROM nodes WHERE id=?", (node_id,)).fetchone()
    return str(row["name"]) if row else f"#{node_id}"


def get_pressure(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM pressure WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def get_rules(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM rules WHERE id=1").fetchone()
    return row_dict(row)


def get_watermarks(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM watermarks WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def get_throttle(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM throttle WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def add_event(conn: sqlite3.Connection, node_id: int, kind: str, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO events(node_id, kind, detail, at) VALUES (?,?,?,?)",
        (node_id, kind, detail, now()),
    )


def protected_ids(conn: sqlite3.Connection, node_id: int) -> set[int]:
    rows = conn.execute(
        "SELECT proc_id FROM protect WHERE node_id=? AND active='是'",
        (node_id,),
    ).fetchall()
    ids = {int(r["proc_id"]) for r in rows}
    for r in conn.execute(
        "SELECT id FROM procs WHERE node_id=? AND protected='是' AND alive='是'",
        (node_id,),
    ):
        ids.add(int(r["id"]))
    return ids


def list_candidates(conn: sqlite3.Connection, node_id: int) -> list[dict]:
    rules = get_rules(conn)
    sort_key = (rules or {}).get("sort_key") or "oom_score"
    rows = conn.execute(
        "SELECT * FROM procs WHERE node_id=? AND alive='是' ORDER BY id",
        (node_id,),
    ).fetchall()
    prot = protected_ids(conn, node_id)
    items = []
    for r in rows:
        d = row_dict(r)
        d["受护"] = "是" if int(d["id"]) in prot else "否"
        d["可杀"] = "否" if d["受护"] == "是" else "是"
        items.append(d)
    if sort_key == "rss_mb":
        items.sort(key=lambda x: (-int(x["rss_mb"]), int(x["id"])))
    elif sort_key == "started_at":
        items.sort(key=lambda x: (x["started_at"], -int(x["oom_score"])))
    else:
        items.sort(key=lambda x: (-int(x["oom_score"]), -int(x["rss_mb"]), int(x["id"])))
    items.sort(key=lambda x: (0 if x["可杀"] == "是" else 1,))
    return items


def refresh_verify(conn: sqlite3.Connection, node_id: int) -> None:
    p = get_pressure(conn, node_id)
    alive = conn.execute(
        "SELECT COUNT(*) AS c, COALESCE(SUM(rss_mb),0) AS s FROM procs WHERE node_id=? AND alive='是'",
        (node_id,),
    ).fetchone()
    dead = conn.execute(
        "SELECT COUNT(*) AS c FROM procs WHERE node_id=? AND alive='否'",
        (node_id,),
    ).fetchone()
    th = get_throttle(conn, node_id)
    inflight_rows = list_inflight(conn, node_id)
    running = [r for r in inflight_rows if r["state"] == "进行中"]
    taken = [r for r in running if int(r.get("origin_node_id") or node_id) != node_id]
    own = [r for r in running if int(r.get("origin_node_id") or node_id) == node_id]
    mode = get_rules(conn).get("inflight_owner") or OWNER_BY_NODE
    inflight_proj = (
        f"{mode}|本节点在途{len(own)} 接管{len(taken)}"
        + (" 接管行:" + ",".join(f"{r['id']}@{r['原属节点']}" for r in taken) if taken else "")
    )
    projections = [
        ("压力册", f"占用{p.get('used_mb',0)}/{p.get('total_mb',0)} 分{p.get('score',0)}"),
        ("进程台账", f"存活{alive['c']} RSS合计{alive['s']} 已死{dead['c']}"),
        ("限流态", f"{th.get('mode','无')}|帽{th.get('cap_mb',0)}"),
        ("半压册", inflight_proj),
    ]
    conn.execute("DELETE FROM verify_proj WHERE node_id=?", (node_id,))
    ts = now()
    for kind, proj in projections:
        conn.execute(
            "INSERT INTO verify_proj(node_id, kind, projection, at) VALUES (?,?,?,?)",
            (node_id, kind, proj, ts),
        )


def recompute_score(conn: sqlite3.Connection, node_id: int) -> float:
    p = get_pressure(conn, node_id)
    if not p or not p.get("total_mb"):
        return 0.0
    used = int(p["used_mb"])
    total = int(p["total_mb"])
    score = round(used / total * 100.0, 1)
    conn.execute(
        "UPDATE pressure SET score=?, at=? WHERE node_id=?",
        (score, now(), node_id),
    )
    return score


def bump_pressure(conn: sqlite3.Connection, node_id: int, delta_mb: int) -> dict:
    p = get_pressure(conn, node_id)
    used = max(0, min(int(p["total_mb"]), int(p["used_mb"]) + delta_mb))
    conn.execute(
        "UPDATE pressure SET used_mb=?, at=? WHERE node_id=?",
        (used, now(), node_id),
    )
    score = recompute_score(conn, node_id)
    out = get_pressure(conn, node_id)
    out["score"] = score
    return out


# --------------------------------------------------------------- 半压归属

def list_inflight(conn: sqlite3.Connection, node_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM inflight WHERE node_id=? ORDER BY id DESC LIMIT 30", (node_id,)
    ).fetchall()
    out = []
    for r in rows:
        d = row_dict(r)
        origin = int(d.get("origin_node_id") or node_id)
        d["原属节点"] = node_name(conn, origin)
        d["归属"] = "本节点" if origin == node_id else f"接管自{node_name(conn, origin)}"
        out.append(d)
    return out


def open_inflight(conn: sqlite3.Connection, node_id: int, kind: str, target: str) -> dict:
    p = get_pressure(conn, node_id)
    cur = conn.execute(
        "INSERT INTO inflight(node_id, kind, target, state, score_at_start, at, origin_node_id) "
        "VALUES (?,?,?,?,?,?,?)",
        (node_id, kind, target, "进行中", float(p.get("score") or 0), now(), node_id),
    )
    return {"id": int(cur.lastrowid), "node_id": node_id, "target": target, "state": "进行中"}


class InflightConflict(Exception):
    """请求与当前半压归属视图冲突，调用方转成带提示的 HTTP 错误。"""

    def __init__(self, detail: str, status: int = 409):
        super().__init__(detail)
        self.detail = detail
        self.status = status


def finish_inflight(conn: sqlite3.Connection, node_id: int, row_id: int, success: bool) -> dict:
    row = conn.execute(
        "SELECT * FROM inflight WHERE id=?", (row_id,)
    ).fetchone()
    if not row:
        raise InflightConflict(f"半压行{row_id}不存在", 404)
    holder = int(row["node_id"])
    if holder != node_id:
        raise InflightConflict(
            f"半压行{row_id}不在当前视图，已由【{node_name(conn, holder)}】持有，"
            f"请切到该节点收口",
            404,
        )
    if row["state"] != "进行中":
        raise InflightConflict(f"半压行{row_id}已是{row['state']}，不得重复收口", 409)
    state = "完成" if success else "失败"
    conn.execute("UPDATE inflight SET state=? WHERE id=?", (state, row_id))
    origin = int(row["origin_node_id"] or holder)
    taken = origin != holder
    add_event(conn, holder, "半压收", f"{row_id}|{state}|归属={row['target']}")
    out = {"结果": state, "接管制": taken}
    if taken:
        out["提示"] = (
            f"接管半压收口：行{row_id}自{node_name(conn, origin)}转入{node_name(conn, holder)}，"
            f"按接管{state}记账，原属节点不再持有该行"
        )
    return out


def switch_node(conn: sqlite3.Connection, target_id: int) -> dict:
    """切活动节点。归属听法为随当前视图时，把离开节点的在途半压原子转入新视图。

    已在接管态的行（origin_node_id 指向别处）不再随视图翻动，避免两轮翻转。
    同节点切换是无迁移的空切，不得自己接管自己。
    """
    old_id = active_node_id(conn)
    mode = str(get_rules(conn).get("inflight_owner") or OWNER_BY_NODE)
    old_name = node_name(conn, old_id)
    new_name = node_name(conn, target_id)

    witnesses = conn.execute(
        "SELECT id, target, state, origin_node_id FROM inflight "
        "WHERE node_id=? AND state='进行中' ORDER BY id",
        (old_id,),
    ).fetchall()
    witness_txt = ",".join(f"{int(w['id'])}:{w['target']}" for w in witnesses) or "无"

    taken_ids: list[int] = []
    if target_id != old_id and mode == OWNER_BY_VIEW:
        for w in witnesses:
            origin = int(w["origin_node_id"] or old_id)
            if origin != old_id:
                continue  # 已接管行不随视图再翻
            conn.execute(
                "UPDATE inflight SET node_id=?, origin_node_id=? WHERE id=?",
                (target_id, old_id, int(w["id"])),
            )
            taken_ids.append(int(w["id"]))

    conn.execute("UPDATE nodes SET active='否'")
    conn.execute("UPDATE nodes SET active='是' WHERE id=?", (target_id,))

    after_ids = {
        int(r["id"])
        for r in conn.execute(
            "SELECT id FROM inflight WHERE node_id=? AND state='进行中'", (target_id,)
        ).fetchall()
    }
    post_txt = ",".join(
        f"{int(w['id'])}@{'在' if int(w['id']) in after_ids else '不在'}" for w in witnesses
    ) or "无"

    detail = (
        f"从={old_name}|到={new_name}|归属={mode}"
        f"|在途行={witness_txt}"
        f"|接管行={','.join(str(i) for i in taken_ids) if taken_ids else '无'}"
        f"|切后列表={post_txt}"
    )
    add_event(conn, target_id, "切节点", detail)
    return {
        "当前": target_id,
        "节点名": new_name,
        "从": old_name,
        "到": new_name,
        "归属": mode,
        "接管": taken_ids,
    }
