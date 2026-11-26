# HuskNet

Throwaway [HuskSync](https://github.com/WiIIiam278/HuskSync) test networks in Docker. A network is a Velocity
proxy, a few Paper, Folia or Fabric servers running your HuskSync build, a database and Redis. You start it with
one command and remove it with another, and nothing is left behind. Tests can join bot players to it, to check
that a player's data follows them between servers.

```sh
./husknet up                      # Paper, the newest version you've built, servers alpha and beta
./husknet up fabric 1.21.8        # any platform and version (1.21.1+)
./husknet down                    # remove everything
```

Then join `localhost:25565` and switch servers with `/server beta`.

## Requirements

- Docker with Compose 2.23.1 or newer: [Docker Desktop](https://www.docker.com/products/docker-desktop/) or
  [OrbStack](https://orbstack.dev) on macOS.
- Python 3.9 or newer. The one macOS ships is fine, and there's nothing to install.
- A HuskSync build, in a `HuskSync` folder next to this one. `./gradlew build` (or `./gradlew :bukkit:1.21.8:build`)
  there puts jars in `target/`, and HuskNet uses the newest jar for the platform and version you ask for. Folia
  uses the Bukkit jar.

  ```
  Slabserver/
  ├── HuskNet/
  └── HuskSync/
      └── target/
  ```

  To use a HuskSync checkout somewhere else, run HuskNet from it (`../HuskNet/husknet up`) or set
  `HUSKNET_JARS=/path/to/HuskSync/target`. `--jar` installs any jar, such as a release.

Running servers means accepting the [Minecraft EULA](https://aka.ms/MinecraftEULA).

## Commands

| Command | What it does |
|---|---|
| `up [PLATFORM] [VERSION]` | Start a network, or update a running one to match, then wait until HuskSync is up on every server |
| `down [--images]` | Remove the network's containers, volumes and network. `--images` also removes the Docker images |
| `status` | Show the services, their health and the join address |
| `logs [SERVICE...]` | Follow logs: `alpha`, `beta`, …, `proxy`, `db`, `redis` |
| `console SERVICE [COMMAND]` | Open RCON on a server, or the `db` or `redis` client. With a command, run it and exit |
| `restart [SERVICE...]` | Restart services, keeping their data, and wait until HuskSync is back |
| `config [PLATFORM] [VERSION]` | Print the Compose file `up` would use |

```sh
./husknet console alpha husksync status
./husknet console db "SELECT uuid, username FROM husksync_users"
./husknet console redis keys '*'
```

HuskSync replies to console commands in the server log rather than over RCON. So a server command prints
the RCON reply plus whatever the server logged while it ran, and the interactive console streams the server
log as you type.

The proxy runs in offline mode, so you can join with any username (so can bots). It only listens on
`127.0.0.1`, so nothing outside your machine can reach it unless you pass `--port 0.0.0.0:25565`.

### Redeploying a build

Run the same `up` again after rebuilding. Servers whose jar or HuskSync config changed are recreated, and
keep their worlds and HuskSync data. Nothing else restarts. Pointing `up` at a newer Minecraft version
upgrades the network in place, which is how you test HuskSync's data upgrades. Switching platform or
downgrading needs `down` first.

## Changing the servers

| Option | Example |
|---|---|
| `--plugin JAR\|DIR\|URL\|SLUG` adds a plugin or mod: a jar, a directory of jars, a URL, or a [Modrinth](https://modrinth.com) project matched to the platform and version | `--plugin packetevents --plugin ~/Downloads/LuckPerms.jar` |
| `--set KEY=VALUE` changes HuskSync's `config.yml` (values that parse as JSON are read as JSON) | `--set synchronization.mode=DELAY --set synchronization.features.location=true` |
| `-e, --env KEY=VALUE` sets any [itzg/minecraft-server option](https://docker-minecraft-server.readthedocs.io/en/latest/variables/) on every server | `-e MEMORY=4G -e DIFFICULTY=peaceful -e PAPER_BUILD=120` |
| `--op PLAYER` makes a player operator everywhere | `--op Notch` |
| `--db mariadb\|mysql\|postgres\|mongo` picks the database | `--db postgres` |
| `-s, --servers N` sets how many servers sit behind the proxy (default 2). Each takes about 1.6 GB of Docker's memory with the default 1 GB heap | `-s 3` |
| `--jar FILE` installs a specific HuskSync jar, such as a release | `--jar ~/Downloads/HuskSync-Paper-3.8.7.jar 1.21.8` |
| `--java N` overrides the Java version (default: 21 before Minecraft 26.1, 25 after) | `--java 25` |
| `--compose FILE` merges a Compose file over the generated one, for anything else | see below |

Options can be repeated. For example, to inspect the database from your own client, publish its port:

```yaml
# db-port.yaml
services:
  db:
    ports: ["127.0.0.1:3306:3306"]
```

```sh
./husknet up --compose db-port.yaml
```

### Several networks at once

Give each one a `--name` and a free `--port` (`--port 0` picks one), then pass the same `--name` to the
other commands:

```sh
./husknet up fabric 1.21.8 --name fabric --port 25566
./husknet console --name fabric alpha
./husknet down --name fabric
```

## Leaving nothing behind

HuskNet doesn't write files. It generates the Compose file in memory and pipes it to `docker compose`. The
config files the servers need (HuskSync's `config.yml`, `paper-global.yml`, `velocity.toml`) go inside that
file, and Compose copies them into the containers. The only host files involved are your jars and `bot.js`,
which are mounted read-only.

Everything a network creates lives in Docker, labelled with its Compose project, and so do its bots and
ViaProxy. `down` removes it all, then checks by label that nothing is left. Docker keeps the images it
downloaded (about 3 GB for one Java version and database) so the next `up` is quick. `down --images` removes
those too, leaving only Docker itself.

## Tests

HuskNet's own unit tests don't need Docker:

```sh
python3 -B -m unittest discover -s tests
```

The end-to-end tests start a real network on a free port, check HuskSync on every server, have a bot player
carry some diamonds from alpha to beta, then remove the network:

```sh
HUSKNET_E2E=1 python3 -B -m unittest discover -s tests -p test_network.py   # Paper, newest build
HUSKNET_E2E="fabric 1.21.8" python3 -B -m unittest discover -s tests -p test_network.py
```

The upgrade tests save some players' data on one Minecraft version and upgrade the network in place to a newer
one. Then they check that HuskSync upgraded the players' items exactly once, including when an admin restores a
snapshot from before the upgrade. Both versions need a HuskSync build. The first must be older than 1.21.4 and
the second 1.21.4 or newer, because the test item is one that 1.21.4 changed:

```sh
HUSKNET_E2E_UPGRADE=1 python3 -B -m unittest discover -s tests -p test_upgrade.py   # Paper, 1.21.1 to 1.21.8
HUSKNET_E2E_UPGRADE="fabric 1.21.1 1.21.8" python3 -B -m unittest discover -s tests -p test_upgrade.py
```

On Minecraft versions that Mineflayer, which runs the bots, can't join yet, the bots join through
[ViaProxy](https://github.com/ViaVersion/ViaProxy) as the newest version Mineflayer can. Tests with bots are only
skipped on versions ViaProxy can't translate to yet either, which is usually a version that came out in the last
few days.

### Writing tests

[`tests/test_network.py`](tests/test_network.py) doubles as a template. Tests use HuskNet from Python through
`resolve()`, `up()`, `command()`, `restart()` and `down()`. Each test network gets its own `name` and
`port="127.0.0.1:0"`, so it can run alongside the one you're using.

`Bot` joins a bot player, and only returns once HuskSync has synced the player's data. Until then, HuskSync
ignores the player's commands, and wouldn't save their data if they left. If HuskSync says it couldn't sync
them, or hasn't within 30 seconds (`timeout`), `Bot` raises an error with the bot's last messages and what the
server logged meanwhile, which matters because the network and its logs are gone once the tests finish.
`switch()` does the same on the new server.

```python
alice = husknet.Bot(spec.name, "Alice")      # joins alpha, the proxy's first server
alice.chat("/give Alice diamond 7")          # an operator's command, so the Spec needs ops=["Alice"]
alice.count("diamond")                       # 7, counted by the server
alice.switch("beta")                         # returns once HuskSync has synced Alice on beta
alice.wait_for_message("Data synchronized")  # chat and action bar messages
alice.eval("bot.experience.level")           # anything else Mineflayer can do
alice.close()
```

Each bot is a [Mineflayer](https://github.com/PrismarineJS/mineflayer) bot running [`bot.js`](bot.js) in a
Node container on the network. `eval()` runs JavaScript in it, and the other methods are shortcuts for it, so
a new one is usually a line or two.

A bot that joins through ViaProxy sees the game as its own, older version has it. Items that version doesn't
have turn into ones it does, for example. So check what players have on the server, with `count()` or
`command()` (`data get entity`, say), rather than through the bot. Folia doesn't have `/data`, though.

## How it works

- Servers run [itzg/minecraft-server](https://docker-minecraft-server.readthedocs.io), which downloads
  Paper, Folia or Fabric for any version and copies in the plugins and mods it's given. HuskNet adds Fabric
  API and FabricProxy-Lite on Fabric. The proxy runs [itzg/mc-proxy](https://github.com/itzg/docker-bungeecord)
  with Velocity's modern forwarding.
- Each server gets a small HuskSync config pointing at the `db` and `redis` services, with debug logging on
  and update checks off. HuskSync fills in every other setting with its defaults. The server name comes
  from `HUSKSYNC_SERVER_NAME`, so it always matches the proxy.
- `up` waits on each container's health check, then on HuskSync's own log line saying it connected to the
  database and Redis. It stops with that server's error if HuskSync fails to load.
- A bot's container installs Mineflayer as it starts, which takes a few seconds, then joins through the
  proxy. Python sends it JavaScript over stdin and reads the results from stdout.
- No list of versions decides when bots need ViaProxy. Each bot asks the Mineflayer it just installed whether it
  can join the network's version, using the same check Mineflayer makes itself. If it can't, Python starts
  ViaProxy on the network in front of the proxy, and the bot joins through it as Mineflayer's newest version.
  ViaProxy's image is built from its main branch and pulled each time it starts. So a new Minecraft version goes
  through ViaProxy once ViaProxy supports it, then straight to the proxy once a Mineflayer release does.
  ViaProxy stays up for later bots until `down`. After an upgrade, the next bot replaces it with one for the new
  version.
- Images and their versions are constants at the top of `husknet`. A new platform or database is an entry
  in `PLATFORMS` or `DATABASES` plus the lines in `compose_file()` that use it.
