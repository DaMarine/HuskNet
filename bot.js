// A bot player for HuskNet's Bot class, in husknet. It joins the network through the proxy, then evaluates the
// JavaScript expressions it reads from stdin, one JSON request per line, and writes the results to stdout:
//
//   {"id": 1, "js": "bot.health"}  ->  {"id": 1, "value": 20}, or {"id": 1, "error": "..."}
//
// It awaits a value that's a promise. If it can't join, or leaves, it writes {"left": "why"} and exits.
// Usage: node bot.js USERNAME VERSION
console.log = console.error // keep stdout for replies
const mineflayer = require('mineflayer')
const { createInterface } = require('readline')

const [username, version] = process.argv.slice(2)
const send = (message) => process.stdout.write(`${JSON.stringify(message)}\n`)
const leave = (message) => { send(message); process.exit() }

let bot
try {
  bot = mineflayer.createBot({ host: 'proxy', username, version, auth: 'offline' })
} catch (error) {
  const supports = `Mineflayer ${require('mineflayer/package.json').version} supports Minecraft up to` +
    ` ${mineflayer.latestSupportedVersion}, not ${version}`
  // minecraft-protocol rejects versions it has no data for, and Mineflayer ones newer than it supports
  const unsupported = /unsupported protocol version|is not supported/.test(error.message)
  leave(unsupported ? { unsupported: supports } : { left: error.message })
}

// Plain text from a chat component, in JSON or NBT
const ChatMessage = require('prismarine-chat')(bot.registry)
function text (component) {
  try {
    return ChatMessage.fromNotch(component).toString()
  } catch {
    return String(component)
  }
}

// The chat and action bar messages the bot has received, as plain text, oldest first
const messages = []
bot.on('messagestr', (message) => messages.push(message))
bot._client.on('action_bar', (packet) => messages.push(text(packet.text))) // Paper's; Mineflayer drops them

bot.on('kicked', (reason) => leave({ left: `kicked: ${text(reason)}` }))
bot.on('error', (error) => leave({ left: error.message }))
bot.on('end', (reason) => leave({ left: `disconnected (${reason})` }))

// What expressions can use
const scope = {
  bot,
  messages,
  spawned: new Promise((resolve) => bot.once('spawn', resolve)),
  // The items in the bot's inventory, as {name: count}
  items () {
    const items = {}
    for (const { name, count } of bot.inventory.items()) items[name] = (items[name] ?? 0) + count
    return items
  },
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
  .on('close', () => { bot.quit(); setTimeout(() => process.exit(), 1000) }) // Python is done with the bot
