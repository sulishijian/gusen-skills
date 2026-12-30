"""千问办公企业标准版 SkillHub 连接器安装，仅由可信后台导入。

后台须绑定当前员工的千问办公 Bearer 会话、已审定的项目连接器及写入策略，
串行并持久化安装尝试。不要从模型参数或附件构造会话、映射或授权。
成功只说明当前用户已启用该连接器，仍需在宿主核验 WMS 本人授权与权限。
接口契约见 https://docs.qwenwork.cn/developer-standard/open-api
"""

from __future__ import annotations

import http.client
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from uuid import UUID


@dataclass(frozen=True, slots=True)
class EmployeeSession:
    organization_id: str
    employee_id: str
    access_token: str = field(repr=False)
    scopes: frozenset[str]


_INSTALLS = "/v1/resources/installs"
_READ_SCOPES = {"skillhub.catalog.read", "skillhub.install.read"}
_EMPLOYEE_AUTH = ("oauth", "dynamic_token")
_MAX_BYTES = 2 * 1024 * 1024


class _Ambiguous(ValueError):
    pass


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError
        obj[key] = value
    return obj


def _request(session: EmployeeSession, path: str, payload: dict | None = None) -> dict:
    # Fixed TLS origin, no redirect, ambient proxy, cookies, retry or error-body logging.
    conn = http.client.HTTPSConnection("openapi.qwenwork.cn", timeout=10)
    headers = {"Authorization": "Bearer " + session.access_token, "Accept": "application/json"}
    try:
        if payload is None:
            conn.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            conn.request("POST", path, body=json.dumps(payload).encode(), headers=headers)
        with conn.getresponse() as response:
            if response.status in (401, 403, 404):
                raise PermissionError
            if response.status != (200 if payload is None else 201):
                raise ValueError
            if response.headers.get_content_type() != "application/json":
                raise ValueError
            declared = response.headers.get("Content-Length")
            body = response.read(_MAX_BYTES + 1)
            if len(body) > _MAX_BYTES or (declared is not None and int(declared) != len(body)):
                raise ValueError
            data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
            if not isinstance(data, dict):
                raise ValueError
            return data
    finally:
        conn.close()


def _uuid(value: str) -> str:
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError
    parsed = UUID(value)
    if not parsed.int or str(parsed) != value.lower():
        raise ValueError
    return str(parsed)


def _identity(record: dict) -> tuple[str, str]:
    if not isinstance(record, dict) or record["resource_type"] != "connector":
        raise ValueError
    if record["resource_origin"] not in ("org", "public"):
        raise ValueError
    return record["resource_origin"], _uuid(record["resource_id"])


def _find_install(session: EmployeeSession, resource_id: str, display_name: str) -> dict | None:
    cursor = 0
    seen = set()
    match = None
    # Scan every page, including after a match, so a conflict cannot hide on a later page.
    for _ in range(1000):
        page = _request(session, f"{_INSTALLS}?resource_type=connector&limit=100&cursor={cursor}")
        items, more, following = page["items"], page["has_more"], page["next_cursor"]
        if not isinstance(items, list) or len(items) > 100:
            raise ValueError
        if type(more) is not bool or type(following) is not int:
            raise ValueError
        for item in items:
            origin, current = _identity(item)
            record_id = _uuid(item["id"])
            if type(item["enabled"]) is not bool:
                raise ValueError
            if record_id in seen:
                raise _Ambiguous
            seen.add(record_id)
            if current == resource_id:
                if origin != "org" or match is not None:
                    raise _Ambiguous
                match = item
            elif item.get("display_name") == display_name:
                # A look-alike must neither count as the target nor be silently overridden.
                raise _Ambiguous
        if not more:
            if following != 0:
                raise ValueError
            return match
        if not items or following <= cursor:
            raise ValueError
        cursor = following
    raise ValueError  # Never install on the basis of a truncated scan.


def _verify_enabled(record: dict, expected_auth_type: str | None) -> str:
    if record["enabled"] is not True:
        raise ValueError
    config = record.get("configuration")
    if not isinstance(config, dict) or config.get("auth_type") not in _EMPLOYEE_AUTH:
        raise ValueError
    if expected_auth_type is not None and config["auth_type"] != expected_auth_type:
        raise ValueError
    return _uuid(record["id"])


def ensure_connector(
    session: EmployeeSession,
    *,
    project_id: str,
    approved: Mapping[tuple[str, str, str], str],
    allow_install: bool = False,
    before_install: Callable[[], bool] | None = None,
    expected_auth_type: str | None = None,
) -> str:
    """Read by default. On install_unknown, reconcile read-only and never resend automatically."""
    if not isinstance(session, EmployeeSession):
        return "no_permission"
    key = (session.organization_id, session.employee_id, project_id)
    if not all(isinstance(x, str) and x and x == x.strip() and x.isprintable() for x in key):
        return "no_permission"
    if not isinstance(approved, Mapping) or (
        expected_auth_type is not None and expected_auth_type not in _EMPLOYEE_AUTH
    ):
        return "not_configured"
    try:
        resource_id = _uuid(approved.get(key))
    except ValueError:
        return "not_configured"
    if (not isinstance(session.access_token, str)
            or not re.fullmatch(r"[a-zA-Z0-9._~+/-]+=*", session.access_token)
            or not isinstance(session.scopes, (set, frozenset))
            or not _READ_SCOPES.issubset(session.scopes)):
        return "no_permission"

    target = {"resource_type": "connector", "resource_origin": "org", "resource_id": resource_id}
    writing = False
    try:
        # Catalog GET does not expose auth_type. Only map pre-approved employee-auth resources.
        catalog = _request(session, "/v1/resources/connector/org/" + resource_id)
        if _identity(catalog) != ("org", resource_id):
            return "ambiguous"
        name = catalog["display_name"]
        if not isinstance(name, str) or not name.strip():
            return "check_failed"
        found = _find_install(session, resource_id, name)
        if found is not None:
            if found["enabled"] is False:
                return "disabled"
            _verify_enabled(found, expected_auth_type)
            return "already_installed"
        if allow_install is not True:
            return "not_installed"
        if "skillhub.install.write" not in session.scopes:
            return "no_permission"

        # The official POST is an upsert. Submit once only after a complete negative lookup.
        if before_install is not None:
            try:
                if before_install() is not True:
                    return "install_unknown"
            except Exception:  # The backend may have persisted a reservation before failing.
                return "install_unknown"
        writing = True
        receipt = _request(session, _INSTALLS, {**target, "enabled": True})
        if _identity(receipt) != ("org", resource_id) or receipt["enabled"] is not True:
            return "install_unknown"
        install_id = _uuid(receipt["id"])
        # Configuration can be absent from a creation receipt. Require it on readback.
        if receipt.get("configuration") is not None:
            _verify_enabled(receipt, expected_auth_type)
            expected_auth_type = receipt["configuration"]["auth_type"]
        result = _find_install(session, resource_id, name)
        if result is None or _verify_enabled(result, expected_auth_type) != install_id:
            return "install_unknown"
        return "installed"
    except _Ambiguous:
        return "install_unknown" if writing else "ambiguous"
    except PermissionError:
        return "install_unknown" if writing else "no_permission"
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, RecursionError):
        return "install_unknown" if writing else "check_failed"
