import unittest

from tests import helpers  # noqa: F401  (puts scripts/ on the path)


import access


class RecoverNoticeTest(unittest.TestCase):
    def test_the_notice_names_the_generation_that_was_lost_not_the_pinned_one(self):
        # Pinned at 1, rotated to 2 by someone else, then 2 was lost and 3 recovered.
        text = access.event_text({"kind": access.RECOVERED, "scope": "all", "from_generation": 1,
                                  "generation": 3, "holders": ["rae@example.com"]})
        self.assertIn("generation 2 was declared lost and generation 3 was started", text)


if __name__ == "__main__":
    unittest.main()
