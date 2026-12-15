import unittest
from unittest.mock import Mock

from models import UserRole
from module4_dashboard import admin_overview


class AdminDashboardTests(unittest.TestCase):
    def test_overview_accepts_plural_passenger_count(self):
        db = Mock()
        db.query.return_value.all.return_value = []
        admin_user = Mock(user_id=1, role=UserRole.ADMIN)

        result = admin_overview(None, None, db, admin_user)

        self.assertEqual(result.passengers_matched, 0)


if __name__ == "__main__":
    unittest.main()
