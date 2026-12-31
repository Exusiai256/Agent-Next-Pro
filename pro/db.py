"""Agent Next Pro 的本地数据层

SQLite 一张库：会话、消息、配置档案、设置
和 Flash 版的 JSON 文件是两套架构，互不影响
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from . import secrets


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


DEFAULT_PROFILE: dict[str, Any] = {
    "base_url": "https://api.deepseek.com",
    "api_key": "",
    "model": "deepseek-chat",
    "api_style": "openai",
    "max_tokens": 4096,
    "temperature": 0.7,
    "top_p": 1.0,
    "reasoning_effort": "off",
    "send_thinking_off": 0,
    "system_prompt": "你是一个靠谱、直接、不绕弯子的助手。默认用中文回答。",
    "stream": 1,
    "timeout": 120,
}


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self.conn.close()


    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    base_url TEXT NOT NULL,
                    api_key TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL,
                    max_tokens INTEGER NOT NULL DEFAULT 4096,
                    temperature REAL NOT NULL DEFAULT 0.7,
                    top_p REAL NOT NULL DEFAULT 1.0,
                    reasoning_effort TEXT NOT NULL DEFAULT 'off',
                    system_prompt TEXT NOT NULL DEFAULT '',
                    stream INTEGER NOT NULL DEFAULT 1,
                    timeout INTEGER NOT NULL DEFAULT 120,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL DEFAULT '新对话',
                    profile_id INTEGER,
                    system_prompt TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    active_leaf INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(profile_id) REFERENCES profiles(id) ON DELETE SET NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    reasoning TEXT NOT NULL DEFAULT '',
                    attachments TEXT NOT NULL DEFAULT '[]',
                    model TEXT NOT NULL DEFAULT '',
                    usage TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0,
                    tool_calls TEXT NOT NULL DEFAULT '[]',
                    tool_call_id TEXT NOT NULL DEFAULT '',
                    tool_name TEXT NOT NULL DEFAULT '',
                    parent_id INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_messages_session
                    ON messages(session_id, position);
                """
            )
            columns = {
                row["name"]
                for row in self.conn.execute("PRAGMA table_info(profiles)").fetchall()
            }
            if "reasoning_effort" not in columns:
                self.conn.execute(
                    "ALTER TABLE profiles ADD COLUMN reasoning_effort TEXT NOT NULL DEFAULT 'off'"
                )
            if "send_thinking_off" not in columns:
                self.conn.execute(
                    "ALTER TABLE profiles ADD COLUMN send_thinking_off INTEGER NOT NULL DEFAULT 0"
                )
            if "api_style" not in columns:
                self.conn.execute(
                    "ALTER TABLE profiles ADD COLUMN api_style TEXT NOT NULL DEFAULT 'openai'"
                )
            session_columns = {
                row["name"]
                for row in self.conn.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "system_prompt" not in session_columns:
                self.conn.execute(
                    "ALTER TABLE sessions ADD COLUMN system_prompt TEXT NOT NULL DEFAULT ''"
                )
            if "active_leaf" not in session_columns:
                self.conn.execute(
                    "ALTER TABLE sessions ADD COLUMN active_leaf INTEGER NOT NULL DEFAULT 0"
                )
            message_columns = {
                row["name"]
                for row in self.conn.execute("PRAGMA table_info(messages)").fetchall()
            }
            # HARNESS 工具消息：老库只补列，不动已有数据
            if "tool_calls" not in message_columns:
                self.conn.execute(
                    "ALTER TABLE messages ADD COLUMN tool_calls TEXT NOT NULL DEFAULT '[]'"
                )
            if "tool_call_id" not in message_columns:
                self.conn.execute(
                    "ALTER TABLE messages ADD COLUMN tool_call_id TEXT NOT NULL DEFAULT ''"
                )
            if "tool_name" not in message_columns:
                self.conn.execute(
                    "ALTER TABLE messages ADD COLUMN tool_name TEXT NOT NULL DEFAULT ''"
                )
            if "parent_id" not in message_columns:
                self.conn.execute(
                    "ALTER TABLE messages ADD COLUMN parent_id INTEGER NOT NULL DEFAULT 0"
                )
                # 老库按 position 顺序串成一条主干；position 不是连续的，用 id 顺序更稳
                rows = self.conn.execute(
                    "SELECT id FROM messages ORDER BY session_id, position, id"
                ).fetchall()
                previous_session = None
                previous_id = 0
                for row in rows:
                    row_session = self.conn.execute(
                        "SELECT session_id FROM messages WHERE id = ?", (row["id"],)
                    ).fetchone()["session_id"]
                    parent = previous_id if row_session == previous_session else 0
                    self.conn.execute(
                        "UPDATE messages SET parent_id = ? WHERE id = ?",
                        (parent, row["id"]),
                    )
                    previous_session = row_session
                    previous_id = int(row["id"])
                self.conn.execute(
                    "UPDATE sessions SET active_leaf = COALESCE("
                    "(SELECT m.id FROM messages m WHERE m.session_id = sessions.id "
                    "ORDER BY m.position DESC, m.id DESC LIMIT 1), 0)"
                )
            had_fts = self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages_fts'"
            ).fetchone()
            if had_fts:
                self.conn.executescript(
                    """
                    DROP TRIGGER IF EXISTS messages_ai;
                    DROP TRIGGER IF EXISTS messages_ad;
                    DROP TRIGGER IF EXISTS messages_au;
                    DROP TABLE IF EXISTS messages_fts;
                    """
                )
                self.conn.commit()
                try:
                    self.conn.execute("VACUUM")
                except sqlite3.OperationalError:
                    pass
            self._fts = False
            self.conn.commit()


    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self.conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return row["value"]

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )
            self.conn.commit()


    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM profiles ORDER BY id"
            ).fetchall()
        profiles = []
        for row in rows:
            item = dict(row)
            item["api_key"] = secrets.unprotect(item.get("api_key", ""))
            profiles.append(item)
        return profiles

    def get_profile(self, profile_id: int | None) -> dict[str, Any] | None:
        if not profile_id:
            return None
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM profiles WHERE id = ?", (profile_id,)
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["api_key"] = secrets.unprotect(item.get("api_key", ""))
        return item

    def save_profile(self, profile: dict[str, Any]) -> int:
        stamp = now_iso()
        stored = dict(DEFAULT_PROFILE)
        stored.update(
            {key: value for key, value in profile.items() if key in stored or key in ("name",)}
        )
        stored["api_key"] = secrets.protect(str(stored.get("api_key", "")))
        style = str(stored.get("api_style") or "openai").lower()
        if style not in ("openai", "anthropic", "xai"):
            style = "openai"
        stored["api_style"] = style
        name = str(profile.get("name") or "未命名配置").strip()[:60]
        fields = (
            name,
            str(stored["base_url"]).strip(),
            stored["api_key"],
            str(stored["model"]).strip(),
            style,
            int(stored["max_tokens"]),
            float(stored["temperature"]),
            float(stored["top_p"]),
            str(stored.get("reasoning_effort") or "off").lower(),
            1 if stored.get("send_thinking_off") else 0,
            str(stored["system_prompt"]),
            1 if stored["stream"] else 0,
            int(stored["timeout"]),
            stamp,
            stamp,
        )
        with self._lock:
            if profile.get("id"):
                self.conn.execute(
                    """
                    UPDATE profiles SET name=?, base_url=?, api_key=?, model=?,
                      api_style=?, max_tokens=?, temperature=?, top_p=?, reasoning_effort=?,
                      send_thinking_off=?, system_prompt=?, stream=?, timeout=?,
                      updated_at=? WHERE id=?
                    """,
                    fields[:-1] + (int(profile["id"]),),
                )
                profile_id = int(profile["id"])
            else:
                cursor = self.conn.execute(
                    """
                    INSERT INTO profiles(name, base_url, api_key, model, api_style, max_tokens,
                      temperature, top_p, reasoning_effort, send_thinking_off,
                      system_prompt, stream, timeout, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    fields,
                )
                profile_id = int(cursor.lastrowid)
            self.conn.commit()
        return profile_id

    def delete_profile(self, profile_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
            self.conn.commit()

    def ensure_default_profile(self) -> int:
        profiles = self.list_profiles()
        if profiles:
            active = self.get_setting("active_profile_id")
            if active and any(p["id"] == active for p in profiles):
                return int(active)
            self.set_setting("active_profile_id", profiles[0]["id"])
            return int(profiles[0]["id"])
        profile_id = self.save_profile({"name": "DeepSeek", **DEFAULT_PROFILE})
        self.set_setting("active_profile_id", profile_id)
        return profile_id


    def create_session(
        self,
        title: str = "新对话",
        profile_id: int | None = None,
        prompt: str = "",
    ) -> int:
        stamp = now_iso()
        if profile_id is None:
            profile_id = self.get_setting("active_profile_id")
        with self._lock:
            cursor = self.conn.execute(
                "INSERT INTO sessions(title, profile_id, system_prompt, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (title, profile_id, prompt or "", stamp, stamp),
            )
            self.conn.commit()
            return int(cursor.lastrowid)

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT s.*, COUNT(m.id) AS message_count
                FROM sessions s
                LEFT JOIN messages m ON m.session_id = s.id
                GROUP BY s.id
                ORDER BY s.updated_at DESC, s.id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_session(self, session_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return dict(row) if row else None

    def rename_session(self, session_id: int, title: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (title.strip()[:80] or "新对话", now_iso(), session_id),
            )
            self.conn.commit()

    def set_session_profile(self, session_id: int, profile_id: int | None) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE sessions SET profile_id = ? WHERE id = ?",
                (profile_id, session_id),
            )
            self.conn.commit()

    def set_session_prompt(self, session_id: int, prompt: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE sessions SET system_prompt = ?, updated_at = ? WHERE id = ?",
                (prompt or "", now_iso(), session_id),
            )
            self.conn.commit()

    def delete_session(self, session_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self.conn.commit()

    # ---- 分支（同一会话内的消息树，不另开会话） ----
    def _effective_parents_locked(self, session_id: int) -> dict[int, int]:
        """读取时还原『老数据的一条直线』。

        旧库（没有分叉功能时写入的消息）parent_id 全是 0；如果直接按 parent_id
        连树，每条消息都会变成根，读出来就只剩最后一条。这里只在内存里还原，
        不改数据库：在所有消息都还没挂上父节点之前的那段老数据，按 position
        顺序当成一条直线；第一个带有效父节点的消息之后的 parent_id=0 才是真正
        的新分支起点。返回 {消息 id: 有效父 id}。
        """
        rows = self.conn.execute(
            "SELECT id, parent_id FROM messages WHERE session_id = ? ORDER BY position, id",
            (session_id,),
        ).fetchall()
        ids = {int(row["id"]) for row in rows}
        parents: dict[int, int] = {}
        first_linked: int | None = None
        for row in rows:
            stored = int(row["parent_id"] or 0)
            if stored and stored != int(row["id"]) and stored in ids:
                first_linked = int(row["id"])
                break
        previous = 0
        for row in rows:
            mid = int(row["id"])
            stored = int(row["parent_id"] or 0)
            if stored and stored != mid and stored in ids:
                parent = stored
            elif first_linked is not None and mid == first_linked:
                parent = stored
            elif first_linked is None or mid < first_linked:
                # 老数据（或尚未接上树的前缀）：当作上一条消息的延续
                parent = previous
            else:
                parent = 0
            parents[mid] = parent
            previous = mid
        return parents

    def _active_leaf_locked(self, session_id: int) -> int:
        row = self.conn.execute(
            "SELECT active_leaf FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        leaf = int(row["active_leaf"] or 0) if row else 0
        if leaf:
            exists = self.conn.execute(
                "SELECT 1 FROM messages WHERE id = ? AND session_id = ?",
                (leaf, session_id),
            ).fetchone()
            if exists:
                return leaf
        last = self.conn.execute(
            "SELECT id FROM messages WHERE session_id = ? "
            "ORDER BY position DESC, id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        return int(last["id"]) if last else 0

    def active_leaf(self, session_id: int) -> int:
        with self._lock:
            return self._active_leaf_locked(session_id)

    def set_active_leaf(self, session_id: int, message_id: int) -> None:
        with self._lock:
            exists = self.conn.execute(
                "SELECT 1 FROM messages WHERE id = ? AND session_id = ?",
                (message_id, session_id),
            ).fetchone()
            if not exists:
                return
            self.conn.execute(
                "UPDATE sessions SET active_leaf = ? WHERE id = ?",
                (int(message_id), session_id),
            )
            self.conn.commit()

    def _path_locked(self, session_id: int, leaf_id: int | None = None) -> list[int]:
        """从叶子沿 parent_id 走到根，返回 root → leaf 的消息 id 列表。"""
        leaf = int(leaf_id) if leaf_id else self._active_leaf_locked(session_id)
        if not leaf:
            return []
        parents = self._effective_parents_locked(session_id)
        if leaf not in parents:
            return []
        chain: list[int] = []
        seen: set[int] = set()
        current = leaf
        while current and current not in seen:
            seen.add(current)
            chain.append(current)
            current = int(parents.get(current, 0) or 0)
        chain.reverse()
        return chain

    def _children_locked(self, session_id: int) -> dict[int, list[int]]:
        children: dict[int, list[int]] = {}
        rows = self.conn.execute(
            "SELECT id, parent_id FROM messages WHERE session_id = ? ORDER BY position, id",
            (session_id,),
        ).fetchall()
        parents = self._effective_parents_locked(session_id)
        for row in rows:
            mid = int(row["id"])
            children.setdefault(int(parents.get(mid, 0) or 0), []).append(mid)
        return children

    def _descendant_leaf_locked(
        self, session_id: int, message_id: int, children: dict[int, list[int]] | None = None
    ) -> int:
        children = children if children is not None else self._children_locked(session_id)
        current = int(message_id)
        while children.get(current):
            current = children[current][-1]
        return current

    def messages(
        self, session_id: int, leaf_id: int | None = None
    ) -> list[dict[str, Any]]:
        """当前分支路径上的消息（root → leaf）；旧调用不传 leaf 就是当前激活分支。"""
        with self._lock:
            path = self._path_locked(session_id, leaf_id)
            if not path:
                return []
            placeholders = ",".join("?" for _ in path)
            rows = self.conn.execute(
                f"SELECT * FROM messages WHERE id IN ({placeholders})", path
            ).fetchall()
        by_id = {int(row["id"]): self._decode_message(dict(row)) for row in rows}
        result = [by_id[mid] for mid in path if mid in by_id]
        # 挂上分支元数据：label（1 / 1-1 / 1-1-1…）、同组兄弟、分支数量
        with self._lock:
            children = self._children_locked(session_id)
            effective = self._effective_parents_locked(session_id)
        # 返回给界面的 parent_id 也用还原后的有效父节点（老库读出来也能正确分叉）
        for node in result:
            mid = int(node["id"])
            node["parent_id"] = int(effective.get(mid, node.get("parent_id") or 0) or 0)
        # 编号规则：主干一路是 1；某个节点出现多个兄弟分支时，第一个继承父编号，
        # 后面的依次编成 1-1、1-2…；再往下分叉就是 1-1-1、1-1-2…（只在分叉处加后缀）。
        labels: dict[int, str] = {}
        meta: dict[int, dict[str, Any]] = {}
        for node in result:
            mid = int(node["id"])
            parent = int(node["parent_id"] or 0)
            siblings = children.get(parent, [mid])
            parent_label = labels.get(parent, "1") if parent else "1"
            if len(siblings) > 1:
                try:
                    index = siblings.index(mid)
                except ValueError:
                    index = 0
                label = parent_label if index == 0 else f"{parent_label}-{index}"
            else:
                label = parent_label
            labels[mid] = label
            meta[mid] = {
                "branch_label": label,
                "branch_count": len(siblings) if len(siblings) > 1 else 0,
                "branch_index": siblings.index(mid) + 1 if mid in siblings else 1,
                "branch_siblings": list(siblings),
                "branch_parent": parent,
                # 每个兄弟分支的编号（1 / 1-1 / 1-1-1…），给界面上的分支切换条用
                "branch_labels": [
                    {
                        "id": sibling_id,
                        "label": parent_label if index == 0 else f"{parent_label}-{index}",
                        "active": sibling_id == mid,
                    }
                    for index, sibling_id in enumerate(siblings)
                ]
                if len(siblings) > 1
                else [],
            }
        for node in result:
            node.update(meta.get(int(node["id"]), {}))
        return result

    def switch_branch(self, session_id: int, message_id: int) -> bool:
        """切到某个兄弟分支：把激活叶子设成该节点所在子树里最新的那条。"""
        with self._lock:
            row = self.conn.execute(
                "SELECT id FROM messages WHERE id = ? AND session_id = ?",
                (int(message_id), session_id),
            ).fetchone()
            if not row:
                return False
            children = self._children_locked(session_id)
            leaf = self._descendant_leaf_locked(session_id, int(message_id), children)
            self.conn.execute(
                "UPDATE sessions SET active_leaf = ? WHERE id = ?",
                (leaf, session_id),
            )
            self.conn.commit()
            return True

    def add_message(
        self,
        session_id: int,
        role: str,
        content: str,
        reasoning: str = "",
        attachments: list[dict] | None = None,
        model: str = "",
        usage: dict | None = None,
        tool_calls: list[dict] | None = None,
        tool_call_id: str = "",
        tool_name: str = "",
        parent_id: int | None = None,
    ) -> dict[str, Any]:
        stamp = now_iso()
        with self._lock:
            row = self.conn.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM messages "
                "WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            position = int(row["next"])
            if parent_id is None:
                parent = self._active_leaf_locked(session_id)
            else:
                parent = int(parent_id or 0)
                if parent:
                    exists = self.conn.execute(
                        "SELECT 1 FROM messages WHERE id = ? AND session_id = ?",
                        (parent, session_id),
                    ).fetchone()
                    if not exists:
                        parent = 0
            cursor = self.conn.execute(
                """
                INSERT INTO messages(session_id, role, content, reasoning, attachments,
                  model, usage, created_at, position, tool_calls, tool_call_id, tool_name,
                  parent_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    role,
                    content,
                    reasoning,
                    json.dumps(attachments or [], ensure_ascii=False),
                    model,
                    json.dumps(usage or {}, ensure_ascii=False),
                    stamp,
                    position,
                    json.dumps(tool_calls or [], ensure_ascii=False),
                    tool_call_id or "",
                    tool_name or "",
                    parent,
                ),
            )
            new_id = int(cursor.lastrowid)
            self.conn.execute(
                "UPDATE sessions SET updated_at = ?, active_leaf = ? WHERE id = ?",
                (stamp, new_id, session_id),
            )
            if role == "user":
                title = self.conn.execute(
                    "SELECT title FROM sessions WHERE id = ?", (session_id,)
                ).fetchone()
                if title and str(title["title"]).strip() in ("", "新对话"):
                    clean = " ".join(content.split())
                    new_title = (clean[:30] + "…") if len(clean) > 30 else clean
                    self.conn.execute(
                        "UPDATE sessions SET title = ? WHERE id = ?",
                        (new_title or "新对话", session_id),
                    )
            self.conn.commit()
            message_id = int(cursor.lastrowid)
        return self.get_message(message_id) or {}

    @staticmethod
    def _decode_message(item: dict[str, Any]) -> dict[str, Any]:
        for key, fallback in (("attachments", []), ("usage", {}), ("tool_calls", [])):
            try:
                value = json.loads(item.get(key) or json.dumps(fallback))
            except (json.JSONDecodeError, TypeError):
                value = fallback
            item[key] = value if isinstance(value, type(fallback)) else fallback
        item["tool_call_id"] = str(item.get("tool_call_id") or "")
        item["tool_name"] = str(item.get("tool_name") or "")
        return item

    def get_message(self, message_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM messages WHERE id = ?", (message_id,)
            ).fetchone()
        if not row:
            return None
        return self._decode_message(dict(row))

    def update_message(self, message_id: int, **fields: Any) -> None:
        allowed = {
            "content",
            "reasoning",
            "attachments",
            "usage",
            "model",
            "tool_calls",
            "tool_call_id",
            "tool_name",
        }
        assignments = []
        values = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "attachments":
                value = json.dumps(value or [], ensure_ascii=False)
            elif key == "usage":
                value = json.dumps(value or {}, ensure_ascii=False)
            elif key == "tool_calls":
                value = json.dumps(value or [], ensure_ascii=False)
            assignments.append(f"{key} = ?")
            values.append(value)
        if not assignments:
            return
        with self._lock:
            self.conn.execute(
                f"UPDATE messages SET {', '.join(assignments)} WHERE id = ?",
                (*values, message_id),
            )
            self.conn.commit()

    def delete_messages_from_position(self, session_id: int, position: int) -> None:
        with self._lock:
            self.conn.execute(
                "DELETE FROM messages WHERE session_id = ? AND position >= ?",
                (session_id, position),
            )
            self.conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now_iso(), session_id),
            )
            # 激活叶子可能已被删掉：回退到当前最新消息
            self.conn.execute(
                "UPDATE sessions SET active_leaf = COALESCE("
                "(SELECT m.id FROM messages m WHERE m.session_id = sessions.id "
                "ORDER BY m.position DESC, m.id DESC LIMIT 1), 0) WHERE id = ?",
                (session_id,),
            )
            self.conn.commit()

    def delete_subtree(self, session_id: int, message_id: int) -> int:
        """删掉某条消息以及它下面的所有分支；激活叶子退回其父节点（或最新剩余消息）。"""
        with self._lock:
            row = self.conn.execute(
                "SELECT id, parent_id FROM messages WHERE id = ? AND session_id = ?",
                (int(message_id), session_id),
            ).fetchone()
            if not row:
                return 0
            # 用还原后的有效父子关系找整棵子树（老数据的 parent_id 还是 0）
            parents = self._effective_parents_locked(session_id)
            children_map: dict[int, list[int]] = {}
            for mid, pid in parents.items():
                children_map.setdefault(pid, []).append(mid)
            ids = [int(row["id"])]
            frontier = [int(row["id"])]
            while frontier:
                frontier = [
                    child
                    for current in frontier
                    for child in children_map.get(current, [])
                    if child not in ids
                ]
                ids.extend(frontier)
            placeholders = ",".join("?" for _ in ids)
            self.conn.execute(f"DELETE FROM messages WHERE id IN ({placeholders})", ids)
            parent = int(parents.get(int(row["id"]), row["parent_id"] or 0) or 0)
            if parent:
                exists = self.conn.execute(
                    "SELECT 1 FROM messages WHERE id = ? AND session_id = ?",
                    (parent, session_id),
                ).fetchone()
                if not exists:
                    parent = 0
            if not parent:
                last = self.conn.execute(
                    "SELECT id FROM messages WHERE session_id = ? "
                    "ORDER BY position DESC, id DESC LIMIT 1",
                    (session_id,),
                ).fetchone()
                parent = int(last["id"]) if last else 0
            self.conn.execute(
                "UPDATE sessions SET active_leaf = ?, updated_at = ? WHERE id = ?",
                (parent, now_iso(), session_id),
            )
            self.conn.commit()
            return len(ids)

    def search(self, query: str, limit: int = 60) -> list[dict[str, Any]]:
        query = query.strip()
        if not query:
            return []
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT m.*, s.title AS session_title
                FROM messages m
                JOIN sessions s ON s.id = m.session_id
                WHERE m.content LIKE ? OR m.reasoning LIKE ?
                ORDER BY m.id DESC
                LIMIT ?
                """,
                (f"%{query}%", f"%{query}%", limit),
            ).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            blob = item["content"] or item["reasoning"]
            index = blob.lower().find(query.lower())
            left = max(0, index - 35) if index >= 0 else 0
            item["snippet"] = " ".join(blob[left : left + 100].split())
            results.append(item)
        return results

    def usage_summary(self) -> dict[str, Any]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT m.usage, m.model, s.title AS session_title, m.session_id
                FROM messages m JOIN sessions s ON s.id = m.session_id
                WHERE m.usage != '{}'
                """
            ).fetchall()
        total = 0
        prompt = 0
        completion = 0
        requests = 0
        by_model: dict[str, int] = {}
        for row in rows:
            try:
                usage = json.loads(row["usage"] or "{}")
            except json.JSONDecodeError:
                continue
            value = int(usage.get("total_tokens") or 0)
            if not value:
                continue
            requests += 1
            total += value
            prompt += int(usage.get("prompt_tokens") or 0)
            completion += int(usage.get("completion_tokens") or 0)
            model = row["model"] or "未知模型"
            by_model[model] = by_model.get(model, 0) + value
        return {
            "total": total,
            "prompt": prompt,
            "completion": completion,
            "requests": requests,
            "by_model": by_model,
        }
