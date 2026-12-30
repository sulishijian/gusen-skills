"""Only synthetic employee identities and an in-memory HTTP transport are used."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4

from connector_install import EmployeeSession
from trusted_backend import handle_connection


class TrustedBackendTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name).resolve() / "test state.db"
        self.session = EmployeeSession(
            "fake-organization", "fake-employee", "test-session",
            frozenset({"skillhub.catalog.read", "skillhub.install.read", "skillhub.install.write"}),
        )
        self.row = dict(organization_id=self.session.organization_id, employee_id=self.session.employee_id,
                        project_id="test-project", connector_id=str(uuid4()), auth_type="oauth")
        self.target = dict(resource_type="connector", resource_origin="org",
                           resource_id=self.row["connector_id"], display_name="test-warehouse")
        self.current, self.gate, self.fail = None, None, False
        self.posts = 0
        patcher = patch("connector_install._request", side_effect=self.transport)
        self.network = patcher.start()
        self.addCleanup(patcher.stop)

    def transport(self, session, path, payload=None):
        if path.startswith("/v1/resources/connector/org/"):
            self.assertTrue(path.endswith(self.target["resource_id"]))
            return self.target
        if payload is not None:
            self.posts += 1
            if self.fail:
                raise TimeoutError
            self.current = dict(payload, id=str(uuid4()), configuration={"auth_type": self.row["auth_type"]})
            return self.current
        snapshot = self.current
        if self.gate and not snapshot:
            self.gate.wait(timeout=5)
        return dict(items=[snapshot] if snapshot else [], next_cursor=0, has_more=False)

    def check(self, **kwargs):
        kwargs.setdefault("bindings", [self.row])
        kwargs.setdefault("state_path", self.state)
        return handle_connection(kwargs.pop("session", self.session), **kwargs)

    def test_first_install_readback_and_uninstall(self):
        self.assertEqual(self.check(auto_add=True), "installed")
        self.assertEqual(self.network.call_count, 4)
        self.assertEqual(self.check(auto_add=True), "already_installed")
        self.current = None
        self.assertEqual(self.check(auto_add=True), "not_installed")
        self.assertEqual(self.posts, 1)
        data = self.state.read_bytes()
        for text in (*self.row.values(), self.session.access_token):
            self.assertNotIn(text.encode(), data)

    def test_employee_and_project_selection(self):
        other = dict(self.row, employee_id="other")
        alt = dict(self.row, project_id="other", connector_id=str(uuid4()))
        self.assertEqual(self.check(bindings=[other], auto_add=True), "no_permission")
        self.assertEqual(self.check(bindings=[dict(self.row, organization_id="other")]), "no_permission")
        self.assertEqual(self.check(project_id="unknown", auto_add=True), "no_permission")
        self.assertEqual(self.check(bindings=[self.row, alt], auto_add=True), "choose_project")
        self.network.assert_not_called()
        self.assertEqual(self.check(bindings=[self.row, alt], project_id=self.row["project_id"]), "not_installed")
        self.assertEqual(self.check(bindings=[self.row, other], auto_add=True), "installed")

    def test_conflicts_and_bad_config(self):
        for row in [self.row, dict(self.row, project_id="other"), dict(self.row, connector_id=str(uuid4()))]:
            self.assertEqual(self.check(bindings=[self.row, row], auto_add=True), "ambiguous")
        for rows in [[], [{}], [dict(self.row, connector_id="bad")], [dict(self.row, auth_type="shared")]]:
            self.assertEqual(self.check(bindings=rows, auto_add=True), "not_configured")
        self.network.assert_not_called()

    def test_only_true_and_write_scope_allow_post(self):
        for flag in (False, 1, "true", None):
            self.assertEqual(self.check(auto_add=flag), "not_installed")
        limited = replace(self.session, scopes=self.session.scopes - {"skillhub.install.write"})
        self.assertEqual(self.check(session=limited, auto_add=True), "no_permission")
        self.assertEqual(self.posts, 0)
        self.row["auth_type"] = "dynamic_token"
        self.assertEqual(self.check(auto_add=True), "installed")

    def test_disable_and_uninstall_of_preexisting_install(self):
        self.current = dict(self.target, id=str(uuid4()), enabled=False)
        self.assertEqual(self.check(), "disabled")
        self.current = None
        self.assertEqual(self.check(auto_add=True), "not_installed")
        self.assertEqual(self.posts, 0)

    def test_auth_mismatch_does_not_proceed(self):
        self.current = dict(self.target, id=str(uuid4()), enabled=True, configuration={"auth_type":"dynamic_token"})
        self.assertEqual(self.check(auto_add=True), "check_failed")
        self.assertEqual(self.posts, 0)

    def test_timeout_no_retry_even_with_token_rotation_or_renamed_project(self):
        self.fail = True
        self.assertEqual(self.check(auto_add=True), "install_unknown")
        self.fail = False
        self.row.update(project_id="renamed", connector_id=self.row["connector_id"].upper())
        self.session = replace(self.session, access_token="renewed-token")
        self.assertEqual(self.check(), "install_unknown")
        self.assertEqual(self.check(auto_add=True), "install_unknown")
        self.assertEqual(self.posts, 1)
        self.current = dict(self.target, id=str(uuid4()), enabled=True, configuration={"auth_type":"oauth"})
        self.assertEqual(self.check(auto_add=True), "already_installed")
        self.current = None
        self.assertEqual(self.check(auto_add=True), "not_installed")
        self.assertEqual(self.posts, 1)

    def test_concurrent_negative_results_only_one_post(self):
        self.gate = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(self.check, auto_add=True) for _ in range(2)]
            self.assertCountEqual([f.result() for f in pending], ["installed", "install_unknown"])
        self.assertEqual(self.posts, 1)

    def test_no_safety_store_no_post(self):
        self.state.write_bytes(b"malformed database")
        for path in (self.state, ":memory:", "file:temporary"):
            self.assertEqual(self.check(state_path=path, auto_add=True), "check_failed")
        self.network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
