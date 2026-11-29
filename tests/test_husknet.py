"""Unit tests for husknet's Compose file generation. They don't need Docker, and run in a second:

    python3 -B -m unittest discover -s tests

The Compose validation test also runs if `docker compose` (or a standalone `docker-compose`) is installed.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("husknet", str(Path(__file__).resolve().parents[1] / "husknet"))
husknet = sys.modules["husknet"] = importlib.util.module_from_spec(importlib.util.spec_from_loader("husknet", _loader))
_loader.exec_module(husknet)


def compose_command():
    for command in (["docker", "compose"], ["docker-compose"]):
        if shutil.which(command[0]) and subprocess.run([*command, "version"], capture_output=True).returncode == 0:
            return command
    return None


class HusknetTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.jars = Path(directory.name).resolve()
        patcher = mock.patch.dict(os.environ, {"HUSKNET_JARS": str(self.jars)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def jar(self, name: str, mtime: int = 1_000_000) -> Path:
        path = self.jars / name
        path.write_bytes(b"jar")
        os.utime(path, (mtime, mtime))
        return path

    def spec(self, *targets: str, **options):
        if not any(self.jars.glob("HuskSync-*.jar")):
            self.jar("HuskSync-Bukkit-4.2.0+mc.1.21.8.jar")
            self.jar("HuskSync-Fabric-4.2.0+mc.1.21.8.jar")
        return husknet.resolve(targets, **options)


class ResolveTest(HusknetTestCase):
    def test_defaults_to_paper_and_the_newest_version_built(self):
        self.jar("HuskSync-Bukkit-4.2.0+mc.1.21.8.jar")
        self.jar("HuskSync-Bukkit-4.2.0+mc.26.3.jar")
        self.jar("HuskSync-Bukkit-4.2.0+mc.1.21.11.jar")
        spec = husknet.resolve()
        self.assertEqual(("paper", "26.3"), (spec.platform, spec.version))

    def test_picks_the_most_recently_built_jar_for_the_version(self):
        self.jar("HuskSync-Bukkit-4.2.0-aaaaaaa+mc.1.21.8.jar", mtime=2_000_000)
        newest = self.jar("HuskSync-Bukkit-4.2.0-bbbbbbb-indev+mc.1.21.8.jar", mtime=3_000_000)
        self.jar("HuskSync-Bukkit-4.2.0-bbbbbbb-indev+mc.1.21.8-sources.jar", mtime=4_000_000)
        self.assertEqual(newest, husknet.resolve(["1.21.8"]).jar)

    def test_platform_and_version_can_come_in_either_order(self):
        fabric = self.jar("HuskSync-Fabric-4.2.0+mc.1.21.8.jar")
        bukkit = self.jar("HuskSync-Bukkit-4.2.0+mc.1.21.8.jar")
        self.assertEqual(fabric, husknet.resolve(["1.21.8", "fabric"]).jar)
        self.assertEqual(bukkit, husknet.resolve(["folia", "1.21.8"]).jar)  # Folia runs the Bukkit jar

    def test_explains_what_is_missing(self):
        self.jar("HuskSync-Bukkit-4.2.0+mc.1.21.8.jar")
        with self.assertRaisesRegex(husknet.HusknetError, r"No HuskSync-Bukkit jar for Minecraft 1\.21\.10 \(built: "
                                                          r"1\.21\.8\).*gradlew :bukkit:1\.21\.10:build"):
            husknet.resolve(["1.21.10"])
        with self.assertRaisesRegex(husknet.HusknetError, "No HuskSync-Fabric jars"):
            husknet.resolve(["fabric"])
        with self.assertRaisesRegex(husknet.HusknetError, "neither a platform"):
            husknet.resolve(["spigot"])

    def test_an_explicit_jar_names_its_version(self):
        jar = self.jar("HuskSync-Bukkit-3.8.7+mc.1.21.8.jar")
        self.assertEqual("1.21.8", husknet.resolve(jar=str(jar)).version)
        custom = self.jar("husksync-custom.jar")
        self.assertEqual("1.21.4", husknet.resolve(["1.21.4"], jar=str(custom)).version)
        with self.assertRaisesRegex(husknet.HusknetError, "Can't tell which Minecraft version"):
            husknet.resolve(jar=str(custom))

    def test_looks_for_jars_in_the_husksync_folder_next_to_husknet(self):
        with mock.patch.dict(os.environ, {"HUSKNET_JARS": ""}):
            self.assertEqual(husknet.HERE.parent / "HuskSync" / "target", husknet.jar_dirs()[-1])


class ComposeFileTest(HusknetTestCase):
    def test_runs_a_proxy_servers_a_database_and_redis(self):
        model = husknet.compose_file(self.spec(servers=3))
        self.assertEqual(["db", "redis", "proxy", "alpha", "beta", "gamma"], list(model["services"]))
        velocity = model["configs"]["velocity"]["content"]
        self.assertIn('gamma = "gamma:25565"', velocity)
        self.assertIn('try = ["alpha", "beta", "gamma"]', velocity)
        self.assertEqual("beta", model["services"]["beta"]["environment"]["HUSKSYNC_SERVER_NAME"])

    def test_picks_the_java_version_mojang_requires(self):
        self.jar("HuskSync-Bukkit-4.2.0+mc.26.1.2.jar")
        self.jar("HuskSync-Bukkit-4.2.0+mc.1.21.11.jar")

        def image(spec):
            return husknet.compose_file(spec)["services"]["alpha"]["image"]

        self.assertEqual("itzg/minecraft-server:java25", image(husknet.resolve(["26.1.2"])))
        self.assertEqual("itzg/minecraft-server:java21", image(husknet.resolve(["1.21.11"])))
        self.assertEqual("itzg/minecraft-server:java25", image(husknet.resolve(["1.21.11"], java=25)))

    def test_installs_husksync_on_paper(self):
        spec = self.spec("paper")
        alpha = husknet.compose_file(spec)["services"]["alpha"]
        self.assertEqual([{"type": "bind", "source": str(spec.jar), "target": f"/plugins/husknet-{spec.jar.name}",
                           "read_only": True}], alpha["volumes"][1:])
        self.assertEqual("husknet-*.jar", alpha["environment"]["REMOVE_OLD_MODS_INCLUDE"])  # replaced on every start
        self.assertEqual(["/plugins/HuskSync/config.yml", "/config/paper-global.yml"],
                         [config["target"] for config in alpha["configs"]])
        self.assertNotIn("PLUGINS", alpha["environment"])
        self.assertNotIn("MODRINTH_PROJECTS", alpha["environment"])

    def test_installs_husksync_fabric_api_and_proxy_support_on_fabric(self):
        model = husknet.compose_file(self.spec("fabric"))
        alpha = model["services"]["alpha"]
        self.assertEqual("FABRIC", alpha["environment"]["TYPE"])
        self.assertRegex(alpha["volumes"][1]["target"], r"^/mods/husknet-HuskSync-Fabric-.*\.jar$")
        self.assertEqual("fabric-api\nfabricproxy-lite", alpha["environment"]["MODRINTH_PROJECTS"])
        self.assertEqual(husknet.FORWARDING_SECRET, alpha["environment"]["FABRIC_PROXY_SECRET"])
        self.assertEqual(["/config/husksync/config.yml"], [config["target"] for config in alpha["configs"]])
        self.assertNotIn("paper-global", model["configs"])

    def test_points_husksync_at_the_database_and_redis(self):
        for db, husksync_type in (("mariadb", "MARIADB"), ("mysql", "MYSQL"), ("postgres", "POSTGRES"),
                                  ("mongo", "MONGO")):
            with self.subTest(db=db):
                model = husknet.compose_file(self.spec(db=db))
                config = json.loads(model["configs"]["husksync"]["content"])
                self.assertEqual(husksync_type, config["database"]["type"])
                self.assertEqual("db", config["database"]["credentials"]["host"])
                self.assertEqual({"host": "redis", "port": 6379}, config["redis"]["credentials"])
                self.assertEqual(husknet.DATABASES[db].image, model["services"]["db"]["image"])
                self.assertIn(db, model["volumes"])

    def test_merges_settings_into_the_husksync_config(self):
        settings = husknet.parse_pairs(["synchronization.mode=DELAY", "synchronization.features.location=true",
                                       "debug_logging=false", 'disabled_commands=["userdata"]'], nested=True)
        config = json.loads(husknet.compose_file(self.spec(husksync=settings))["configs"]["husksync"]["content"])
        self.assertEqual({"mode": "DELAY", "features": {"location": True}}, config["synchronization"])
        self.assertIs(False, config["debug_logging"])
        self.assertEqual(["userdata"], config["disabled_commands"])
        self.assertEqual("MARIADB", config["database"]["type"])  # settings that weren't --set are kept

    def test_adds_plugins_from_files_directories_urls_and_modrinth(self):
        luckperms = self.jars / "LuckPerms.jar"
        luckperms.write_bytes(b"jar")
        extras = self.jars / "extras"
        extras.mkdir()
        for name in ("Plan.jar", "TestPlugin.jar", "notes.txt"):
            (extras / name).write_bytes(b"jar")
        spec = self.spec(plugins=[str(luckperms), str(extras), "https://example.com/A.jar", "packetevents"])
        alpha = husknet.compose_file(spec)["services"]["alpha"]
        self.assertEqual([(str(spec.jar), f"/plugins/husknet-{spec.jar.name}"),
                          (str(luckperms), "/plugins/husknet-LuckPerms.jar"),
                          (str(extras / "Plan.jar"), "/plugins/husknet-Plan.jar"),
                          (str(extras / "TestPlugin.jar"), "/plugins/husknet-TestPlugin.jar")],
                         [(mount["source"], mount["target"]) for mount in alpha["volumes"][1:]])
        self.assertEqual("https://example.com/A.jar", alpha["environment"]["PLUGINS"])
        self.assertEqual("packetevents", alpha["environment"]["MODRINTH_PROJECTS"])
        with self.assertRaisesRegex(husknet.HusknetError, "no such file"):
            husknet.compose_file(self.spec(plugins=["./missing/Plugin.jar"]))
        with self.assertRaisesRegex(husknet.HusknetError, "Two of the jars to install are called LuckPerms.jar"):
            husknet.compose_file(self.spec(plugins=[str(luckperms), str(luckperms)]))

    def test_passes_through_operators_and_environment(self):
        spec = self.spec(ops=["Notch", "jeb_"], env={"MEMORY": "4G", "DIFFICULTY": "peaceful"})
        env = husknet.compose_file(spec)["services"]["alpha"]["environment"]
        self.assertEqual("Notch:offline,jeb_:offline", env["OPS"])
        self.assertEqual(("4G", "peaceful"), (env["MEMORY"], env["DIFFICULTY"]))

    def test_publishes_only_the_proxy(self):
        model = husknet.compose_file(self.spec(port="0.0.0.0:25570"))
        self.assertEqual([{"target": 25565, "host_ip": "0.0.0.0", "protocol": "tcp", "published": "25570"}],
                         model["services"]["proxy"]["ports"])
        self.assertEqual(["proxy"], [name for name, service in model["services"].items() if "ports" in service])
        free_port = husknet.compose_file(self.spec(port="127.0.0.1:0"))["services"]["proxy"]["ports"][0]
        self.assertNotIn("published", free_port)

    def test_escapes_dollars_from_compose_interpolation(self):
        model = husknet.compose_file(self.spec(env={"MOTD": "costs $5"}, husksync={"cluster_id": "${x}"}))
        self.assertEqual("costs $$5", model["services"]["alpha"]["environment"]["MOTD"])
        self.assertIn('"$${x}"', model["configs"]["husksync"]["content"])

    def test_the_revision_changes_when_a_mounted_jar_or_injected_file_does(self):
        spec = self.spec()

        def revision():
            return husknet.compose_file(spec)["services"]["alpha"]["labels"]["husknet.revision"]

        first = revision()
        self.assertEqual(first, revision())
        os.utime(spec.jar, (2_000_000, 2_000_000))  # rebuilt
        second = revision()
        self.assertNotEqual(first, second)
        spec.husksync = {"debug_logging": False}
        self.assertNotEqual(second, revision())

    @unittest.skipUnless(compose_command(), "needs Docker Compose")
    def test_compose_accepts_the_file(self):
        specs = (self.spec(), self.spec("fabric", db="mongo", servers=4, plugins=["luckperms"], port="127.0.0.1:0"))
        for spec in specs:
            with self.subTest(platform=spec.platform):
                result = subprocess.run([*compose_command(), "-f", "-", "config", "--quiet"], capture_output=True,
                                        text=True, input=json.dumps(husknet.compose_file(spec)))
                self.assertEqual(0, result.returncode, result.stderr)


class ParsePairsTest(unittest.TestCase):
    def test_parses_flat_and_nested_pairs(self):
        self.assertEqual({"MEMORY": "4G", "MOTD": "a=b"}, husknet.parse_pairs(["MEMORY=4G", "MOTD=a=b"]))
        self.assertEqual({"a": {"b": 1, "c": "x"}, "cluster_id": ""},
                         husknet.parse_pairs(["a.b=1", "a.c=x", "cluster_id="], nested=True))

    def test_rejects_malformed_pairs(self):
        for items in (["MEMORY"], ["=4G"], ["a=1", "a.b=2"]):
            with self.subTest(items=items), self.assertRaises(husknet.HusknetError):
                husknet.parse_pairs(items, nested=True)


class BotTest(unittest.TestCase):
    def test_counts_items_in_either_reply_format(self):
        bot = husknet.Bot.__new__(husknet.Bot)  # without joining
        bot.network, bot.server, bot.username = "husknet", "alpha", "Alice"
        for reply, count in (("Test passed, count: 3", 3), ("Test passed. Count: 64", 64), ("Test failed", 0)):
            with self.subTest(reply=reply), mock.patch.object(husknet, "command", return_value=reply):
                self.assertEqual(count, bot.count("diamond"))


class StartViaproxyTest(unittest.TestCase):
    def test_quotes_the_backend_version(self):
        logs = subprocess.CompletedProcess([], 0, "Binding proxy server to 0.0.0.0:25565", "")
        with mock.patch.object(husknet, "docker_output", return_value="") as docker, \
                mock.patch.object(husknet.subprocess, "run", return_value=logs):
            self.assertEqual("viaproxy", husknet.start_viaproxy("husknet", "26.3"))
        args = docker.call_args_list[-1].args
        self.assertEqual('"26.3"', args[args.index("--backend-version") + 1])
        self.assertIn("husknet.viaproxy=26.3", args)  # the label, which finds it to reuse, isn't quoted


if __name__ == "__main__":
    unittest.main()
