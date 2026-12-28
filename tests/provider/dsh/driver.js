/**
 * Speaks to DeepSeek Harness for tools/provider_check.py. It runs inside the container, in Node,
 * because the image has no python3.
 *
 * Everything goes through the API the page itself uses, on the port moose routes to. The model picker
 * is `session/modelCatalog`: its groups, names and the default for a new session. The page then puts
 * DeepSeek's own two providers first (packages/client/ui-model-selection/src/client/provider-order.ts
 * upstream), so this does too.
 */
const FOLDER = '/moose/projects'

async function call(method, args) {
  const response = await fetch(`http://127.0.0.1:3080/api/${method}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: crypto.randomUUID(), method, payload: { args } }),
  })
  if (!response.ok) throw new Error(`${method} answered ${response.status}`)
  const { result } = await response.json()
  if (!result.ok) throw new Error(`${method}: ${JSON.stringify(result.error).slice(0, 300)}`)
  return result.value
}

async function list() {
  const catalog = await call('session/modelCatalog', {})
  const rank = group => ['deepseek-account', 'deepseek-official'].indexOf(group.id) + 1 || 3
  const groups = catalog.groups.toSorted((a, b) => rank(a) - rank(b))
  const chosen = groups.find(group => group.id === catalog.default.provider)
  const model = chosen?.models.find(entry => entry.id === catalog.default.model)
  return {
    models: groups.flatMap(group => group.models.map(entry => ({ provider: group.name, model: entry.name }))),
    default: model === undefined ? null : { provider: chosen.name, model: model.name },
  }
}

async function prompt(text) {
  const { sessionId } = await call('session/create', { request: { cwd: FOLDER } })
  await call('session/prompt', {
    request: { requestId: crypto.randomUUID(), sessionId, mode: 'queue', content: [{ type: 'text', text }] },
  })
  for (let i = 0; i < 80; i++) {
    await new Promise(resolve => setTimeout(resolve, 500))
    const { records } = await call('session/events', { request: { address: { kind: 'session', sessionId }, maxMessages: 50 } })
    const events = records.map(record => record.event)
    const end = events.findLast(event => event.type === 'turn/end')
    if (end === undefined) continue
    const said = events.filter(event => event.type === 'assistant/message').flatMap(event => event.data.message?.content ?? event.data.content ?? [])
    return { text: said.filter(part => part.type === 'text').map(part => part.text).join('\n'), end: end.data }
  }
  throw new Error('the turn did not end')
}

const request = JSON.parse(process.argv[1])
;(request.op === 'list' ? list() : prompt(request.text))
  .catch(error => ({ error: `${error.name}: ${error.message}` }))
  .then(answer => console.log(JSON.stringify(answer)))
