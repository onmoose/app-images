/**
 * The web app on the app port, with the launch token handled for the user.
 *
 * `dsh web` starts with a random token that it prints once, in a URL, on its
 * own stdout. Every page and every /api call needs that token or the signed
 * cookie it buys. The token is never written to disk, and there is no switch
 * to turn the requirement off. A moose user has no shell inside the container,
 * so nobody could read the line: this process starts dsh, reads the token from
 * the line, and buys the cookie. It then puts that cookie on every request and
 * every WebSocket upgrade it forwards, so the browser never sees a login.
 *
 * dsh itself stays on loopback, at 127.0.0.1:3081. This proxy listens on 3080,
 * the manifest's main port. `dsh web` refuses a wildcard bind address, so a
 * loopback bind is also the shape that needs no concrete container address.
 *
 * The cookie is bound to the authority that bought it: dsh names the cookie
 * from a hash of the Host header and signs that authority into the value. So
 * each browser host gets its own cookie, minted on first use and kept here.
 * The proxy forwards the browser's Host untouched, which is what dsh's own
 * Host fence checks, and adds the matching cookie next to it.
 */
import http from 'node:http'
import net from 'node:net'
import { spawn } from 'node:child_process'

/** Where dsh listens. Loopback only, so nothing but this proxy reaches it. */
const UPSTREAM = { host: '127.0.0.1', port: 3081 }
/** The app port the brain routes, and the one the health probe asks. */
const LISTEN_PORT = 3080

/** The advertised root, from the brain. A local default keeps a bare run working. */
const PUBLIC_URL = process.env.MOOSE_APP_URL || `http://127.0.0.1:${LISTEN_PORT}`
/** The authority browsers use, from the advertised root. */
const PUBLIC_HOST = new URL(PUBLIC_URL).host

/** Set once dsh has printed its token and answered a request with the cookie. */
let ready = false
/** One cookie per browser authority, minted on first use. */
const cookies = new Map()
/** Resolves to the launch token once dsh prints it. */
let launchToken
const tokenReady = new Promise((resolve) => { launchToken = resolve })

function log(line) {
  process.stdout.write(line + '\n')
}

/**
 * Start dsh, forward its output to our own stdout (the Logs tab reads it), and
 * take the launch token from the readiness line.
 */
const child = spawn('dsh', [
  'web',
  '--no-open',
  '--host', UPSTREAM.host,
  '--port', String(UPSTREAM.port),
  '--public-url', PUBLIC_URL,
  '--trusted-host', PUBLIC_HOST,
], {
  cwd: process.cwd(),
  env: process.env,
  stdio: ['ignore', 'pipe', 'pipe'],
})

let buffer = ''
child.stdout.setEncoding('utf8')
child.stdout.on('data', (chunk) => {
  process.stdout.write(chunk)
  buffer += chunk
  const lines = buffer.split('\n')
  buffer = lines.pop() ?? ''
  for (const line of lines) {
    const match = line.match(/dsh web: (\S+)/)
    if (match === null) continue
    try {
      const token = new URL(match[1]).searchParams.get('token')
      if (token !== null && token !== '') launchToken(token)
    } catch {
      // Not the URL line, so there is nothing to take from it.
    }
  }
})
child.stderr.pipe(process.stderr)

child.on('exit', (code, signal) => {
  console.error(`dsh exited (code ${String(code)}, signal ${String(signal)}); restart the app`)
  process.exit(code === 0 ? 1 : code ?? 1)
})

/**
 * Buy the signed cookie for one browser authority, once.
 * @param {string} authority - the Host header value the browser sent.
 * @returns {Promise<string|undefined>} the `name=value` pair, or undefined.
 */
async function cookieFor(authority) {
  const known = cookies.get(authority)
  if (known !== undefined) return known
  const token = await tokenReady
  const pair = await new Promise((resolve) => {
    // The token exchange reads no trust list, and dsh never sees this request
    // from the network: it arrives on loopback with the authority the browser
    // will use. The signed value it returns is good for exactly that authority.
    const req = http.request({
      host: UPSTREAM.host,
      port: UPSTREAM.port,
      path: `/?token=${encodeURIComponent(token)}`,
      method: 'GET',
      headers: { host: authority },
    }, (res) => {
      const setCookie = res.headers['set-cookie']
      res.resume()
      if (!Array.isArray(setCookie) || setCookie.length === 0) {
        resolve(undefined)
        return
      }
      resolve(String(setCookie[0]).split(';')[0])
    })
    req.on('error', () => resolve(undefined))
    req.end()
  })
  if (pair !== undefined) cookies.set(authority, pair)
  return pair
}

/**
 * Copy the request headers, replacing any cookie with the one for this host.
 * @param {http.IncomingHttpHeaders} headers - the browser's request headers.
 * @param {string|undefined} cookie - the pair to send to dsh.
 * @returns {http.OutgoingHttpHeaders} headers for the upstream request.
 */
function upstreamHeaders(headers, cookie) {
  const copy = { ...headers }
  for (const name of Object.keys(copy)) {
    if (name.toLowerCase() === 'cookie') delete copy[name]
  }
  if (cookie !== undefined) copy.cookie = cookie
  return copy
}

const server = http.createServer(async (req, res) => {
  // The brain asks this path, and it must prove that dsh serves, not only that
  // this proxy is up. A request to `/` with the cookie is a real page render.
  if (req.url === '/healthz') {
    if (!ready) {
      res.writeHead(503, { 'content-type': 'text/plain; charset=utf-8' })
      res.end('starting\n')
      return
    }
    const authority = `${UPSTREAM.host}:${UPSTREAM.port}`
    const cookie = await cookieFor(authority)
    const probe = http.request({
      host: UPSTREAM.host,
      port: UPSTREAM.port,
      path: '/',
      method: 'GET',
      headers: upstreamHeaders({ host: authority }, cookie),
    }, (answer) => {
      answer.resume()
      res.writeHead(answer.statusCode === 200 ? 200 : 503, { 'content-type': 'text/plain; charset=utf-8' })
      res.end(answer.statusCode === 200 ? 'ok\n' : 'app not ready\n')
    })
    probe.on('error', () => {
      res.writeHead(503, { 'content-type': 'text/plain; charset=utf-8' })
      res.end('app not reachable\n')
    })
    probe.end()
    return
  }

  if (!ready) {
    res.writeHead(503, { 'content-type': 'text/plain; charset=utf-8' })
    res.end('starting\n')
    return
  }

  const authority = String(req.headers.host ?? PUBLIC_HOST)
  const cookie = await cookieFor(authority)
  const upstream = http.request({
    host: UPSTREAM.host,
    port: UPSTREAM.port,
    path: req.url,
    method: req.method,
    headers: upstreamHeaders(req.headers, cookie),
  }, (answer) => {
    res.writeHead(answer.statusCode ?? 502, answer.headers)
    answer.pipe(res)
  })
  upstream.on('error', (error) => {
    console.error(`proxy: ${error.message}`)
    if (!res.headersSent) res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8' })
    res.end('app not reachable\n')
  })
  req.pipe(upstream)
})

// A WebSocket upgrade cannot be expressed through http.request, so the proxy
// hands the socket to a raw tunnel and injects the cookie into the request
// line it forwards. Everything after that is byte-for-byte.
server.on('upgrade', async (req, socket, head) => {
  const authority = String(req.headers.host ?? PUBLIC_HOST)
  const cookie = await cookieFor(authority)
  const lines = [`GET ${req.url} HTTP/1.1`]
  for (let i = 0; i < req.rawHeaders.length; i += 2) {
    if (req.rawHeaders[i].toLowerCase() === 'cookie') continue
    lines.push(`${req.rawHeaders[i]}: ${req.rawHeaders[i + 1]}`)
  }
  if (cookie !== undefined) lines.push(`Cookie: ${cookie}`)
  lines.push('', '')
  const upstream = net.connect(UPSTREAM.port, UPSTREAM.host, () => {
    upstream.write(lines.join('\r\n'))
    if (head.length > 0) upstream.write(head)
    upstream.pipe(socket)
    socket.pipe(upstream)
  })
  upstream.on('error', () => socket.destroy())
  socket.on('error', () => upstream.destroy())
  socket.on('close', () => upstream.destroy())
})

server.listen(LISTEN_PORT, '0.0.0.0', () => {
  log(`dsh proxy: listening on 0.0.0.0:${LISTEN_PORT}, app on ${UPSTREAM.host}:${UPSTREAM.port}`)
})

// Prove dsh prints its token and buys a cookie before the first browser
// arrives, so the install's health probe and the first page do not race the
// token exchange.
tokenReady.then(async () => {
  const authority = `${UPSTREAM.host}:${UPSTREAM.port}`
  const cookie = await cookieFor(authority)
  if (cookie === undefined) {
    console.error('proxy: dsh printed a token but the cookie exchange failed')
    return
  }
  ready = true
  log('dsh proxy: app is serving')
})

for (const signal of ['SIGTERM', 'SIGINT']) {
  process.on(signal, () => {
    child.kill(signal)
    server.close()
    process.exit(0)
  })
}
