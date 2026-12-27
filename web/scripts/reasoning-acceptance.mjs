#!/usr/bin/env node
// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
// Run from the frozen repo after preparing the build and baseline evidence. Never reuse an evidence directory.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import net from 'node:net'
import { spawn, execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { parseArgs } from 'node:util'
import { setTimeout as sleep } from 'node:timers/promises'
import { runFixture } from '../tests/reasoning-acceptance/fixture.mjs'
import { runLive } from '../tests/reasoning-acceptance/live.mjs'
import { verify } from '../tests/reasoning-acceptance/verify.mjs'

const { values: args, tokens } = parseArgs({
  tokens: true,
  options: Object.fromEntries(['phase', 'run', 'out', 'blind'].map(key => [key, { type: 'string' }])),
})
const { phase } = args
assert(
  ['fixture', 'live', 'verify'].includes(phase) &&
    args.run &&
    args.out &&
    tokens.length === Object.keys(args).length,
  'Usage: --phase fixture|live|verify --run DIR --out DIR [--blind DIR]'
)
const root = fs.realpathSync('.'),
  web = path.join(root, 'web'),
  next = path.join(web, '.next')
const external = dir => {
  const name = fs.realpathSync(dir)
  assert(
    fs.statSync(name).isDirectory() && name !== root && !name.startsWith(root + path.sep),
    'Use an existing isolated directory outside the source tree'
  )
  return name
}
const out = external(args.out),
  run = external(args.run)
assert(out !== run && !out.startsWith(run + '/') && !run.startsWith(out + '/'))
const read = file => fs.readFileSync(file, 'utf8').trim()
const json = file => JSON.parse(read(file))
const hash = data => createHash('sha256').update(data).digest('hex')
const digest = file => hash(fs.readFileSync(file))
const save = (name, data) => {
  const file = path.resolve(out, name)
  assert(file.startsWith(out + '/') && !fs.lstatSync(file, { throwIfNoEntry: false })?.isSymbolicLink())
  fs.mkdirSync(path.dirname(file), { recursive: true })
  assert(
    fs.realpathSync(path.dirname(file)).startsWith(out + '/') || fs.realpathSync(path.dirname(file)) === out
  )
  fs.writeFileSync(file, JSON.stringify(data, null, 2) + '\n', { mode: 0o600 })
}
const git = (...argv) => execFileSync('git', argv, { encoding: 'utf8', maxBuffer: 64 << 20 }).trim()
const sha = git('rev-parse', 'HEAD')
function resolveBase(ref) {
  if (!ref || !/^[\w./-]+$/.test(ref) || ref.startsWith('-')) return null
  try {
    return git('rev-parse', '--verify', '--quiet', ref + '^{commit}')
  } catch {
    return null
  }
}
const base = resolveBase(process.env.BASE)
const bin = process.env.VIRTUAL_ENV ? path.join(process.env.VIRTUAL_ENV, 'bin', 'python') : 'python3'
const report = {
  phase,
  sha,
  base,
  node: process.version,
  started: new Date().toISOString(),
  processes: [],
  ports: [],
  failures: [],
}
const children = new Set()
const contexts = new Set()
const lock = path.join(os.homedir(), '.learner-studio-reasoning-acceptance.lock')
let ownsSlot = false
function releaseSlot() {
  if (ownsSlot && fs.existsSync(lock) && read(lock) === String(process.pid)) fs.unlinkSync(lock)
  ownsSlot = false
}
const env = {
  PATH: process.env.PATH,
  LANG: 'en_US.UTF-8',
  TMPDIR: run + '/',
  TMP: run,
  TEMP: run,
  HOME: run,
  DEEPTUTOR_HOME: run + '/test-home',
  PYTHONDONTWRITEBYTECODE: '1',
  PYTHONUNBUFFERED: '1',
  NEXT_TELEMETRY_DISABLED: '1',
  HF_HUB_OFFLINE: '1',
  TRANSFORMERS_OFFLINE: '1',
  NO_PROXY: 'localhost,127.0.0.1,::1',
  HTTP_PROXY: 'http://127.0.0.1:9',
  HTTPS_PROXY: 'http://127.0.0.1:9',
  npm_config_offline: 'true',
  PLAYWRIGHT_BROWSERS_PATH:
    process.env.PLAYWRIGHT_BROWSERS_PATH || path.join(os.homedir(), 'Library/Caches/ms-playwright'),
}
const check = (command, argv, vars = env) =>
  execFileSync(command, argv, {
    env: vars,
    encoding: 'utf8',
    timeout: 120000,
    maxBuffer: 32 << 20,
    stdio: ['ignore', 'pipe', 'pipe'],
  }).trim()
const python = (code, vars = env, args = []) => check(bin, ['-B', '-c', code, ...args], vars)
const url = port => 'http://127.0.0.1:' + port
const safe = e => {
  // Playwright errors can contain URL queries, payloads and text snapshots.
  const where = e.stack?.split('\n').find(l => /at .*reasoning-acceptance.*:\d+:\d+/.test(l))
  return [
    e.name,
    String(e.message)
      .split('\n')[0]
      .replace(/https?:\S+|(?:token|cookie|key)=\S+/gi, '[redacted]')
      .slice(0, 190),
    where?.replace(root, ''),
  ]
    .filter(Boolean)
    .join(' ')
}
async function bind(port = 0) {
  return new Promise((ok, fail) => {
    const s = net.createServer()
    s.once('error', fail).listen(port, '127.0.0.1', () => ok(s))
  })
}
async function allocate(pair = false) {
  for (let i = 0; i < 20; i++) {
    const a = await bind()
    const n = a.address().port
    let b
    try {
      if (pair) b = await bind(n + 1)
      return n
    } catch (e) {
      if (e.code !== 'EADDRINUSE') throw e
    } finally {
      a.close()
      b?.close()
    }
  }
  throw Error('No free consecutive loopback ports')
}
async function released(port) {
  for (let i = 0; i < 40; i++) {
    try {
      const server = await bind(port)
      server.close()
      report.ports.push({ port, released: true })
      return
    } catch {
      await sleep(100)
    }
  }
  report.ports.push({ port, released: false })
  throw Error('Loopback port not released: ' + port)
}
function start(label, cmd, argv, vars, cwd = root) {
  const child = spawn(cmd, argv, { env: vars, cwd, detached: true, stdio: 'ignore' })
  const entry = {
    label,
    pid: child.pid,
    closed: false,
    command: [path.basename(cmd), ...argv.map(v => v.replace(root, '<repo>').replace(out, '<out>'))],
  }
  report.processes.push(entry)
  children.add(child)
  child.done = new Promise(resolve => {
    child.once('error', e => {
      entry.error = e.code
    })
    child.once('close', (code, signal) => {
      Object.assign(entry, { code, signal, closed: true })
      children.delete(child)
      resolve(code)
    })
  })
  return child
}
function kill(child, signal) {
  if (!child?.pid || !children.has(child)) return
  try {
    process.kill(-child.pid, signal)
  } catch (e) {
    if (e.code !== 'ESRCH') throw e
  }
}
async function stop(child) {
  if (!child) return
  kill(child, 'SIGTERM')
  const until = Date.now() + 8000
  while (children.has(child) && Date.now() < until) await sleep(80)
  kill(child, 'SIGKILL')
  await child.done
}
for (const signal of ['SIGINT', 'SIGTERM'])
  process.once(signal, async () => {
    report.failures.push(signal)
    await Promise.allSettled([...contexts].map(ctx => ctx.close()))
    await Promise.all([...children].map(stop))
    releaseSlot()
    save(phase + '.json', report)
    process.exit(130)
  })
async function ready(child, endpoint) {
  const deadline = Date.now() + 90000
  while (Date.now() < deadline && children.has(child)) {
    try {
      const r = await fetch(endpoint, { redirect: 'manual', signal: AbortSignal.timeout(2000) })
      await r.body?.cancel()
      if (r.ok && children.has(child)) return
    } catch {
      /* wait for the process we just spawned */
    }
    await sleep(150)
  }
  throw Error('Startup failed for ' + new URL(endpoint).pathname)
}
const sandbox = kind => fs.mkdtempSync(path.join(run, kind + '-'))
async function stack(label, fn, { fixture = false, pair = false, enabled = true, accounts = false } = {}) {
  const home = sandbox('verification')
  const b = await allocate(pair)
  let w = await allocate()
  while (w === b || w === b + 1) w = await allocate()
  const api = url(b),
    origin = url(w)
  const vars = {
    ...env,
    HOME: home,
    DEEPTUTOR_HOME: home,
    DEEPTUTOR_API_BASE_URL: api,
    DEEPTUTOR_REASONING_LABS: enabled ? '1' : '0',
    NEXT_PUBLIC_API_BASE: api,
    DEEPTUTOR_AUTH_ENABLED: 'false',
    NEXT_PUBLIC_AUTH_ENABLED: 'false',
    HOSTNAME: '127.0.0.1',
    PORT: String(w),
    BACKEND_PORT: String(b),
    FRONTEND_PORT: String(w),
    WEB_BASE_URL: origin,
    PYTHON: bin,
    PW_SERIAL: '1',
  }
  if (accounts)
    Object.assign(vars, {
      AUTH_ENABLED: 'true',
      DEEPTUTOR_AUTH_ENABLED: 'true',
      NEXT_PUBLIC_AUTH_ENABLED: 'true',
    })
  let backend, frontend, password
  try {
    if (!fixture) {
      const settings = path.join(home, 'data/user/settings')
      fs.mkdirSync(settings, { recursive: true })
      fs.writeFileSync(settings + '/main.yaml', 'system:\n  language: en\nlogging:\n  level: WARNING\n', {
        flag: 'wx',
      })
      python('from deeptutor.services.setup import init_user_directories; init_user_directories()', vars)
      if (accounts)
        password = python(
          "from secrets import token_urlsafe; from deeptutor.services.auth import add_user; p=token_urlsafe(); add_user('qaa',p,'admin'); add_user('qab',p); add_user('qac',p,preset='learner'); print(p)",
          vars
        )
          .split('\n')
          .at(-1)
      backend = start(
        label + '/api',
        bin,
        [
          '-B',
          '-m',
          'uvicorn',
          'deeptutor.api.main:app',
          '--host',
          '127.0.0.1',
          '--port',
          String(b),
          '--no-access-log',
        ],
        vars
      )
      await ready(backend, api + '/health/ready')
    }
    frontend = start(label + '/web', process.execPath, [path.join(next, 'standalone/server.js')], vars)
    await ready(frontend, origin + '/login')
    async function login(context, account = 'a') {
      if (accounts) {
        await context.clearCookies()
        const res = await context.request.post(origin + '/api/auth/login', {
          data: { username: 'qa' + account, password },
        })
        assert(res.ok() && (await res.json()).username === 'qa' + account, 'Wrong account')
        const status = await context.request.get(origin + '/api/auth/status')
        assert(status.ok() && (await status.json()).username === 'qa' + account, 'Account readback failed')
        return
      }
      const token = python(
        'from deeptutor.services.local_auth import rotate_local_bootstrap_token as f; print(f())',
        vars
      )
        .split('\n')
        .at(-1)
      const auth = await context.request
        .get(origin + '/api/auth/local-bootstrap', {
          params: { token, next: '/studio' },
          maxRedirects: 0,
        })
        .catch(() => {
          throw Error('Bootstrap request failed')
        })
      assert(
        auth.status() === 303 &&
          (await context.cookies(origin)).some(c => c.name === 'dt_token' && c.httpOnly),
        'No authenticated HttpOnly session'
      )
      const status = await context.request.get(origin + '/api/auth/status')
      assert(status.ok() && (await status.json()).authenticated, 'Authentication readback failed')
    }
    const result = await fn({ origin, api, home, vars, login, b, w, python: (s, a) => python(s, vars, a) })
    assert(children.has(frontend) && (!backend || children.has(backend)), 'Service exited during run')
    return result
  } finally {
    await Promise.all([stop(frontend), stop(backend)])
    await Promise.all([w, b, ...(pair ? [b + 1] : [])].map(released))
  }
}
function fingerprint() {
  const build = read(path.join(next, 'BUILD_ID'))
  assert(
    build && build === read(out + '/build-id.txt') && build === read(next + '/standalone/.next/BUILD_ID'),
    'BUILD_ID mismatch'
  )
  const files = ['package-lock.json', '.next/standalone/server.js']
  const sums = read(out + '/web.sha256').split('\n')
  for (const file of files)
    assert(
      sums.some(s => s.trim().split(/\s+/).join(' ') === digest(web + '/' + file) + ' ' + file),
      'Build digest mismatch ' + file
    )
  const assets = fs
    .readdirSync(next + '/static', { recursive: true })
    .sort()
    .filter(f => fs.statSync(next + '/static/' + f).isFile())
  assert(assets.length > 0)
  const resources = assets.map(f => {
    const d = digest(next + '/static/' + f)
    assert(d === digest(next + '/standalone/.next/static/' + f), 'Standalone mismatch ' + f)
    return [f, d]
  })
  return { build, staticHash: hash(JSON.stringify(resources)), server: digest(web + '/' + files[1]) }
}
const ctx = {
  root,
  web,
  next,
  run,
  out,
  sha,
  base,
  bin,
  env,
  read,
  json,
  hash,
  digest,
  git,
  save,
  check,
  python,
  report,
  stack,
  sandbox,
  start,
  stop,
  released,
  safe,
  fingerprint,
  contexts,
}
function preflight() {
  assert(
    base &&
      git('rev-parse', base + '^{commit}') &&
      process.env.SHA === sha &&
      read(out + '/revision.txt') === sha,
    'Missing or stale BASE/SHA/revision'
  )
  assert(
    !git('status', '--porcelain=v1') && !read(out + '/before.txt') && !read(out + '/after.txt'),
    'Dirty candidate'
  )
  assert(
    process.versions.node.split('.')[0] === '22' &&
      process.env.VIRTUAL_ENV &&
      python('import sys;print(sys.version_info[:2])') === '(3, 12)',
    'Node 22 and Python 3.12 venv required'
  )
  assert(process.env.LISTS && process.env.BASE_EVIDENCE, 'LISTS and BASE_EVIDENCE required')
  external(process.env.LISTS)
  external(process.env.BASE_EVIDENCE)
  assert(fs.statSync(out + '/python-deps.txt').size > 0, 'Missing pinned dependencies')
  assert(
    !process.env.PYTEST_ADDOPTS && !process.env.DEEPTUTOR_NEXT_DIST_DIR,
    'Unexpected test or build override'
  )
  Object.assign(report, fingerprint())
  if (phase !== 'fixture' && (base !== sha || phase === 'verify')) {
    assert(args.blind, '--blind is required in live and verify')
    ctx.blind = external(args.blind)
    assert(!out.startsWith(ctx.blind + '/') && ctx.blind !== out && !ctx.blind.startsWith(out + '/'))
  }
}
if (phase === 'verify') {
  try {
    preflight()
  } catch (e) {
    report.failures.push(safe(e))
  }
  process.exitCode = await verify(ctx)
} else {
  assert(!fs.existsSync(out + '/' + phase + '.json'), 'Keep the original evidence. Start a new run.')
  try {
    preflight()
    // Fail closed on a second runner, even across separate checkouts or evidence roots.
    const owner = fs.openSync(lock, 'wx', 0o600)
    try {
      fs.writeFileSync(owner, String(process.pid))
      ownsSlot = true
      if (phase === 'fixture') await runFixture(ctx)
      else await runLive(ctx)
    } finally {
      fs.closeSync(owner)
      await Promise.allSettled([...contexts].map(ctx => ctx.close()))
      releaseSlot()
    }
    assert(!git('status', '--porcelain=v1') && git('rev-parse', 'HEAD') === sha, 'Source changed')
    const after = fingerprint()
    for (const key of Object.keys(after)) assert(report[key] === after[key], 'Build changed')
  } catch (e) {
    report.failures.push(safe(e))
  } finally {
    await Promise.all([...children].map(stop))
    report.finished = new Date().toISOString()
    report.exitCode = report.failures.length ? 1 : 0
    save(phase + '.json', report)
    if (report.failures.length) console.error(report.failures.join('\n'))
    process.exitCode = report.exitCode
  }
}
