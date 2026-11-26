"""End-to-end tests of HuskSync's data upgrades. Players save their data on one Minecraft version, the network is
upgraded in place to a newer one, and the tests check that HuskSync upgraded the players' items exactly once,
including when an admin restores a snapshot from before the upgrade.

They start real servers (which accepts the Minecraft EULA), so they only run when HUSKNET_E2E_UPGRADE is set to
the platform and the two versions to test, or to "1" for Paper 1.21.1 to 1.21.8:

    HUSKNET_E2E_UPGRADE="fabric 1.21.1 1.21.8" python3 -B -m unittest discover -s tests -p test_upgrade.py

Both versions need a HuskSync build. The players carry a sword with custom model data, which Minecraft 1.21.4
turned from a number into a list of floats. Upgrading the sword once turns 1234 into {floats: [1234.0f]}, and
upgrading it again turns that into {floats: [0.0f]}, so the first version must be older than 1.21.4 and the second
1.21.4 or newer.
"""
import importlib.machinery
import importlib.util
import os
import re
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("husknet", str(Path(__file__).resolve().parents[1] / "husknet"))
husknet = sys.modules["husknet"] = importlib.util.module_from_spec(importlib.util.spec_from_loader("husknet", _loader))
_loader.exec_module(husknet)

TARGETS = os.environ.get("HUSKNET_E2E_UPGRADE", "")
SWORD = "minecraft:diamond_sword[minecraft:custom_model_data=1234]"
UPGRADED_ONCE = "{floats: [1234.0f]}"
# One player per test, so each test starts from the snapshot its player saved on the first version
PLAYERS = ("Alice", "Bob", "Carol")


def eventually(value, what: str, timeout: float = 30):
    """The first thing `value()` returns that isn't None, waiting up to `timeout` seconds for it."""
    deadline = time.monotonic() + timeout
    while (result := value()) is None:
        if time.monotonic() > deadline:
            raise AssertionError(f"Timed out waiting for {what}")
        time.sleep(0.5)
    return result


def custom_model_data(network: str, player: str):
    """The custom model data of the sword in a player's inventory, as SNBT, or None if they haven't got one."""
    reply = husknet.command(network, "alpha", "data", "get", "entity", player,
                            'Inventory[{id:"minecraft:diamond_sword"}].components."minecraft:custom_model_data"')
    found = re.search(r"has the following entity data: (.+)", reply)
    return found[1] if found else None


def snapshots(network: str, player: str) -> dict:
    """A player's snapshots in the database, as {id: (save cause, Minecraft version)}."""
    rows = husknet.command(network, "db", "SELECT version_uuid, save_cause, JSON_VALUE(CONVERT(data USING utf8mb4),"
                                          " '$.minecraft_version') FROM husksync_user_data WHERE player_uuid ="
                                          f" (SELECT uuid FROM husksync_users WHERE username = '{player}')")
    return {row[0]: (row[1], row[2]) for row in (line.split("\t") for line in rows.splitlines()[1:])}


def new_snapshot(network: str, player: str, cause: str, before) -> str:
    """The id of the player's snapshot with the save cause that isn't one of `before`, once there is one."""
    def find():
        return next((snapshot for snapshot, (saved_by, _) in snapshots(network, player).items()
                     if saved_by == cause and snapshot not in before), None)

    return eventually(find, f"a new {cause} snapshot of {player}'s data")


def restore(network: str, player: str, snapshot: str) -> str:
    """Restore one of a player's snapshots from the console, as an admin would, and return the id of the snapshot
    HuskSync saves for it."""
    before = snapshots(network, player)
    husknet.command(network, "alpha", "userdata", "restore", player, snapshot)
    return new_snapshot(network, player, "BACKUP_RESTORE", before)


@unittest.skipUnless(TARGETS, "set HUSKNET_E2E_UPGRADE to start a real network")
class UpgradeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        targets = ("paper 1.21.1 1.21.8" if TARGETS == "1" else TARGETS).split()
        versions = sorted((target for target in targets if husknet.VERSION.fullmatch(target)), key=husknet.version_key)
        if len(versions) != 2 or not husknet.version_key(versions[0]) < (1, 21, 4) <= husknet.version_key(versions[1]):
            raise ValueError(f"HUSKNET_E2E_UPGRADE needs a version before 1.21.4 and one from 1.21.4 on, not {TARGETS!r}")
        platform = [target for target in targets if target not in versions]
        cls.name = f"husknet-upgrade-{os.getpid()}"
        # Every snapshot is kept (by default, a save within 4 hours of the last one replaces it), and stored as plain
        # JSON so the tests can read it from the database
        options = {"name": cls.name, "port": "127.0.0.1:0", "servers": 1, "ops": list(PLAYERS),
                   "husksync": {"synchronization": {"snapshot_backup_frequency": 0, "compress_data": False}}}
        first, cls.upgraded = (husknet.resolve([*platform, version], **options) for version in versions)
        cls.addClassCleanup(husknet.down, cls.name)

        husknet.up(first)
        cls.saved = {}  # each player's snapshot from the first version
        for player in PLAYERS:
            try:
                bot = husknet.Bot(cls.name, player)
            except husknet.Unsupported as error:
                raise unittest.SkipTest(str(error)) from None
            with bot:
                husknet.command(cls.name, "alpha", "give", player, SWORD)
                eventually(lambda: custom_model_data(cls.name, player), f"{player}'s sword")
                before = snapshots(cls.name, player)
            cls.saved[player] = new_snapshot(cls.name, player, "DISCONNECT", before)
        husknet.up(cls.upgraded)  # upgrades the server and its world in place

    def bot(self, username: str):
        """A bot player on the network, who leaves when the test ends. Skips the test if bots can't join."""
        try:
            bot = husknet.Bot(self.name, username)
        except husknet.Unsupported as error:
            self.skipTest(str(error))
        self.addCleanup(bot.close)
        return bot

    def assertUpgradedOnce(self, player: str):
        self.assertEqual(UPGRADED_ONCE, eventually(lambda: custom_model_data(self.name, player), f"{player}'s sword"))

    def assertSavedOnUpgradedServer(self, player: str, snapshot: str):
        # Otherwise HuskSync upgrades its items from the first version again when it's next loaded
        self.assertEqual(self.upgraded.version, snapshots(self.name, player)[snapshot][1])

    def test_joining_upgrades_items_once(self):
        self.bot("Alice")  # loads Alice's snapshot from the first version
        self.assertUpgradedOnce("Alice")

    def test_restoring_an_old_snapshot_while_online_upgrades_items_once(self):
        self.bot("Bob")
        husknet.command(self.name, "alpha", "clear", "Bob")  # so the restored sword shows once it arrives
        restored = restore(self.name, "Bob", self.saved["Bob"])
        self.assertUpgradedOnce("Bob")
        self.assertSavedOnUpgradedServer("Bob", restored)

    def test_restoring_an_old_snapshot_while_offline_upgrades_items_once(self):
        restored = restore(self.name, "Carol", self.saved["Carol"])
        self.bot("Carol")  # loads the restored snapshot
        self.assertUpgradedOnce("Carol")
        self.assertSavedOnUpgradedServer("Carol", restored)


if __name__ == "__main__":
    unittest.main()
