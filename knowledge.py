# -*- coding: utf-8 -*-
"""项目知识树：树 / 图 / 双向链接 / 反向链接 / Obsidian Vault 导出。

节点正文支持 [[标题]] 双向链接；节点可挂载客户、询盘、待办、附件、文档。
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

from core import ENTITY_LABEL, now_str

NODE_TYPES = {"root": "根节点", "stage": "阶段", "milestone": "里程碑",
              "task": "任务", "decision": "决策", "risk": "风险",
              "note": "备注", "doc": "文档", "contact": "联系人"}


def safe_filename(title: str, maxlen: int = 60) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t：？＊【】]", "_", (title or "node")).strip(" .")
    return (s[:maxlen] or "node")


def create_project(c, payload: dict) -> dict:
    name = (payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "项目名称不能为空"}
    code = (payload.get("code") or "").strip() or ("P%s" % now_str()[2:10].replace("-", ""))
    cur = c.execute(
        "INSERT INTO projects(code,name,customer_id,description,status,stage,owner,"
        "start_date,due_date,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (code, name, payload.get("customer_id") or None,
         payload.get("description", ""), payload.get("status", "active"),
         payload.get("stage", "planning"), payload.get("owner", ""),
         payload.get("start_date", ""), payload.get("due_date", ""),
         now_str(), now_str()))
    pid = cur.lastrowid
    c.execute("INSERT INTO project_nodes(project_id,parent_id,title,node_type,"
              "content_md,status,sort_order,created_at,updated_at) "
              "VALUES(?,NULL,?,'root','','open',0,?,?)",
              (pid, name, now_str(), now_str()))
    return {"ok": True, "id": pid, "message": "项目已创建"}


def list_projects(c) -> dict:
    rows = [dict(r) for r in c.execute(
        "SELECT p.*,cu.company_name AS customer,"
        "(SELECT COUNT(*) FROM project_nodes n WHERE n.project_id=p.id) AS node_count,"
        "(SELECT COUNT(*) FROM project_docs d WHERE d.project_id=p.id) AS doc_count "
        "FROM projects p LEFT JOIN customers cu ON cu.id=p.customer_id "
        "ORDER BY p.id DESC")]
    return {"items": rows, "total": len(rows)}


def _refs(c, nid: int) -> list[dict]:
    out = []
    for r in c.execute("SELECT * FROM node_refs WHERE node_id=?", (nid,)):
        d = dict(r)
        label = ""
        try:
            if r["ref_type"] == "customer":
                row = c.execute("SELECT company_name FROM customers WHERE id=?",
                                (r["ref_id"],)).fetchone()
                label = row[0] if row else ""
            elif r["ref_type"] == "inquiry":
                row = c.execute("SELECT subject FROM inquiries WHERE id=?",
                                (r["ref_id"],)).fetchone()
                label = row[0] if row else ""
            elif r["ref_type"] == "todo":
                row = c.execute("SELECT title FROM todos WHERE id=?",
                                (r["ref_id"],)).fetchone()
                label = row[0] if row else ""
            elif r["ref_type"] == "attachment":
                row = c.execute("SELECT file_name FROM attachments WHERE id=?",
                                (r["ref_id"],)).fetchone()
                label = row[0] if row else ""
            elif r["ref_type"] == "doc":
                row = c.execute("SELECT file_name FROM project_docs WHERE id=?",
                                (r["ref_id"],)).fetchone()
                label = row[0] if row else ""
        except Exception:
            pass
        d["label"] = label
        out.append(d)
    return out


def project_tree(c, pid: int) -> dict:
    p = c.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not p:
        return {"ok": False, "message": "项目不存在"}
    nodes = [dict(r) for r in c.execute(
        "SELECT * FROM project_nodes WHERE project_id=? "
        "ORDER BY sort_order,id", (pid,))]
    for n in nodes:
        n["children"] = []
        n["refs"] = _refs(c, n["id"])
        n["backlinks"] = [dict(x) for x in c.execute(
            "SELECT l.from_node,n.title FROM node_links l "
            "JOIN project_nodes n ON n.id=l.from_node "
            "WHERE l.project_id=? AND l.to_node=?", (pid, n["id"]))]
    by_id = {n["id"]: n for n in nodes}
    roots = []
    for n in nodes:
        if n["parent_id"] and n["parent_id"] in by_id:
            by_id[n["parent_id"]]["children"].append(n)
        else:
            roots.append(n)
    docs = [dict(r) for r in c.execute(
        "SELECT id,file_name,size,ext,parse_status,parse_summary,capability,"
        "uploaded_at FROM project_docs WHERE project_id=? ORDER BY id DESC", (pid,))]
    return {"ok": True, "item": dict(p), "roots": roots, "nodes": nodes,
            "docs": docs, "node_types": NODE_TYPES}


def project_graph(c, pid: int) -> dict:
    nodes = [{"id": r["id"], "title": r["title"], "type": r["node_type"],
              "status": r["status"], "parent": r["parent_id"],
              "due": r["due_date"], "progress": r["progress"]}
             for r in c.execute("SELECT * FROM project_nodes WHERE project_id=?", (pid,))]
    edges = [{"from": r["from_node"], "to": r["to_node"],
              "relation": r["relation"], "label": r["label"]}
             for r in c.execute("SELECT * FROM project_edges WHERE project_id=?", (pid,))]
    links = [{"from": r["from_node"], "to": r["to_node"], "anchor": r["anchor"]}
             for r in c.execute("SELECT * FROM node_links WHERE project_id=?", (pid,))]
    return {"ok": True, "nodes": nodes, "edges": edges, "links": links}


def _refresh_links(c, pid: int) -> None:
    nodes = list(c.execute("SELECT id,title,content_md FROM project_nodes "
                           "WHERE project_id=?", (pid,)))
    titles = {re.sub(r"\s+", "", (n["title"] or "")).lower(): n["id"] for n in nodes}
    c.execute("DELETE FROM node_links WHERE project_id=? AND link_type='wikilink'", (pid,))
    for n in nodes:
        for anchor in re.findall(r"\[\[([^\]|\n]{1,80})(?:\|[^\]\n]*)?\]\]",
                                 n["content_md"] or ""):
            key = re.sub(r"\s+", "", anchor).lower()
            target = titles.get(key)
            if not target and len(key) >= 2:
                # 允许链接到带编号/日期前缀的标题，例如 [[首批发货]] → "2.1 里程碑：首批发货 2026-12-15"
                cand = [(len(t), nid) for t, nid in titles.items()
                        if key in t or (len(t) >= 4 and t in key)]
                if cand:
                    target = min(cand)[1]
            if target and target != n["id"]:
                c.execute("INSERT INTO node_links(project_id,from_node,to_node,"
                          "link_type,anchor,created_at) VALUES(?,?,?,'wikilink',?,?)",
                          (pid, n["id"], target, anchor[:80], now_str()))


def commit_draft(c, pid: int, draft: list[dict], doc_id: int | None = None,
                 parent_id: int | None = None) -> dict:
    root = c.execute("SELECT id FROM project_nodes WHERE project_id=? AND "
                     "node_type='root' ORDER BY id LIMIT 1", (pid,)).fetchone()
    fallback = root["id"] if root else None
    idmap = {}
    for i, item in enumerate(draft):
        title = (item.get("title") or "").strip()
        if not title:
            continue
        pidx = item.get("parent_idx")
        par = idmap.get(pidx) if pidx is not None else parent_id
        cur = c.execute(
            "INSERT INTO project_nodes(project_id,parent_id,title,node_type,"
            "content_md,status,priority,owner,start_date,due_date,progress,"
            "sort_order,source_doc_id,source_line,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, par if par is not None else fallback, title[:200],
             item.get("node_type") or "task", item.get("content_md", ""),
             item.get("status", "open"), item.get("priority", "normal"),
             item.get("owner", ""), item.get("start_date", ""),
             item.get("due_date", ""), int(item.get("progress") or 0),
             i, doc_id, int(item.get("source_line") or 0), now_str(), now_str()))
        idmap[item.get("idx", i)] = cur.lastrowid
    _refresh_links(c, pid)
    return {"ok": True, "count": len(idmap),
            "message": "已确认入库 %d 个节点" % len(idmap)}


def upsert_node(c, pid: int, payload: dict) -> dict:
    nid = int(payload.get("id") or 0)
    fields = ("parent_id", "title", "node_type", "content_md", "status",
              "priority", "owner", "start_date", "due_date", "progress", "sort_order")
    if nid:
        sets = [k + "=?" for k in fields if k in payload]
        if not sets:
            return {"ok": False, "message": "没有要修改的字段"}
        c.execute("UPDATE project_nodes SET " + ",".join(sets) + ",updated_at=? "
                  "WHERE id=? AND project_id=?",
                  [payload[k] for k in fields if k in payload] + [now_str(), nid, pid])
    else:
        cols = ["project_id"] + [k for k in fields if k in payload]
        vals = [pid] + [payload[k] for k in fields if k in payload]
        c.execute("INSERT INTO project_nodes(%s,created_at,updated_at) "
                  "VALUES(%s,?,?)" % (",".join(cols), ",".join("?" for _ in cols)),
                  vals + [now_str(), now_str()])
        nid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    _refresh_links(c, pid)
    return {"ok": True, "id": nid, "message": "节点已保存"}


def delete_node(c, pid: int, nid: int) -> dict:
    children = c.execute("SELECT COUNT(*) FROM project_nodes WHERE parent_id=?",
                         (nid,)).fetchone()[0]
    if children:
        return {"ok": False, "message": "请先删除或移动该节点的子节点（%d 个）" % children}
    c.execute("DELETE FROM project_nodes WHERE id=? AND project_id=?", (nid, pid))
    c.execute("DELETE FROM node_links WHERE project_id=? AND (from_node=? OR to_node=?)",
              (pid, nid, nid))
    c.execute("DELETE FROM project_edges WHERE project_id=? AND (from_node=? OR to_node=?)",
              (pid, nid, nid))
    c.execute("DELETE FROM node_refs WHERE node_id=?", (nid,))
    return {"ok": True, "message": "节点已删除"}


def sync_map(c, pid: int, nodes: list) -> dict:
    """把画布上的整棵树同步回库（新增 / 改名 / 换父级 / 调顺序 / 删除）。

    这是编辑器的落盘入口：前端只提交「它现在长什么样」，
    差异由这里算——比逐个节点发请求可靠得多（拖拽换父级会同时影响多条）。
    返回 created / updated / deleted 便于前端提示。
    """
    if not c.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone():
        return {"ok": False, "message": "项目不存在"}
    existing = {dict(r)["id"]: dict(r) for r in c.execute(
        "SELECT id,parent_id,title,sort_order FROM project_nodes WHERE project_id=?",
        (pid,))}
    seen, created, updated = set(), 0, 0

    def walk(items, parent_id, depth=0):
        nonlocal created, updated
        if depth > 12 or not isinstance(items, list):
            return
        for i, it in enumerate(items or []):
            if not isinstance(it, dict):
                continue
            topic = str(it.get("topic") or "").strip().replace("\n", " ")[:200] or "未命名节点"
            raw = it.get("id")
            nid = int(raw) if str(raw).isdigit() and int(raw) in existing else None
            if nid is not None:
                row = existing[nid]
                if (row["title"] != topic or row["parent_id"] != parent_id
                        or row["sort_order"] != i):
                    c.execute("UPDATE project_nodes SET title=?,parent_id=?,sort_order=?,"
                              "updated_at=? WHERE id=? AND project_id=?",
                              (topic, parent_id, i, now_str(), nid, pid))
                    updated += 1
                seen.add(nid)
            else:
                cur = c.execute(
                    "INSERT INTO project_nodes(project_id,parent_id,title,node_type,"
                    "sort_order,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                    (pid, parent_id, topic, "task", i, now_str(), now_str()))
                nid = cur.lastrowid
                created += 1
                seen.add(nid)
            walk(it.get("children"), nid, depth + 1)

    walk(nodes, None)

    gone = [nid for nid in existing if nid not in seen]
    if gone:
        marks = ",".join("?" * len(gone))
        c.execute("DELETE FROM node_links WHERE project_id=? AND (from_node IN (%s) "
                  "OR to_node IN (%s))" % (marks, marks), [pid] + gone + gone)
        c.execute("DELETE FROM project_edges WHERE project_id=? AND (from_node IN (%s) "
                  "OR to_node IN (%s))" % (marks, marks), [pid] + gone + gone)
        c.execute("DELETE FROM node_refs WHERE node_id IN (%s)" % marks, gone)
        c.execute("DELETE FROM project_nodes WHERE project_id=? AND id IN (%s)" % marks,
                  [pid] + gone)
    _refresh_links(c, pid)
    return {"ok": True, "created": created, "updated": updated, "deleted": len(gone),
            "total": len(seen),
            "message": "已保存：新增 %d、修改 %d、删除 %d" % (created, updated, len(gone))}


def attach_doc_branch(c, pid: int, doc_id: int, doc_name: str, nodes: list,
                      doc_label: str = "文档", engine: str = "rule") -> dict:
    """把一份文档的解析结果挂成知识树的一个分支。

    幂等：同一份文档重复上传（或重新解析）时，先删掉它上一次生成的整支，
    避免同一个合同在树里出现两遍。分支节点带 source_doc_id，便于追溯与清理。
    """
    if not c.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone():
        return {"ok": False, "message": "项目不存在"}
    old = [r[0] for r in c.execute(
        "SELECT id FROM project_nodes WHERE project_id=? AND source_doc_id=?",
        (pid, doc_id))]
    if old:
        marks = ",".join("?" * len(old))
        # 先收集整支（含子节点）再一次性删掉
        stack, gone = list(old), []
        while stack:
            nid = stack.pop()
            gone.append(nid)
            stack.extend(r[0] for r in c.execute(
                "SELECT id FROM project_nodes WHERE parent_id=?", (nid,)))
        marks = ",".join("?" * len(gone))
        c.execute("DELETE FROM node_links WHERE project_id=? AND (from_node IN (%s) "
                  "OR to_node IN (%s))" % (marks, marks), [pid] + gone + gone)
        c.execute("DELETE FROM project_edges WHERE project_id=? AND (from_node IN (%s) "
                  "OR to_node IN (%s))" % (marks, marks), [pid] + gone + gone)
        c.execute("DELETE FROM node_refs WHERE node_id IN (%s)" % marks, gone)
        c.execute("DELETE FROM project_nodes WHERE id IN (%s)" % marks, gone)

    root = c.execute("SELECT id FROM project_nodes WHERE project_id=? AND parent_id IS NULL "
                     "ORDER BY sort_order,id LIMIT 1", (pid,)).fetchone()
    parent = root[0] if root else None
    order = c.execute("SELECT COALESCE(MAX(sort_order),-1)+1 FROM project_nodes "
                      "WHERE project_id=? AND parent_id IS ?", (pid, parent)).fetchone()[0]
    title = "📄 %s（%s）" % (str(doc_name)[:60], doc_label)
    cur = c.execute(
        "INSERT INTO project_nodes(project_id,parent_id,title,node_type,content_md,"
        "sort_order,source_doc_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (pid, parent, title, "doc", "由 %s 解析生成（引擎：%s）" %
         (doc_name, "AI" if engine == "ai" else "本地规则"), order, doc_id,
         now_str(), now_str()))
    branch = cur.lastrowid
    added = 1

    def walk(items, parent_id, depth=0):
        nonlocal added
        if depth > 2:
            return
        for i, it in enumerate(items or []):
            t = str((it or {}).get("title") or "").strip()[:120]
            if not t:
                continue
            cur2 = c.execute(
                "INSERT INTO project_nodes(project_id,parent_id,title,node_type,"
                "sort_order,source_doc_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (pid, parent_id, t, (it or {}).get("node_type") or "note", i, doc_id,
                 now_str(), now_str()))
            added += 1
            walk((it or {}).get("children"), cur2.lastrowid, depth + 1)

    walk(nodes, branch)
    _refresh_links(c, pid)
    return {"ok": True, "branch_id": branch, "nodes": added,
            "message": "已生成 %d 个知识树节点" % added}


def add_edge(c, pid: int, payload: dict) -> dict:
    c.execute("INSERT INTO project_edges(project_id,from_node,to_node,relation,"
              "label,created_at) VALUES(?,?,?,?,?,?)",
              (pid, int(payload["from_node"]), int(payload["to_node"]),
               payload.get("relation", "relates"), payload.get("label", ""), now_str()))
    return {"ok": True, "message": "关系已添加"}


def add_ref(c, nid: int, payload: dict) -> dict:
    c.execute("INSERT INTO node_refs(node_id,ref_type,ref_id,created_at) "
              "VALUES(?,?,?,?)", (nid, payload.get("ref_type", ""),
                                  int(payload.get("ref_id") or 0), now_str()))
    return {"ok": True, "message": "关联已添加"}


def export_markdown(c, pid: int) -> str:
    p = c.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not p:
        return ""
    out = ["# %s" % p["name"], "",
           "> 导出自 InquiryCRM 项目知识树 · %s" % now_str(), ""]
    if p["description"]:
        out += [p["description"], ""]
    nodes = [dict(r) for r in c.execute(
        "SELECT * FROM project_nodes WHERE project_id=? ORDER BY sort_order,id", (pid,))]
    by_id = {n["id"]: n for n in nodes}
    def depth(n):
        d, seen = 0, set()
        while n.get("parent_id") and n["parent_id"] in by_id and n["id"] not in seen:
            seen.add(n["id"]); d += 1; n = by_id[n["parent_id"]]
        return d
    for n in nodes:
        lv = min(depth(n) + 1, 6)
        meta = []
        if n["owner"]:
            meta.append("负责人 " + n["owner"])
        if n["due_date"]:
            meta.append("截止 " + n["due_date"])
        if n["status"] and n["status"] != "open":
            meta.append(n["status"])
        out.append("%s %s%s" % ("#" * lv, n["title"],
                                "  · " + " / ".join(meta) if meta else ""))
        if n["content_md"]:
            out += ["", n["content_md"], ""]
    return "\n".join(out)


def export_mermaid(c, pid: int, kind: str = "mindmap") -> str:
    p = c.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not p:
        return ""
    nodes = [dict(r) for r in c.execute(
        "SELECT * FROM project_nodes WHERE project_id=? ORDER BY sort_order,id", (pid,))]
    clean = lambda s: re.sub(r"[()\[\]{}:;#\"']", " ", (s or ""))[:44].strip() or "节点"
    if kind == "gantt":
        lines = ["gantt", "    title %s" % clean(p["name"]),
                 "    dateFormat YYYY-MM-DD", "    section 任务"]
        for n in nodes:
            if n["node_type"] == "root":
                continue
            start = (n["start_date"] or "")[:10] or (p["start_date"] or "")[:10]
            due = (n["due_date"] or "")[:10] or (p["due_date"] or "")[:10]
            if not start:
                start = now_str()[:10]
            if not due or due < start:
                due = start
            mark = ", done" if n["status"] == "done" else ""
            lines.append("    %s :%s%s, %s, %s" %
                         (clean(n["title"]), "a%d" % n["id"], mark, start, due))
        return "\n".join(lines)
    if kind == "flowchart":
        lines = ["flowchart TD"]
        for n in nodes:
            lines.append('    N%d["%s"]' % (n["id"], clean(n["title"])))
        for n in nodes:
            if n["parent_id"]:
                lines.append("    N%d --> N%d" % (n["parent_id"], n["id"]))
        for e in c.execute("SELECT * FROM project_edges WHERE project_id=?", (pid,)):
            lines.append("    N%d -. %s .-> N%d" %
                         (e["from_node"], clean(e["relation"]), e["to_node"]))
        return "\n".join(lines)
    by_id = {n["id"]: n for n in nodes}
    lines = ["mindmap", "  root((%s))" % clean(p["name"])]
    for n in nodes:
        if n["node_type"] == "root":
            continue
        d, cur, seen = 1, n, set()
        while cur.get("parent_id") and cur["parent_id"] in by_id and cur["id"] not in seen:
            seen.add(cur["id"]); d += 1; cur = by_id[cur["parent_id"]]
        lines.append("%s%s" % ("  " * min(d + 1, 7), clean(n["title"])))
    return "\n".join(lines)


def export_json(c, pid: int) -> dict:
    tree = project_tree(c, pid)
    graph = project_graph(c, pid)
    return {"project": tree.get("item"), "nodes": tree.get("nodes"),
            "docs": tree.get("docs"), "edges": graph["edges"],
            "links": graph["links"], "exported_at": now_str()}


def export_obsidian(c, pid: int) -> bytes:
    p = c.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    nodes = [dict(r) for r in c.execute(
        "SELECT * FROM project_nodes WHERE project_id=? ORDER BY sort_order,id", (pid,))]
    buf = io.BytesIO()
    folder = safe_filename(p["name"] if p else "项目", 40)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("%s/_索引.md" % folder, export_markdown(c, pid))
        for n in nodes:
            fm = ["---", "type: %s" % n["node_type"],
                  "status: %s" % n["status"], "owner: %s" % (n["owner"] or ""),
                  "start: %s" % (n["start_date"] or ""),
                  "due: %s" % (n["due_date"] or ""),
                  "progress: %s" % n["progress"],
                  "tags: [inquirycrm, %s]" % folder, "---", ""]
            body = ["# %s" % n["title"], "", n["content_md"] or "", ""]
            back = list(c.execute(
                "SELECT n.title FROM node_links l JOIN project_nodes n "
                "ON n.id=l.from_node WHERE l.project_id=? AND l.to_node=?",
                (pid, n["id"])))
            if back:
                body += ["## 反向链接", ""] + ["- [[%s]]" % r[0] for r in back] + [""]
            refs = _refs(c, n["id"])
            if refs:
                body += ["## 关联业务对象", ""] + [
                    "- %s：%s (#%s)" % (r["ref_type"], r["label"] or "—", r["ref_id"])
                    for r in refs] + [""]
            doc = c.execute("SELECT file_name FROM project_docs WHERE id=?",
                            (n["source_doc_id"] or 0,)).fetchone()
            if doc:
                body += ["## 来源文档", "", doc[0], ""]
            z.writestr("%s/%s.md" % (folder, safe_filename(n["title"])),
                       "\n".join(fm + body))
        z.writestr("%s/_图谱.md" % folder,
                   "# 项目图谱\n\n```mermaid\n%s\n```\n" %
                   export_mermaid(c, pid, "flowchart"))
    return buf.getvalue()
