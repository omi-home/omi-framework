from omi_board.shared.adapters.sqlite.connection import transaction, update_row
from omi_board.shared.domain.errors import BoardError
from ..domain.catalog import (
    EPIC_CHILD_KINDS,
    FILE_ACTIONS,
    KINDS,
    LEVELS,
    LINK_KINDS,
    PRIORITIES,
    RISKS,
    STAGES,
    STAGE_STATUS,
    _FIELDS,
    _NOT_NULL,
    check_value,
    effective_level,
)
from ..domain.cycles import cycle_path

class SqliteItems:
    def __init__(self, conn): self.conn = conn
    def transaction(self): return transaction(self.conn)
    def log_event(self, item_id, actor, field, old, new):
        self.conn.execute("INSERT INTO item_events(item_id, actor, field, old_value, new_value) VALUES (?,?,?,?,?)", (item_id, actor, field, old, new))
    def get_item(self, key):
        row = self.conn.execute("SELECT * FROM items WHERE key=?", (key,)).fetchone()
        if row is None: raise BoardError(f"unknown item {key}")
        return row
    def _key(self, item_id): return None if item_id is None else self.conn.execute("SELECT key FROM items WHERE id=?", (item_id,)).fetchone()[0]
    def _milestone_name(self, item_id): return None if item_id is None else self.conn.execute("SELECT name FROM milestones WHERE id=?", (item_id,)).fetchone()[0]
    def _milestone_id(self, name):
        row = self.conn.execute("SELECT id FROM milestones WHERE project_id=1 AND name=?", (name,)).fetchone()
        if row is None: raise BoardError(f"unknown milestone {name}")
        return row[0]
    def check_parent(self, kind, parent_id):
        if parent_id is None: return
        if kind == "epic": raise BoardError("an epic cannot have a parent")
        parent = self.conn.execute("SELECT key, kind FROM items WHERE id=?", (parent_id,)).fetchone()
        if parent["kind"] == "epic" and kind not in EPIC_CHILD_KINDS:
            raise BoardError(f"a {kind} cannot be in epic {parent['key']}: an epic holds only {', '.join(EPIC_CHILD_KINDS)}; put it under one of those")
    def add_item(self, prefix, kind, title, *, body="", priority="p2", risk=None, level=None, repo=None, parent=None, actor="main"):
        check_value("kind", kind, KINDS); check_value("priority", priority, PRIORITIES); check_value("risk", risk, RISKS); check_value("level", level, LEVELS)
        parent_id = self.get_item(parent)["id"] if parent else None; self.check_parent(kind, parent_id)
        number = self.conn.execute("SELECT coalesce(max(number), 0) + 1 FROM items WHERE project_id=1").fetchone()[0]; key=f"{prefix}-{number}"
        cols={"project_id":1,"number":number,"key":key,"kind":kind,"title":title,"body":body,"priority":priority,"risk":risk,"repo_path":repo,"parent_item_id":parent_id}
        if level is not None: cols["level"]=level
        cur=self.conn.execute(f"INSERT INTO items({', '.join(cols)}) VALUES ({', '.join('?'*len(cols))})", tuple(cols.values())); self.log_event(cur.lastrowid, actor, "created", None, title); return key
    def set_fields(self, key, actor, reason=None, **fields):
        item=self.get_item(key); hand_done=fields.get("status")=="done" and fields.get("stage") is None
        if fields.get("stage") is not None and "status" not in fields:
            check_value("stage", fields["stage"], STAGES)
            if fields["stage"] in STAGE_STATUS: fields["status"]=STAGE_STATUS[fields["stage"]]
        if fields.get("status")=="done" and "stage" not in fields and item["stage"] is not None: fields["stage"]="done"
        cancelling=fields.get("status")=="cancelled"
        if cancelling and not (reason and str(reason).strip()): raise BoardError(f"{key}: cancelled needs a reason (--reason <text>)")
        closing=cancelling or (hand_done and item["status"]!="done")
        if closing and item["stage"] in ("running","fixing","gate","review","merging") and item["status"]!="blocked": raise BoardError(f"{key}: cannot {'cancel' if cancelling else 'set done'} while the squad works on it (stage {item['stage']}); wait for it to stop")
        queued=self.conn.execute("SELECT state FROM merge_queue WHERE item_id=?",(item["id"],)).fetchone()
        if closing and queued is not None and queued[0]=="merging": raise BoardError(f"{key}: cannot {'cancel' if cancelling else 'set done'} while it is merging")
        if reason is not None and not cancelling: raise BoardError("a cancel reason needs --status cancelled")
        if cancelling:
            deps=[r[0] for r in self.conn.execute("SELECT i.key FROM item_dependencies d JOIN items i ON i.id=d.item_id WHERE d.depends_on_item_id=? AND i.status NOT IN ('done','cancelled') ORDER BY i.number",(item["id"],))]
            if deps: raise BoardError(f"{key}: cannot cancel, {', '.join(deps)} depend on it; remove the dependency in the plan first")
            fields.setdefault("stage",None)
        changes={}; shown=[]
        for name,value in fields.items():
            if name not in _FIELDS: raise BoardError(f"unknown field {name}")
            column,allowed=_FIELDS[name]
            if value is None and name in _NOT_NULL: raise BoardError(f"{name} cannot be empty")
            check_value(name,value,allowed); old=item[column]; old_show,new_show=old,value
            if name=="parent": value=self.get_item(value)["id"] if value else None; self.check_parent(item["kind"],value); old_show,new_show=self._key(old),fields[name]
            elif name=="milestone": value=self._milestone_id(value) if value else None; old_show,new_show=self._milestone_name(old),fields[name]
            if old==value: continue
            changes[column]=value; shown.append(name); self.log_event(item["id"],actor,name,old_show,new_show)
        if changes: update_row(self.conn,"items",item["id"],**changes)
        if changes.get("status")=="cancelled": self.log_event(item["id"],actor,"cancelled",None,str(reason).strip()); shown.append("cancelled")
        if closing and changes.get("status") in ("done","cancelled") and self.conn.execute("DELETE FROM merge_queue WHERE item_id=? AND state='queued'",(item["id"],)).rowcount: self.log_event(item["id"],actor,"queue","queued",None); shown.append("queue")
        if changes.get("stage")=="done" or changes.get("status") in ("done","cancelled"):
            from omi_board.coordination import unlock
            unlock(self.conn,key,actor)
        return shown
    def set_files(self,key,files,actor):
        wanted=[]; seen=set()
        for action,path in files:
            check_value("file action",action,FILE_ACTIONS)
            if path not in seen: seen.add(path); wanted.append((action,path))
        iid=self.get_item(key)["id"]; current=[(r["action"],r["path"]) for r in self.conn.execute("SELECT action,path FROM item_files WHERE item_id=? ORDER BY id",(iid,))]
        if current==wanted:return False
        self.conn.execute("DELETE FROM item_files WHERE item_id=?",(iid,)); self.conn.executemany("INSERT INTO item_files(item_id,path,action) VALUES (?,?,?)",[(iid,p,a) for a,p in wanted]); self.log_event(iid,actor,"files",", ".join(p for _,p in current) or None,", ".join(p for _,p in wanted) or None); return True
    def item_dict(self,row,full=False):
        iid=row["id"]; d={"key":row["key"],"kind":row["kind"],"title":row["title"],"status":row["status"],"stage":row["stage"],"priority":row["priority"],"assignee":row["assignee"],"risk":row["risk"],"level":row["level"],"effective_level":effective_level(row["level"],row["risk"]),"estimate":row["estimate"],"repo":row["repo_path"],"plan_task_number":row["plan_task_number"],"parent":self._key(row["parent_item_id"]),"milestone":self._milestone_name(row["milestone_id"]),"labels":[r[0] for r in self.conn.execute("SELECT label FROM item_labels WHERE item_id=? ORDER BY label",(iid,))],"files":[{"action":r[0],"path":r[1]} for r in self.conn.execute("SELECT action,path FROM item_files WHERE item_id=? ORDER BY id",(iid,))],"depends_on":[r[0] for r in self.conn.execute("SELECT i.key FROM item_dependencies d JOIN items i ON i.id=d.depends_on_item_id WHERE d.item_id=? ORDER BY i.number",(iid,))],"links":[{"kind":r[0],"target":r[1]} for r in self.conn.execute("SELECT kind,target FROM item_links WHERE item_id=? ORDER BY id",(iid,))]}
        if full:d["body"]=row["body"]
        return d
    def list_items(self,**filters):
        where=["i.project_id=1"]; params=[]
        for col,val in (("i.status",filters.get("status")),("i.stage",filters.get("stage")),("i.kind",filters.get("kind")),("i.assignee",filters.get("assignee")),("i.repo_path",filters.get("repo")),("m.name",filters.get("milestone"))):
            if val is not None:where.append(f"{col}=?");params.append(val)
        if filters.get("label") is not None:where.append("EXISTS (SELECT 1 FROM item_labels l WHERE l.item_id=i.id AND l.label=?)");params.append(filters["label"])
        return self.conn.execute("SELECT i.* FROM items i LEFT JOIN milestones m ON m.id=i.milestone_id WHERE "+" AND ".join(where)+" ORDER BY i.number",params).fetchall()
    def history(self,key):
        iid=self.get_item(key)["id"]; return [{"at":r["created_at"],"actor":r["actor"],"field":r["field"],"old":r["old_value"],"new":r["new_value"]} for r in self.conn.execute("SELECT * FROM item_events WHERE item_id=? ORDER BY id",(iid,))]
    def label(self,key,label,actor,remove=False):
        iid=self.get_item(key)["id"]; sql="DELETE FROM item_labels WHERE item_id=? AND label=?" if remove else "INSERT OR IGNORE INTO item_labels(item_id,label) VALUES (?,?)"; n=self.conn.execute(sql,(iid,label)).rowcount
        if n:self.log_event(iid,actor,"label",label if remove else None,None if remove else label)
        return bool(n)
    def link(self,key,kind,target,actor,remove=False):
        check_value("link kind",kind,LINK_KINDS); iid=self.get_item(key)["id"]; sql="DELETE FROM item_links WHERE item_id=? AND kind=? AND target=?" if remove else "INSERT OR IGNORE INTO item_links(item_id,kind,target) VALUES (?,?,?)"; n=self.conn.execute(sql,(iid,kind,target)).rowcount
        if n:self.log_event(iid,actor,"link",f"{kind}:{target}" if remove else None,None if remove else f"{kind}:{target}")
        return bool(n)
    def dependency(self,key,on_key,actor,remove=False):
        item,other=self.get_item(key),self.get_item(on_key)
        if item["id"]==other["id"]:raise BoardError(f"{key} cannot depend on itself")
        if not remove:
            path=cycle_path(item["id"],other["id"],lambda i:[r[0] for r in self.conn.execute("SELECT depends_on_item_id FROM item_dependencies WHERE item_id=?",(i,))])
            if path:raise BoardError("dependency cycle: "+" -> ".join(self._key(i) for i in path))
        sql="DELETE FROM item_dependencies WHERE item_id=? AND depends_on_item_id=?" if remove else "INSERT OR IGNORE INTO item_dependencies(item_id,depends_on_item_id) VALUES (?,?)"; n=self.conn.execute(sql,(item["id"],other["id"])).rowcount
        if n:self.log_event(item["id"],actor,"depends_on",on_key if remove else None,None if remove else on_key)
        return bool(n)
