# Basic app tests for the resolver dashboard.
# Uses a throw-away SQLite DB so running tests cant mess with the real local data.

import os
import tempfile
import unittest

# Configure a temporary SQLite database before importing the app.
_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE_URL"] = f"sqlite:///{_db_path}"
os.environ["FLASK_DEBUG"] = "0"
os.environ["SECRET_KEY"] = "test-secret"

from app import ResolverGroup, app, db  # noqa: E402


# These are mostly smoke tests around the routes and the important seed behaviour.
# Not trying to test every HTML detail here, only things that would hurt if broken.
class ResolverGroupAppTestCase(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        try:
            os.remove(_db_path)
        except FileNotFoundError:
            pass

    def setUp(self):
        app.config.update(TESTING=True)
        self.client = app.test_client()

    # Basic pages/endpoints should answer before testing more specific behaviour.
    def test_home_page_loads(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Resolver Groups", response.data)

    def test_health_endpoint(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    # Search is important for this tool, so check both a normal resolver and
    # later a service name which only exists in the Services field.
    def test_search_filter(self):
        response = self.client.get("/?q=Alpha")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Alpha Operations", response.data)
        self.assertNotIn(b"Real Internal Resolver", response.data)

    # Seed guard: this dashboard intentionally starts with the 20 V2 groups only.
    def test_only_v2_seed_groups_exist(self):
        with app.app_context():
            self.assertEqual(ResolverGroup.query.count(), 20)
            self.assertEqual(
                ResolverGroup.query.filter(ResolverGroup.version != "V2").count(),
                0,
            )

    def test_seeded_services_are_available(self):
        with app.app_context():
            database = ResolverGroup.query.filter_by(name="Galaxy Database").one()
            payments = ResolverGroup.query.filter_by(name="Jupiter Payments").one()

            self.assertIn("galaxy-api", database.services_list)
            self.assertIn("jupiter-api", payments.services_list)

    def test_search_includes_services(self):
        response = self.client.get("/?q=jupiter-api")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Jupiter Payments", response.data)

    # One end-to-end CRUD test catches broken form names/routes fairly quickly.
    def test_create_update_delete_flow(self):
        create = self.client.post(
            "/resolver-groups",
            data={
                "name": "Test Resolver",
                "version": "V2",
                "team": "Test",
                "description": "Created by test",
                "primary_name": "Test Person",
                "primary_role": "Test Role",
                "services": "test-service",
                "responsibilities": "Test responsibility",
            },
            follow_redirects=True,
        )
        self.assertEqual(create.status_code, 200)
        self.assertIn(b"Test Resolver", create.data)

        with app.app_context():
            group = ResolverGroup.query.filter_by(name="Test Resolver").one()
            group_id = group.id

        update = self.client.post(
            f"/resolver-groups/{group_id}/update",
            data={
                "name": "Test Resolver Updated",
                "version": "V2",
                "team": "Test",
                "description": "Updated by test",
            },
            follow_redirects=True,
        )
        self.assertEqual(update.status_code, 200)
        self.assertIn(b"Test Resolver Updated", update.data)

        delete = self.client.post(
            f"/resolver-groups/{group_id}/delete",
            follow_redirects=True,
        )
        self.assertEqual(delete.status_code, 200)
        self.assertNotIn(b"Test Resolver Updated</h2>", delete.data)


if __name__ == "__main__":
    unittest.main()
