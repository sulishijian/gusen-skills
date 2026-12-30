"""Offline contract tests. Run python -B -m unittest test_connector_install in this folder."""

import io
import json
import unittest
from dataclasses import replace
from http.client import HTTPMessage
from unittest.mock import Mock, patch
from uuid import UUID

import connector_install as api


def uid(number):
    return str(UUID(int=number))


SESSION = api.EmployeeSession(
    "org-1", "employee-1", "sample.invalid.bearer",
    frozenset({"skillhub.catalog.read", "skillhub.install.read", "skillhub.install.write"}),
)
MAPPING = {("org-1", "employee-1", "project-1"): uid(1)}
TARGET = {"resource_origin": "org", "resource_type": "connector", "resource_id": uid(1)}
CATALOG = {**TARGET, "display_name": "示例仓储", "description": "", "readme_content": None}
INSTALLED = {**TARGET, "id": uid(2), "enabled": True,
             "configuration": {"auth_type": "oauth", "auth_requirements_url": "/ignored"}}
OTHER = {**INSTALLED, "resource_origin": "public", "resource_id": uid(3), "id": uid(4)}


def page(*items, cursor=0):
    return {"items": list(items), "has_more": bool(cursor), "next_cursor": cursor}


def response(data, status=200, media="application/json"):
    body = io.BytesIO(data if isinstance(data, bytes) else json.dumps(data).encode())
    body.status = status
    body.headers = HTTPMessage()
    body.headers["Content-Type"] = media
    return body


class ConnectorInstallTests(unittest.TestCase):
    def setUp(self):
        fake = patch.object(api.http.client, "HTTPSConnection", autospec=True)
        self.https = fake.start()
        self.addCleanup(fake.stop)
        self.wire = self.https.return_value

    def call(self, *responses, session=SESSION, project="project-1", approved=MAPPING, write=True,
             **options):
        self.https.reset_mock()
        self.wire.getresponse.side_effect = [
            response(r) if isinstance(r, dict) else r for r in responses
        ]
        return api.ensure_connector(session, project_id=project, approved=approved, allow_install=write,
                                    **options)

    def writes(self):
        return [r for r in self.wire.request.call_args_list if r.args[0] == "POST"]

    def test_install_uses_official_contract_and_complete_readback(self):
        state = self.call(CATALOG, page(OTHER, cursor=1), page(),
                          response(INSTALLED, 201), page(OTHER, cursor=1), page(INSTALLED))
        self.assertEqual(state, "installed")
        path = "/v1/resources/installs"
        base = path + "?resource_type=connector&limit=100&cursor="
        self.assertEqual([r.args for r in self.wire.request.call_args_list], [
            ("GET", "/v1/resources/connector/org/" + uid(1)),
            ("GET", base + "0"), ("GET", base + "1"), ("POST", path),
            ("GET", base + "0"), ("GET", base + "1"),
        ])
        for request in self.wire.request.call_args_list:
            self.assertEqual(request.kwargs["headers"]["Authorization"], "Bearer " + SESSION.access_token)
        for connection in self.https.call_args_list:
            self.assertEqual(connection.args, ("openapi.qwenwork.cn",))
        self.assertEqual(self.wire.close.call_count, 6)
        post, = self.writes()
        self.assertEqual(json.loads(post.kwargs["body"]), {**TARGET, "enabled": True})
        self.assertEqual(post.kwargs["headers"]["Content-Type"], "application/json")

    def test_read_only_default_and_already_installed_without_write_scope(self):
        session = replace(SESSION, scopes=SESSION.scopes - {"skillhub.install.write"})
        self.wire.getresponse.side_effect = [response(CATALOG), response(page())]
        self.assertEqual(api.ensure_connector(session, project_id="project-1", approved=MAPPING),
                         "not_installed")
        self.assertFalse(self.writes())
        self.assertEqual(self.call(CATALOG, page(), session=session), "no_permission")
        self.assertFalse(self.writes())
        self.assertEqual(self.call(CATALOG, page(), write="true"), "not_installed")
        self.assertFalse(self.writes())
        for auth in ("oauth", "dynamic_token"):
            installed = {**INSTALLED, "configuration": {"auth_type": auth}}
            self.assertEqual(self.call(CATALOG, page(OTHER, cursor=1), page(installed),
                                       session=session), "already_installed")
            self.assertFalse(self.writes())

    def test_missing_binding_wrong_employee_or_injected_path_never_call_server(self):
        for kwargs in ({"session": replace(SESSION, organization_id="org-2")},
                       {"session": replace(SESSION, employee_id="employee-2")},
                       {"project": "project-2"}, {"approved": {}},
                       {"approved": {next(iter(MAPPING)): "https://example.invalid"}},
                       {"approved": {next(iter(MAPPING)): uid(0)}}):
            self.assertEqual(self.call(**kwargs), "not_configured")
            self.https.assert_not_called()

    def test_no_secret_output_or_calls_for_invalid_session(self):
        self.assertNotIn(SESSION.access_token, repr(SESSION))
        for session in (None, replace(SESSION, employee_id=""),
                        replace(SESSION, access_token="bad\r\nHeader: injected"),
                        replace(SESSION, scopes=SESSION.scopes - {"skillhub.install.read"}),
                        replace(SESSION, scopes=SESSION.scopes - {"skillhub.catalog.read"})):
            self.assertEqual(self.call(session=session), "no_permission")
            self.https.assert_not_called()

    def test_inaccessible_catalog_or_list_never_install(self):
        for status in (401, 403, 404):
            for prefix in ([], [CATALOG]):
                self.assertEqual(self.call(*prefix, response({"message": SESSION.access_token}, status)),
                                 "no_permission")
                self.assertFalse(self.writes())
        for wrong in ({"resource_id": uid(6)}, {"resource_origin": "public"}):
            self.assertEqual(self.call({**CATALOG, **wrong}), "ambiguous")
            self.assertFalse(self.writes())

    def test_disabled_and_conflicting_installs_are_preserved(self):
        self.assertEqual(self.call(CATALOG, page({**INSTALLED, "enabled": False})), "disabled")
        self.assertFalse(self.writes())
        for conflict in ({**INSTALLED, "id": uid(5)}, {**INSTALLED, "resource_origin": "public"},
                         {**OTHER, "display_name": CATALOG["display_name"]}, INSTALLED):
            self.assertEqual(self.call(CATALOG, page(INSTALLED, cursor=1), page(conflict)), "ambiguous")
            self.assertFalse(self.writes())

    def test_unsupported_or_unverified_employee_auth_fails_closed(self):
        for config in (None, {}, {"auth_type": "none"}, {"auth_type": "key"}):
            invalid = {**INSTALLED, "configuration": config}
            self.assertEqual(self.call(CATALOG, page(invalid)), "check_failed")
            self.assertFalse(self.writes())
            self.assertEqual(self.call(CATALOG, page(), response(INSTALLED, 201), page(invalid)),
                             "install_unknown")
            self.assertEqual(len(self.writes()), 1)

    def test_invalid_page_or_transport_never_implies_absence(self):
        for invalid in ({"items": []}, {**page(), "next_cursor": True},
                        {**page(), "has_more": "false"}, {**page(), "next_cursor": 2},
                        page(cursor=1), page({**OTHER, "resource_type": "skill"}),
                        response({}, 302), response({}, 429), response({}, 503),
                        response(page(), media="text/html"), TimeoutError(SESSION.access_token),
                        response(b'{"items":[],"items":[],"has_more":false,"next_cursor":0}'),
                        response(b"x" * (api._MAX_BYTES + 1))):
            self.assertEqual(self.call(CATALOG, invalid), "check_failed")
            self.assertFalse(self.writes())
        self.assertEqual(self.call(CATALOG, page(OTHER, cursor=1), page(INSTALLED, cursor=1)),
                         "check_failed")
        self.assertFalse(self.writes())

    def test_ambiguous_write_or_readback_never_causes_replay(self):
        for receipt in (response(INSTALLED, 200), response({}, 409), response({}, 503),
                        response({**INSTALLED, "resource_id": uid(5)}, 201),
                        response(b"not json", 201), TimeoutError(SESSION.access_token)):
            self.assertEqual(self.call(CATALOG, page(), receipt), "install_unknown")
            self.assertEqual(len(self.writes()), 1)
        for after in (page(), response({}, 403), TimeoutError(), page({**INSTALLED, "id": uid(5)}),
                      page({**INSTALLED, "enabled": False}), page(INSTALLED, INSTALLED)):
            self.assertEqual(self.call(CATALOG, page(), response(INSTALLED, 201), after),
                             "install_unknown")
            self.assertEqual(len(self.writes()), 1)

    def test_reservation_only_immediately_before_post_and_failure_stops(self):
        for gate in (Mock(return_value=False), Mock(side_effect=RuntimeError("locked"))):
            self.assertEqual(self.call(CATALOG, page(INSTALLED), before_install=gate),
                             "already_installed")
            gate.assert_not_called()
            self.assertEqual(self.call(CATALOG, page(), before_install=gate), "install_unknown")
            gate.assert_called_once_with()
            self.assertFalse(self.writes())
        seen = []

        def reserve():
            seen.append(self.wire.request.call_count)
            return True

        self.assertEqual(self.call(CATALOG, page(), response({**INSTALLED, "configuration": None}, 201),
                                   page(INSTALLED), before_install=reserve, expected_auth_type="oauth"),
                         "installed")
        self.assertEqual(seen, [2])
        self.assertEqual(len(self.writes()), 1)

    def test_preapproved_auth_type_checked_before_and_after_install(self):
        self.assertEqual(self.call(expected_auth_type="key"), "not_configured")
        self.https.assert_not_called()
        self.assertEqual(self.call(CATALOG, page(INSTALLED), expected_auth_type="dynamic_token"),
                         "check_failed")
        self.assertFalse(self.writes())
        for config in (INSTALLED["configuration"], None):
            self.assertEqual(self.call(CATALOG, page(), response({**INSTALLED, "configuration": config}, 201),
                                       page(INSTALLED), expected_auth_type="dynamic_token"),
                             "install_unknown")
            self.assertEqual(len(self.writes()), 1)


if __name__ == "__main__":
    unittest.main()
