// A bot player for HuskNet's Bot class, in husknet. It evaluates the JavaScript expressions it reads from stdin,
// one JSON request per line, and writes the results to stdout:
//
//   {"id": 1, "js": "bot.health"}  ->  {"id": 1, "value": 20}, or {"id": 1, "error": "..."}
//
// It awaits a value that's a promise. Python reads `joinAs` first, then has it connect() to the proxy, or to
// ViaProxy if it joins as an older version than the network's. If it can't join, or leaves, it writes
// {"left": "why"} and exits.
// Usage: node bot.js USERNAME VERSION
console.log = console.error // keep stdout for replies
const mineflayer = require('mineflayer')
const minecraftData = require('minecraft-data')
const { createInterface } = require('readline')

const [username, version] = process.argv.slice(2)
const send = (message) => process.stdout.write(`${JSON.stringify(message)}\n`)
const leave = (message) => { send(message); process.exit() }

// The version the bot joins as: the network's if Mineflayer can join it, or else the newest one it can, which
// ViaProxy translates to the network's. As in createBot, Mineflayer needs minecraft-data to have the version, and
// only joins one newer than the newest it's tested on if it has the same protocol.
const latest = mineflayer.latestSupportedVersion
const data = minecraftData(version)?.version
const canJoin = Boolean(data) && (!data['>'](latest) || data.version === minecraftData(latest).version.version)
const joinAs = canJoin ? version : latest

let bot, ChatMessage // once connect() has created the bot
const messages = [] // the chat and action bar messages the bot has received, as plain text, oldest first

// Plain text from a chat component, in JSON or NBT
function text (component) {
  try {
    return ChatMessage.fromNotch(component).toString()
  } catch {
    return String(component)
  }
}

// Joins the network through `host`, the proxy or ViaProxy, resolving once the bot has spawned
function connect (host) {
  bot = mineflayer.createBot({ host, username, version: joinAs, auth: 'offline' })
  ChatMessage = require('prismarine-chat')(bot.registry)
  bot.on('messagestr', (message) => messages.push(message))
  bot._client.on('action_bar', (packet) => messages.push(text(packet.text))) // Paper's; Mineflayer drops them
  bot.on('kicked', (reason) => leave({ left: `kicked: ${text(reason)}` }))
  bot.on('error', (error) => leave({ left: error.message }))
  bot.on('end', (reason) => leave({ left: `disconnected (${reason})` }))
  return new Promise((resolve) => bot.once('spawn', resolve))
}

// What expressions can use
const scope = {
  get bot () { return bot },
  messages,
  joinAs,
  connect,
  // Moves to another server with the proxy's /server command, resolving once the bot has joined it
  join: (server) => new Promise((resolve) => {
    bot.once('login', resolve)
    bot.chat(`/server ${server}`)
  })
}

const AsyncFunction = (async () => {}).constructor
createInterface({ input: process.stdin })
  .on('line', async (line) => {
    const { id, js } = JSON.parse(line)
    try {
      const value = await new AsyncFunction(...Object.keys(scope), `return (${js})`)(...Object.values(scope))
      send({ id, value: value ?? null })
    } catch (error) {
      send({ id, error: String(error?.message ?? error) })
    }
  })
  .on('close', () => { bot?.quit(); setTimeout(() => process.exit(), 1000) }) // Python is done with the bot
