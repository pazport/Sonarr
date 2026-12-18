import unittest

import plex_poster_fixer as fixer


class FakeArtwork:
    def __init__(self, key, selected, log):
        self.ratingKey = key
        self.selected = selected
        self._log = log

    def select(self):
        self._log.append(("select", self.ratingKey))


class FakeItem:
    def __init__(self, posters, locked=False):
        self.log = []
        self._posters = [FakeArtwork(k, s, self.log) for k, s in posters]
        self._locked = locked

    def posters(self):
        return self._posters

    def arts(self):
        return []

    def isLocked(self, field):
        return self._locked

    def unlockPoster(self):
        self.log.append(("unlock", "thumb"))


class ReselectTests(unittest.TestCase):
    def test_switches_away_and_back_then_unlocks(self):
        item = FakeItem([("a", False), ("b", True), ("c", False)])
        self.assertEqual(fixer.reselect(item, "poster"), "reselected")
        self.assertEqual(item.log, [("select", "a"), ("select", "b"), ("unlock", "thumb")])

    def test_keeps_lock_when_already_locked(self):
        item = FakeItem([("a", True), ("b", False)], locked=True)
        fixer.reselect(item, "poster")
        self.assertEqual(item.log, [("select", "b"), ("select", "a")])

    def test_single_poster_is_reapplied(self):
        item = FakeItem([("only", True)])
        self.assertEqual(fixer.reselect(item, "poster"), "reapplied")
        self.assertEqual(item.log, [("select", "only"), ("unlock", "thumb")])

    def test_nothing_selected_picks_first(self):
        item = FakeItem([("a", False), ("b", False)])
        fixer.reselect(item, "poster")
        self.assertEqual(item.log[:2], [("select", "b"), ("select", "a")])

    def test_no_artwork(self):
        item = FakeItem([])
        self.assertEqual(fixer.reselect(item, "art"), "none-available")
        self.assertEqual(item.log, [])

    def test_dry_run_changes_nothing(self):
        item = FakeItem([("a", True), ("b", False)])
        self.assertEqual(fixer.reselect(item, "poster", dry_run=True), "would-reselect")
        self.assertEqual(item.log, [])


if __name__ == "__main__":
    unittest.main()
