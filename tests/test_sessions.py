import unittest

from api.sessions import SESSION_TTL_SECONDS, SessionStore


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.store = SessionStore(clock=lambda: self.now, max_sessions=2)

    def test_expires_at_ttl_without_extending_on_use(self):
        token = self.store.start()
        owner = self.store.owner_for(token)
        self.assertIsNotNone(owner)
        self.now += SESSION_TTL_SECONDS - 1
        self.assertIs(self.store.owner_for(token), owner)
        self.now += 1
        self.assertIsNone(self.store.owner_for(token))
        self.assertEqual(len(self.store._sessions), 0)
        self.assertIsNone(self.store.owner_for(token))

    def test_capacity_evicts_oldest_even_if_it_was_recently_used(self):
        first = self.store.start()
        second = self.store.start()
        self.assertIsNotNone(self.store.owner_for(first))
        third = self.store.start()
        self.assertIsNone(self.store.owner_for(first))
        self.assertIsNotNone(self.store.owner_for(second))
        self.assertIsNotNone(self.store.owner_for(third))

    def test_issuing_purges_all_expired_sessions_but_keeps_live_ones(self):
        store = SessionStore(clock=lambda: self.now, max_sessions=4)
        store.start()
        store.start()
        self.now += 1
        live = store.start()
        self.now += SESSION_TTL_SECONDS - 1
        fresh = store.start()
        self.assertEqual(len(store._sessions), 2)
        self.assertIsNotNone(store.owner_for(live))
        self.assertIsNotNone(store.owner_for(fresh))
