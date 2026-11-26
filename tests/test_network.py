"""End-to-end tests against a real network, and an example of writing tests that use one.

They start real servers (which accepts the Minecraft EULA), so they only run when HUSKNET_E2E is set
to the `up` targets to test, or to "1" for the defaults:

    HUSKNET_E2E="fabric 1.21.8" python3 -B -m unittest discover -s tests -p test_network.py

Each run gets its own network on a free port, so it doesn't disturb one you're already using.
"""
import importlib.machinery
import importlib.util
import os
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("husknet", str(Path(__file__).resolve().parents[1] / "husknet"))
husknet = sys.modules["husknet"] = importlib.util.module_from_spec(importlib.util.spec_from_loader("husknet", _loader))
_loader.exec_module(husknet)

TARGETS = os.environ.get("HUSKNET_E2E", "")


@unittest.skipUnless(TARGETS, "set HUSKNET_E2E to start a real network")
class NetworkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        targets = [target for target in TARGETS.split() if target != "1"]
        cls.spec = husknet.resolve(targets, name=f"husknet-test-{os.getpid()}", port="127.0.0.1:0", ops=["Alice"])
        cls.addClassCleanup(husknet.down, cls.spec.name)
        husknet.up(cls.spec)

    def bot(self, username: str):
        """A bot player on the network, who leaves when the test ends. Skips the test if bots can't join."""
        try:
            bot = husknet.Bot(self.spec.name, username)
        except husknet.Unsupported as error:
            self.skipTest(str(error))
        self.addCleanup(bot.close)
        return bot

    def assertEventually(self, expected, actual, timeout: float = 10):
        """Assert that `actual()` returns `expected` within `timeout` seconds."""
        deadline = time.monotonic() + timeout
        while (value := actual()) != expected and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(expected, value)

    def test_husksync_runs_on_every_server(self):
        for server in self.spec.server_names:
            with self.subTest(server=server):
                status = husknet.command(self.spec.name, server, "husksync", "status")
                self.assertIn(server, status)  # HuskSync's server name matches the proxy's
                self.assertIn("MariaDB", status)

    def test_servers_share_one_database(self):
        tables = husknet.command(self.spec.name, "db", "SHOW TABLES")
        self.assertIn("husksync_users", tables)

    def test_husksync_survives_a_server_restart(self):
        husknet.restart(self.spec.name, ["beta"])  # waits for HuskSync to be back up
        self.assertIn("beta", husknet.command(self.spec.name, "beta", "husksync", "status"))

    def test_inventory_follows_a_player_to_another_server(self):
        alice = self.bot("Alice")  # joins alpha, the proxy's first server
        alice.chat("/give Alice diamond 7")
        self.assertEventually(7, lambda: alice.count("diamond"))
        alice.switch("beta")
        alice.wait_for_message("Data synchronized")  # HuskSync's notification, on the action bar
        self.assertEventually(7, lambda: alice.count("diamond"))


if __name__ == "__main__":
    unittest.main()
