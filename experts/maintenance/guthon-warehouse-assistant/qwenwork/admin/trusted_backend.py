"""千问办公可信后台入口。不要把此模块、员工票据或写入策略放入专家包。

session 必须由后台鉴别并绑定当前企业与员工。bindings、project_id 的授权范围、
auto_add 和 state_path 均由受信服务控制，不能直接取自模型。只有显式 True
允许为本员工首次安装。安装不授予 WMS 权限，业务工具仍由当前项目按本人核权。

state_path 指向同一后台所有进程共享的本机私有专用持久文件。先准备受限目录，
Windows 上须设置目录 ACL。禁止放到共享盘、临时目录或每次运行重置。多机部署
须将同一员工路由到同一状态库。文件遗失、损坏或回滚时应停用自动安装并人工核对。
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
from uuid import UUID

from connector_install import EmployeeSession, ensure_connector


_FIELDS = {"organization_id", "employee_id", "project_id", "connector_id", "auth_type"}


def _valid(value):
    return type(value) is str and bool(value) and value.isprintable() and value == value.strip()


def _select(session, bindings, project_id):
    if not isinstance(session, EmployeeSession):
        return "no_permission"
    owner = (session.organization_id, session.employee_id)
    if not all(map(_valid, owner)) or (project_id is not None and not _valid(project_id)):
        return "no_permission"
    if not isinstance(bindings, list) or not bindings:
        return "not_configured"
    projects, resources = {}, set()
    for row in bindings:
        if type(row) is not dict or set(row) != _FIELDS or not all(map(_valid, row.values())):
            return "not_configured"
        if (row["organization_id"], row["employee_id"]) != owner:
            continue
        auth, project = row["auth_type"], row["project_id"]
        if auth not in ("oauth", "dynamic_token"):
            return "not_configured"
        try:
            uid = UUID(row["connector_id"])
        except ValueError:
            return "not_configured"
        if not uid.int or str(uid) != row["connector_id"].lower():
            return "not_configured"
        if project in projects or uid in resources:
            return "ambiguous"
        projects[project] = (str(uid), auth)
        resources.add(uid)
    if not projects:
        return "no_permission"
    if project_id is None:
        if len(projects) != 1:
            return "choose_project"
        project_id = next(iter(projects))
    if project_id not in projects:
        return "no_permission"
    return ((*owner, project_id), *projects[project_id])


def _open(path):
    # Never accept SQLite special names, URIs or a path redirected through a link.
    p = Path(path)
    if (not p.is_absolute() or str(p).startswith(("//", "\\\\")) or ".." in p.parts
            or p.is_symlink() or p.resolve() != p):
        raise ValueError
    try:
        fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    info = p.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError
    return sqlite3.connect(p.as_uri() + "?mode=rw", uri=True, timeout=5, isolation_level=None)


def _run(db, session, key, resource, auth, auto_add):
    # Only an opaque key and an observed bit are stored. The project alias, credential
    # and employee-entered business data are never written. Renaming a project or
    # refreshing a token must not create a second installation.
    marker = hashlib.sha256(json.dumps([key[0], key[1], resource]).encode()).digest()
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS installs (marker BLOB PRIMARY KEY NOT NULL,"
               " observed INTEGER NOT NULL CHECK(observed IN (0, 1))) WITHOUT ROWID")

    def previous():
        return db.execute("SELECT observed FROM installs WHERE marker=?", (marker,)).fetchone()

    def reserve():
        # Autocommit makes this durable *before* the network write, even on process death.
        return db.execute("INSERT INTO installs VALUES (?,0) ON CONFLICT(marker) DO NOTHING",
                          (marker,)).rowcount == 1

    status = ensure_connector(
        session, project_id=key[2], approved={key: resource},
        allow_install=auto_add is True and previous() is None,
        before_install=reserve, expected_auth_type=auth,
    )
    if status in ("installed", "already_installed", "disabled"):
        try:
            db.execute("INSERT INTO installs VALUES (?,1) ON CONFLICT(marker) DO UPDATE "
                       "SET observed=1 WHERE observed=0", (marker,))
        except sqlite3.Error:
            return "install_unknown" if status == "installed" else "check_failed"
    elif status == "not_installed" and previous() == (0,):
        return "install_unknown"
    return status


def handle_connection(session, *, bindings, project_id=None, auto_add=False, state_path) -> str:
    """Check an approved personal project, auto-install at most once if explicitly enabled."""
    selected = _select(session, bindings, project_id)
    if isinstance(selected, str):
        return selected
    try:
        with closing(_open(state_path)) as db:
            return _run(db, session, *selected, auto_add)
    except (OSError, ValueError, TypeError, RuntimeError, sqlite3.Error):
        return "check_failed"
