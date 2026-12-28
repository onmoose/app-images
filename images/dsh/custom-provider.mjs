/**
 * Adds one OpenAI-compatible provider to DeepSeek Harness, from three variables:
 * - DSH_CUSTOM_BASE_URL: the endpoint, such as https://llm.example.com/v1
 * - DSH_CUSTOM_MODEL: the model id to send to it
 * - DSH_CUSTOM_API_KEY: its key. Optional: a server of your own may need none.
 *
 * start.sh runs this at each start, before dsh. It writes the setting that dsh
 * documents for a custom model API (docs/user/guide/providers.md upstream), in the
 * file its own Models page writes: $DSH_HOME/profiles/<name>/cordis.patch.yml.
 *
 * That is the user's file, and it is the only place that works:
 * - An extra file (`--patch`) is stronger than the user's, and dsh replaces a whole
 *   entry and never merges two. It would hide the user's own providers, and the
 *   page would refuse to save a provider or a default model.
 * - A second copy of the provider plugin does not load, because both copies declare
 *   the same built-in providers.
 * - DEEPSEEK_BASE_URL moves DeepSeek's own provider, so the user's DeepSeek key would
 *   go to our server.
 *
 * So this writes one block between START and END, and leaves every other byte. At
 * each start it takes the old block out first, so a changed or cleared value leaves
 * nothing behind. When the file has a shape it does not know, it changes nothing and
 * says so. The key is not in the file: `apiKeyEnv` names the variable.
 */
import {
  closeSync, existsSync, fsyncSync, mkdirSync, openSync, readFileSync, renameSync, rmdirSync, rmSync, statSync, writeSync,
} from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { isDeepStrictEqual } from 'node:util'

// The YAML parser of dsh's own config editor, which writes the same file.
const editor = '/opt/dsh/lib/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/dsh-config-editor/package.json'
const { isMap, isSeq, parseDocument } = createRequire(editor)('yaml')

const START = '# >>> added by moose, made again at each start >>>'
const END = '# <<< added by moose <<<'
// A line of the user's that the block stands in for, such as the `[]` of an empty list.
const INSTEAD = '# instead of: '
const KEY = 'DSH_CUSTOM_API_KEY'
const HOME = process.env.DSH_HOME || join(process.env.HOME, '.dsh')
// `web` is the page. `headless` is `dsh headless`, typed in the app's terminal.
const PROFILES = ['web', 'headless']
// Remembers in which profiles we have set the default model (see setUp).
const STATE = join(HOME, '.moose-provider.json')
// What dsh writes for a new profile (packages/boot/app-boot/src/profile.ts upstream).
const TEMPLATE = `# Your patch layer for this dsh profile, applied after every bundle layer:
# a top-level YAML array of loader patch entries (id-targeted config
# overrides, disables, and insert lists; \`!!js\` expressions allowed).
[]
`

const value = name => (process.env[name] ?? '').trim()
const baseURL = value('DSH_CUSTOM_BASE_URL').replace(/\/+$/, '')
const model = value('DSH_CUSTOM_MODEL')
const on = baseURL !== '' && model !== ''

/**
 * The names the page shows. A model id that starts with "moose-" is Antler, moose's
 * AI service, and the rest of the id is the size. The id decides and not the address,
 * since Antler can be reached at more than one. Any other server is named by its
 * host. The Models page also shows the provider's id, so that is readable too. A host
 * with no dot could be the id of one of dsh's built-in providers.
 */
function names() {
  const size = /^moose-(.+)$/.exec(model)?.[1]
  if (size !== undefined) {
    const words = size.split('-').filter(Boolean).map(word => word[0].toUpperCase() + word.slice(1))
    return { id: 'antler', provider: 'Antler', model: words.join(' ') || model }
  }
  let host = ''
  try { host = new URL(baseURL).hostname } catch {}
  host ||= baseURL.replace(/^[a-z]+:\/\//i, '').split('/')[0]
  return { id: host.includes('.') ? host.toLowerCase() : `${host.toLowerCase()}-server`, provider: host, model }
}

/** The document, or undefined when dsh could not read this text as a list either. */
function parse(text) {
  const document = parseDocument(text, { customTags: [{ tag: 'tag:yaml.org,2002:js', resolve: source => source }] })
  return document.errors.length === 0 && isSeq(document.contents) ? document : undefined
}
/** The last entry that sets this id's config, which is the one dsh uses. */
const entry = (document, id) => document.contents.items.findLast(
  item => isMap(item) && item.get('id') === id && !item.has('insert') && item.has('config'))
function providersOf(document) {
  const providers = entry(document, 'llm-pi-ai')?.getIn(['config', 'providers'])
  return isMap(providers) ? providers : undefined
}
const keyOf = pair => String(pair.key?.value ?? pair.key)
const isOurs = pair => isMap(pair.value) && pair.value.get('apiKeyEnv') === KEY
const defaultOf = document => entry(document, 'agent-default-model')?.getIn(['config', 'provider'])

/** The ids that are ours. "antler" stays ours when the user deleted it on the page. */
function ourIds(document) {
  const pairs = providersOf(document)?.items ?? []
  const ids = new Set(pairs.filter(isOurs).map(keyOf))
  if (!pairs.some(pair => keyOf(pair) === 'antler' && !isOurs(pair))) ids.add('antler')
  return ids
}

/** Our settings in a document: provider pairs, or whole entries that hold only ours. */
function ourNodes(document) {
  const found = []
  const providers = providersOf(document)
  const mine = providers?.items.filter(isOurs) ?? []
  if (mine.length > 0) found.push(...mine.length === providers.items.length ? [entry(document, 'llm-pi-ai')] : mine)
  if (ourIds(document).has(defaultOf(document))) found.push(entry(document, 'agent-default-model'))
  return found
}

/** Take our settings out of a document. */
function takeOut(document) {
  for (const node of ourNodes(document)) {
    const items = isMap(node) ? document.contents.items : providersOf(document).items
    items.splice(items.indexOf(node), 1)
  }
  return document
}

/** Take our settings out of the text, each as whole lines, so the rest and its comments stay. */
function takeOutLines(text) {
  const lines = text.split('\n')
  const lineOf = offset => text.slice(0, offset).split('\n').length - 1
  for (const node of ourNodes(parse(text))) {
    const [from, to] = isMap(node) ? node.range : [node.key.range[0], node.value.range[1]]
    let last = lineOf(Math.max(from, to - 1))
    while (/^\s*(#|$)/.test(lines[last])) last--
    for (let i = lineOf(from); i <= last; i++) lines[i] = undefined
  }
  return lines.filter(line => line !== undefined)
}

/** Cut the block out as text, when both markers are there once and in order. */
function cut(text) {
  const lines = text.split('\n')
  const at = marker => lines.flatMap((line, i) => line.trim() === marker ? [i] : [])
  const [starts, ends] = [at(START), at(END)]
  if (starts.length !== 1 || ends.length !== 1 || ends[0] < starts[0]) return undefined
  const kept = lines.slice(starts[0], ends[0]).filter(line => line.startsWith(INSTEAD)).map(line => line.slice(INSTEAD.length))
  return [...lines.slice(0, starts[0]), ...kept, ...lines.slice(ends[0] + 1)].join('\n')
}

/**
 * The text without our settings. The block is cut out as text, so the rest keeps
 * every byte. But the page writes the whole file again when the user changes
 * something, and that can move a marker or put the user's own settings inside the
 * block. The cut would then lose them. So its result must say the same as the file
 * with only our settings taken out. If not, only the lines of our settings go.
 */
function strip(text) {
  if (parse(text) === undefined) return undefined
  const marked = line => [START, END].includes(line.trim()) || line.trim().startsWith(INSTEAD)
  // An entry with no providers left says the same as no entry.
  const rows = document => document.toJS().filter(row => row?.id !== 'llm-pi-ai'
    || !isDeepStrictEqual(Object.keys(row.config ?? {}), ['providers']) || Object.keys(row.config.providers ?? {}).length > 0)
  const right = rows(takeOut(parse(text)))
  const unmarked = takeOutLines(text).filter(line => !marked(line))
  const candidates = [cut(text), unmarked.join('\n'), [...unmarked, '[]', ''].join('\n')]
  return candidates.find((candidate) => {
    const document = candidate === undefined ? undefined : parse(candidate)
    return document !== undefined && isDeepStrictEqual(rows(document), right)
  })
}

/** Put the block in front of the line at `offset`, in place of the lines in `instead`. */
function insert(text, offset, rows, instead = '') {
  const kept = instead === '' ? [] : instead.replace(/\n$/, '').split('\n').map(line => INSTEAD + line)
  const block = [START, ...kept, ...rows, END].join('\n')
  const [before, after] = [text.slice(0, offset), text.slice(offset + instead.length)]
  if (after !== '' || text === '' || text.endsWith('\n')) return `${before}${block}\n${after}`
  return instead === '' ? `${before}\n${block}` : `${before}${block}`
}

/**
 * Add the provider, and the default model when `selection` is given. The two sit in
 * different entries, and the block must be one piece. So the provider goes at the end
 * of the user's last provider entry, and the default model is the entry right after.
 */
function add(text, id, profile, selection) {
  const pair = indent => `${indent}${JSON.stringify(id)}: ${JSON.stringify(profile)}`
  const defaults = selection ? ['- id: agent-default-model', `  config: ${JSON.stringify(selection)}`] : []
  const document = parse(text)
  const user = entry(document, 'llm-pi-ai')
  if (user === undefined) {
    const rows = ['- id: llm-pi-ai', '  config:', '    providers:', pair('      '), ...defaults]
    if (!document.contents.flow) return insert(text, text.length, rows)
    const start = document.contents.range[0]
    const empty = /^\[ *\] *(\n|$)/.exec(text.slice(start))
    return empty !== null && (start === 0 || text[start - 1] === '\n') ? insert(text, start, rows, empty[0]) : undefined
  }
  const providers = providersOf(document)
  if (providers === undefined || user.flow || document.contents.flow) return undefined
  if (providers.flow) {
    // The page leaves `providers: {}` when the user deletes the last one.
    const start = text.lastIndexOf('\n', providers.range[0] - 1) + 1
    const empty = /^( +)providers: *\{ *\} *(\n|$)/.exec(text.slice(start))
    return empty === null ? undefined : insert(text, start, [`${empty[1]}providers:`, pair(`${empty[1]}  `), ...defaults], empty[0])
  }
  const first = providers.items[0].key.range[0]
  const indent = text.slice(text.lastIndexOf('\n', first - 1) + 1, first)
  if (!/^ +$/.test(indent)) return undefined
  // Go to the end of the last provider: lines that are deeper, or as deep, as the first one.
  let offset = first - indent.length
  let end = offset
  while (offset < text.length) {
    const next = text.indexOf('\n', offset) < 0 ? text.length : text.indexOf('\n', offset) + 1
    const line = text.slice(offset, next)
    if (line.trim() !== '' && !line.startsWith(indent)) break
    if (line.trim() !== '') end = next
    offset = next
  }
  return insert(text, end, [pair(indent), ...defaults])
}

/** Write a file so that a crash leaves the old one or the new one, never a part. */
function replace(file, text, mode) {
  const temporary = `${file}.moose-new`
  rmSync(temporary, { force: true })
  const handle = openSync(temporary, 'wx', mode)
  try {
    writeSync(handle, text)
    fsyncSync(handle)
  } finally {
    closeSync(handle)
  }
  renameSync(temporary, file)
}

/** Set up one profile. Returns the line for the log. */
function setUp(name, state, home) {
  const file = join(HOME, 'profiles', name, 'cordis.patch.yml')
  const exists = existsSync(file)
  if (!exists && !on) return undefined
  const text = exists ? readFileSync(file, 'utf8') : TEMPLATE
  const clean = strip(text)
  if (clean === undefined) return on ? 'off, your own cordis.patch.yml does not parse' : undefined

  let next = clean
  let result
  if (on) {
    const { id: wanted, provider, model: modelName } = names()
    // An id of the user's own stays theirs.
    const taken = new Set((providersOf(parse(clean))?.items ?? []).map(pair => keyOf(pair).toLowerCase()))
    let id = wanted
    for (let n = 2; taken.has(id); n++) id = `${wanted}-${n}`
    // A default model of the user's wins. The page keeps it in an entry of its own, and
    // takes that entry out when they pick dsh's own default. So when we have set a
    // default here before and it is gone now, that was their choice too.
    const chosen = defaultOf(parse(clean)) !== undefined || (home !== undefined && defaultOf(home) !== undefined)
      || (state.default?.includes(name) && defaultOf(parse(text)) === undefined)
    const profile = {
      displayName: provider,
      api: 'openai-completions',
      baseURL,
      apiKeyEnv: KEY,
      // dsh lets a model it does not know answer with 128,000 tokens, and many servers
      // refuse that. For other limits, the user adds the server on the Models page.
      models: [{ id: model, name: modelName, contextWindow: 200000, maxTokens: 16384 }],
    }
    const hidden = home !== undefined && entry(home, 'llm-pi-ai') !== undefined
    const added = hidden ? undefined : add(clean, id, profile, chosen ? undefined : { provider: id, model })
    // Check the result before dsh sees it: ours is in, and taking it out gives the same bytes.
    if (added === undefined || parse(added) === undefined || strip(added) !== clean
      || !providersOf(parse(added))?.items.some(isOurs)) {
      result = 'off, your own cordis.patch.yml sets providers in a way this cannot add to'
    } else {
      next = added
      result = `on, ${provider}, ${modelName}, ${chosen ? 'the default model is your own choice' : 'and the default model'}`
      if (!chosen) state.default = [...new Set([...state.default ?? [], name])]
    }
  }

  if (next !== text || !exists) {
    mkdirSync(dirname(file), { recursive: true })
    replace(file, next, exists ? statSync(file).mode & 0o777 : 0o644)
  }
  // A profile that only this script made goes again.
  if (!on && next === TEMPLATE && !existsSync(join(dirname(file), 'package.json'))) {
    rmSync(file)
    try { rmdirSync(dirname(file)) } catch {}
  }
  return result
}

let state = {}
try { state = JSON.parse(readFileSync(STATE, 'utf8')) } catch {}
// $DSH_HOME/cordis.patch.yml is stronger than the files above.
let home
try { home = parse(readFileSync(join(HOME, 'cordis.patch.yml'), 'utf8')) } catch {}
for (const name of PROFILES) {
  try {
    const result = setUp(name, state, home)
    if (result !== undefined && name === 'web') console.log(`OpenAI-compatible provider: ${result}`)
  } catch (error) {
    console.error(`warning: the OpenAI-compatible provider could not be set up for ${name}: ${error.message}`)
  }
}
if (!on && (baseURL || model)) console.log('OpenAI-compatible provider: off, it needs both a base URL and a model')
if (on) replace(STATE, JSON.stringify(state) + '\n', 0o600)
else rmSync(STATE, { force: true })
