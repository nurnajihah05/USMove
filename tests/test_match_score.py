import unittest

from booking_rules import calculate_match_score

class MatchScoreTests(unittest.TestCase):
    def test_exact_match_scores_100(self):
        self.assertEqual(calculate_match_score(0, 0, 0, 2, 3, 7200), 100)

    def test_partial_match_scores_65_54(self):
        score = calculate_match_score(1.11, 0, 3600, 2, 3, 7200)
        self.assertAlmostEqual(score, 65.54, places = 1)

    def test_far_away_scores_zero(self):
        self.assertEqual(calculate_match_score(50, 50, 9999, 2, 3, 7200), 0)
        

if __name__ == "__main__":
    unittest.main()