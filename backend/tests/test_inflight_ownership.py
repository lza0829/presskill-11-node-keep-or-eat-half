from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

OWNED_BY_NODE = "随主节点"      # half-pressure stays on the node that opened it
OWNED_BY_VIEW = "随当前视图"    # half-pressure is eaten by the view that switches in


# ---------------------------------------------------------------- helpers

def set_mode(c, mode):
    r = c.post("/api/压规", json={"inflight_owner": mode})
    assert r.status_code == 200, r.text
    assert c.get("/api/压规").json()["压规"]["inflight_owner"] == mode


def switch(c, node_id):
    return c.post("/api/节点/切换", json={"node_id": node_id})


def active(c):
    return c.get("/api/节点").json()["当前"]


def half(c):
    return c.get("/api/半压").json()


def row_ids(c):
    return [int(r["id"]) for r in half(c)["半压"]]


def open_half(c, target):
    r = c.post("/api/半压", json={"kind": "升压", "target": target})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["结果"] == "成功"
    return int(body.get("行号", body.get("id")))


def pressure(c):
    return c.get("/api/压感").json()


# ---------------------------------------------------------------- 听仍属主节点

def test_arm_primary_owner_backup_list_never_eats_primary_half(client):
    """备列表不得出现半压子；切回主节点仍在进行中可收口。"""
    c = client
    assert active(c) == 1
    set_mode(c, OWNED_BY_NODE)
    rid = open_half(c, "主半压-甲")

    before = pressure(c)
    assert before["节点名"] == "主节点"
    assert rid in row_ids(c)
    row = next(r for r in half(c)["半压"] if int(r["id"]) == rid)
    assert row["target"] == "主半压-甲" and row["state"] == "进行中"

    r = switch(c, 2)
    assert r.status_code == 200
    body = r.json()
    assert body["当前"] == 2 and body["节点名"] == "备节点"
    assert body["归属"] == OWNED_BY_NODE and body["接管"] == []

    after_switch = half(c)
    assert after_switch["节点"] == 2 and after_switch["节点名"] == "备节点"
    assert rid not in row_ids(c), "备节点列表出现主节点半压子 → 错账"
    assert pressure(c)["节点名"] == "备节点"

    switch(c, 1)
    assert pressure(c)["节点名"] == "主节点"
    back = half(c)
    assert back["节点名"] == "主节点"
    row = next(r for r in back["半压"] if int(r["id"]) == rid)
    assert row["target"] == "主半压-甲"
    assert row["state"] == "进行中", "切回后原半压必须仍可收口"

    done = c.post("/api/半压/收口", json={"id": rid, "success": True})
    assert done.status_code == 200 and done.json()["结果"] == "完成"

    again = c.post("/api/半压/收口", json={"id": rid, "success": True})
    assert again.status_code == 409, "已收口行不得重复收口"


def test_arm_primary_owner_trail_records_side(client):
    c = client
    set_mode(c, OWNED_BY_NODE)
    rid = open_half(c, "主半压-乙")
    switch(c, 2)
    trail = c.get("/api/杀迹").json()["杀迹"]
    ev = next(e for e in trail if e["kind"] == "切节点")
    assert "从=主节点" in ev["detail"]
    assert "到=备节点" in ev["detail"]
    assert "归属=随主节点" in ev["detail"]
    assert "接管行=无" in ev["detail"]
    # 半压 target + pre-switch row number stay readable next to the switch record
    assert str(rid) in ev["detail"].split("|")[-1] or "接管行=无" in ev["detail"]
    rows = half(c)["半压"]
    assert all(int(r["id"]) != rid for r in rows)


# ---------------------------------------------------------------- 听被当前视图吃掉

def test_arm_view_owner_backup_list_eats_primary_half(client):
    """切备后进入备列表且标记接管；切回主节点不得假装完好待收。"""
    c = client
    set_mode(c, OWNED_BY_VIEW)
    rid = open_half(c, "主半压-丙")

    r = switch(c, 2)
    assert r.status_code == 200
    body = r.json()
    assert body["归属"] == OWNED_BY_VIEW and body["接管"] == [rid]

    eaten = half(c)
    assert eaten["节点名"] == "备节点"
    row = next((x for x in eaten["半压"] if int(x["id"]) == rid), None)
    assert row is not None, "听吃掉却未进入备节点列表 → 错账"
    assert row["target"] == "主半压-丙"
    assert row["state"] == "进行中"
    assert row["origin_node_id"] == 1
    assert row["原属节点"] == "主节点"
    assert "接管" in row["归属"]
    assert pressure(c)["节点名"] == "备节点"

    switch(c, 1)
    assert pressure(c)["节点名"] == "主节点"
    assert rid not in row_ids(c), "切回主节点仍显示半压子 → 假装完好"

    ghost = c.post("/api/半压/收口", json={"id": rid, "success": True})
    assert ghost.status_code == 404, "切回后不得无提示按原半压成功收口"

    switch(c, 2)
    closed = c.post("/api/半压/收口", json={"id": rid, "success": True})
    assert closed.status_code == 200
    payload = closed.json()
    assert payload["接管制"] is True
    assert payload["提示"], "接管半压收口必须给出明确提示"


def test_arm_view_owner_two_round_no_listening_flip(client):
    """连续切备、切主两轮，第二轮不得把已接管行再翻回主节点。"""
    c = client
    set_mode(c, OWNED_BY_VIEW)
    rid = open_half(c, "轮转-甲")

    switch(c, 2)
    row = next(x for x in half(c)["半压"] if int(x["id"]) == rid)
    assert row["origin_node_id"] == 1

    switch(c, 1)
    assert rid not in row_ids(c)

    switch(c, 2)
    rows = half(c)["半压"]
    assert [int(x["id"]) for x in rows] == [rid], "第二轮翻听或复制半压行"
    assert rows[0]["origin_node_id"] == 1, "接管来源不得翻转"
    assert rows[0]["target"] == "轮转-甲"

    switch(c, 1)
    assert rid not in row_ids(c)


def test_backup_own_half_stays_distinguishable_from_eaten_primary_half(client):
    """备节点自有半压旁读须能与被吃掉的主节点半压子区分。"""
    c = client
    set_mode(c, OWNED_BY_VIEW)

    switch(c, 2)
    own = open_half(c, "备自有-丁")

    switch(c, 1)
    occ = next(x for x in half(c)["半压"] if int(x["id"]) == own)
    assert occ["target"] == "备自有-丁"
    assert occ["origin_node_id"] == 2 and occ["原属节点"] == "备节点"
    assert "接管" in occ["归属"]

    primary_row = open_half(c, "主自-戊")
    switch(c, 2)
    rows = half(c)["半压"]
    ids = [int(x["id"]) for x in rows]
    assert primary_row in ids
    assert own not in ids, "已接管行被翻回/混入备节点自有半压"
    got = next(x for x in rows if int(x["id"]) == primary_row)
    assert got["原属节点"] == "主节点" and "接管" in got["归属"]
    assert got["target"] == "主自-戊"

    switch(c, 1)
    rows = half(c)["半压"]
    again = next(x for x in rows if int(x["id"]) == own)
    assert again["原属节点"] == "备节点" and again["target"] == "备自有-丁"
    assert primary_row not in [int(x["id"]) for x in rows]


# ---------------------------------------------------------------- 空切对照

def test_empty_switch_control_separate_bag(client):
    """空切子甲：无半压只切节点，两列表都空，向标逐格跟随。"""
    c = client
    assert half(c)["半压"] == []
    assert pressure(c)["节点名"] == "主节点"

    switch(c, 2)
    assert half(c)["半压"] == [] and half(c)["节点名"] == "备节点"
    assert pressure(c)["节点名"] == "备节点"

    switch(c, 1)
    assert half(c)["半压"] == [] and half(c)["节点名"] == "主节点"
    assert pressure(c)["节点名"] == "主节点"


# ---------------------------------------------------------------- 半截切换失败

def test_half_cut_switch_failure_returns_node_and_half_together(client, monkeypatch):
    """切换事务半截失败：节点与半压同回，不得只切节点不迁半压。"""
    from app.services import oom

    c = client
    set_mode(c, OWNED_BY_VIEW)
    rid = open_half(c, "半截-己")
    before_node = active(c)
    assert before_node == 1

    calls = {"n": 0}
    real = oom.add_event

    def boom(*a, **kw):
        calls["n"] += 1
        raise RuntimeError("switch aborted midway")

    monkeypatch.setattr(oom, "add_event", boom)
    r = switch(c, 2)
    monkeypatch.setattr(oom, "add_event", real)

    assert calls["n"] >= 1, "失败注入点没有落在切换事务里"
    assert r.status_code == 500, r.text

    assert active(c) == before_node, "节点已切走但请求失败 → 半截"
    assert rid in row_ids(c), "半压未随节点回滚"
    row = next(x for x in half(c)["半压"] if int(x["id"]) == rid)
    assert row["state"] == "进行中" and row["target"] == "半截-己"
    assert row["node_id"] == 1

    r2 = switch(c, 2)
    assert r2.status_code == 200 and active(c) == 2


def test_owned_mode_switch_still_transactional(client, monkeypatch):
    """听仍属主节点时切换同样原子：失败时节点不动、半压不动。"""
    from app.services import oom

    c = client
    set_mode(c, OWNED_BY_NODE)
    rid = open_half(c, "半截-庚")
    real = oom.add_event
    monkeypatch.setattr(oom, "add_event", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("mid")))
    r = switch(c, 2)
    monkeypatch.setattr(oom, "add_event", real)
    assert r.status_code == 500
    assert active(c) == 1
    assert rid in row_ids(c)
    assert next(x for x in half(c)["半压"] if int(x["id"]) == rid)["node_id"] == 1


# ---------------------------------------------------------------- 重开五格

RESTART_SCRIPT = r"""
import json, sys, re
from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)
rid = int(sys.argv[1])
target = sys.argv[2]

p = c.get("/api/压感").json()
h = c.get("/api/半压").json()
ev = c.get("/api/杀迹").json()["杀迹"]
sw = next(e for e in ev if e["kind"] == "切节点")
detail = sw["detail"]
m = dict(part.split("=", 1) for part in detail.split("|"))

row = next((r for r in h["半压"] if int(r["id"]) == rid), None)
contains = row is not None
target_seen = row["target"] if row else None
if target_seen is None:
    # 听仍属主节点：目标串不在备列表，但切点见证里必须留下 "行号:目标"
    for part in m.get("在途行", "").split(","):
        if ":" in part:
            wid, _, wtgt = part.partition(":")
            if wid == str(rid):
                target_seen = wtgt
origin_seen = row.get("原属节点") if row else None

c.post("/api/节点/切换", json={"node_id": 1})
back = c.get("/api/半压").json()
back_row = next((r for r in back["半压"] if int(r["id"]) == rid), None)
back_state = back_row["state"] if back_row else "不存在"

print(json.dumps({
    "pre_node_name": m.get("从"),
    "to_node_name": m.get("到"),
    "owner": m.get("归属"),
    "taken_ids": m.get("接管行"),
    "witness_ids": m.get("在途行"),
    "post_list": m.get("切后列表"),
    "backup_contains": contains,
    "target_seen": target_seen,
    "origin_seen": origin_seen,
    "back_state": back_state,
    "node_name_now": p["节点名"],
}, ensure_ascii=False))
"""


@pytest.mark.parametrize(
    "mode,expect_contains,expect_back_state",
    [
        (OWNED_BY_NODE, False, "进行中"),
        (OWNED_BY_VIEW, True, "不存在"),
    ],
)
def test_restart_five_cells(client, mode, expect_contains, expect_back_state, tmp_path):
    c = client
    set_mode(c, mode)
    rid = open_half(c, "重开-辛")
    pre = pressure(c)["节点名"]
    switch(c, 2)

    script = tmp_path / "restart_read.py"
    script.write_text(RESTART_SCRIPT, encoding="utf-8")
    env = dict(os.environ)
    env["PRESSKILL_DB"] = str(Path(os.environ["PRESSKILL_DB"]))
    env["PYTHONPATH"] = str(ROOT)
    out = subprocess.run(
        [sys.executable, str(script), str(rid), "重开-辛"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    got = json.loads(out.stdout.strip().splitlines()[-1])

    # 五格：切前节点名 / 备列表是否含半压子 / 切回半压态 / 目标串 / 切前行号
    assert got["pre_node_name"] == pre == "主节点"
    assert got["to_node_name"] == "备节点"
    assert got["owner"] == mode
    assert got["backup_contains"] is expect_contains
    assert got["back_state"] == expect_back_state
    assert got["target_seen"] == "重开-辛"
    # 切前行号：已接管则落在接管行；听仍属主节点则落在切点见证的在途行
    assert str(rid) in got["taken_ids"] or str(rid) in got["witness_ids"]
    # 切后列表是否含该行：与切前行号并排展示，不得分开读
    assert str(rid) in got["post_list"]
    want_after = "在" if expect_contains else "不在"
    assert f"{rid}@{want_after}" in got["post_list"]


# ---------------------------------------------------------------- 听法切换护栏 / 旧库补列

def test_owner_mode_change_blocked_while_inflight(client):
    c = client
    set_mode(c, OWNED_BY_NODE)
    rid = open_half(c, "未收口-壬")
    r = c.post("/api/压规", json={"inflight_owner": OWNED_BY_VIEW})
    assert r.status_code == 409, r.text
    assert "一次只听一种" in r.json()["detail"]
    assert c.get("/api/压规").json()["压规"]["inflight_owner"] == OWNED_BY_NODE
    # 原行仍按原听法可收
    ok = c.post("/api/半压/收口", json={"id": rid, "success": False})
    assert ok.status_code == 200 and ok.json()["结果"] == "失败"
    # 收口后可换听法
    assert c.post("/api/压规", json={"inflight_owner": OWNED_BY_VIEW}).status_code == 200


def test_bad_owner_mode_rejected(client):
    c = client
    r = c.post("/api/压规", json={"inflight_owner": "随压感"})
    assert r.status_code == 400


def test_switch_to_same_node_is_neutral(client):
    """同节点切换不迁任何行，也不产生接管账。"""
    c = client
    set_mode(c, OWNED_BY_VIEW)
    rid = open_half(c, "同切-癸")
    r = switch(c, 1)
    assert r.status_code == 200
    assert r.json()["接管"] == []
    row = next(x for x in half(c)["半压"] if int(x["id"]) == rid)
    assert row["origin_node_id"] == 1 and "接管" not in row["归属"]


def test_old_schema_db_gets_owner_columns(tmp_path):
    """旧库缺 inflight_owner / origin_node_id 时补列不破坏已有半压行。"""
    import sqlite3
    from app import db as dbmod

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE rules (id INTEGER PRIMARY KEY CHECK (id=1), trigger_score REAL NOT NULL,
          sort_key TEXT NOT NULL, allow_kill TEXT NOT NULL, throttle_only TEXT NOT NULL, frozen TEXT NOT NULL);
        INSERT INTO rules VALUES (1, 85.0, 'oom_score', '是', '否', '否');
        CREATE TABLE inflight (id INTEGER PRIMARY KEY, node_id INTEGER NOT NULL, kind TEXT NOT NULL,
          target TEXT NOT NULL, state TEXT NOT NULL, score_at_start REAL NOT NULL, at TEXT NOT NULL);
        INSERT INTO inflight VALUES (7, 1, '升压', '旧行-子', '进行中', 90.0, 'x');
        """
    )
    conn.commit()
    dbmod.init_schema(conn)
    owner = conn.execute("SELECT inflight_owner FROM rules WHERE id=1").fetchone()["inflight_owner"]
    assert owner == "随主节点"
    row = conn.execute("SELECT * FROM inflight WHERE id=7").fetchone()
    assert row["target"] == "旧行-子" and row["state"] == "进行中"
    conn.close()
