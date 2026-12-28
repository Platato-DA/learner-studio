// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
// Only the upstream model speaks scripted HTTP. All browser and service traffic is real.
import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { gzipSync } from 'node:zlib'
import { setTimeout as sleep } from 'node:timers/promises'
import { runBlind, corpus } from './blind.mjs'
import { runVisual, p95 } from './visual.mjs'

const preview = '/api/reasoning-labs/preview'
const cards = [
  { id: 'ride.home', title: /Still 20|骑到家还是/, change: 'home', answer: ['20', '15'] },
  { id: 'books.blue', title: /Which books count|该数哪一组/, change: 'grow_blue', answer: ['4/5', '1/5'] },
  { id: 'logic.badge', title: /Did every badge|有证就都进了/, change: 'stay_out', answer: [false, true] },
]
const button = (scope, name) => scope.getByRole('button', { name }).first()
const experimentList = page => page.getByRole('dialog', { name: /^(All experiments|全部实验)$/ })
const now = () => performance.now()
const editor = p => p.locator('textarea:not([readonly]):visible,[contenteditable="true"]:visible').last()
const value = el => el.evaluate(e => e.value ?? e.innerText)
const started = x => x.sent.filter(r => ['start_turn', 'message'].includes(r.type))
async function until(test, reason, timeout = 12000) {
  const end = now() + timeout
  while (now() < end) {
    const v = await test()
    if (v) return v
    await sleep(40)
  }
  throw Error(reason)
}
async function get(ctx, url) {
  const res = await ctx.request.get(url)
  assert(res.ok(), 'GET ' + url.split('?')[0] + ' ' + res.status())
  return res.json()
}
function observe(page, x) {
  const { c, requests, previews, events, sent, issues } = x
  // Studio keeps /api/task-board/events open. Wait for finite requests, including
  // the chat rail and its route prefetch, without ever excluding a JS or CSS chunk.
  const inFlight = new Set()
  let lastActivity = now()
  const finished = req => {
    if (inFlight.delete(req)) lastActivity = now()
  }
  page.on('requestfinished', finished)
  page.on('requestfailed', finished)
  page.setDefaultTimeout(10000)
  page.setDefaultNavigationTimeout(30000)
  page.on('console', m => {
    if (m.type() === 'error') issues.push('console ' + c.hash(m.text()))
  })
  page.on('pageerror', e => issues.push('page ' + c.hash(e.message)))
  page.on('request', req => {
    const u = new URL(req.url())
    if (req.resourceType() !== 'eventsource' || u.pathname !== '/api/task-board/events') inFlight.add(req)
    if (!['127.0.0.1', 'localhost', '[::1]'].includes(u.hostname) && /^https?:/.test(u.protocol))
      issues.push('external')
    requests.push({ at: now(), path: u.pathname, method: req.method(), resource: req.resourceType() })
  })
  page.on('response', res => {
    if (new URL(res.url()).pathname !== preview) return
    const r = { at: now(), status: res.status(), request: res.request().postDataJSON() }
    previews.push(r)
    const pending = res
      .json()
      .then(body => {
        r.body = body
        r.done = now()
      })
      .catch(() => issues.push('preview unreadable'))
    x.pending.push(pending)
  })
  page.on('websocket', socket => {
    const connection = x.sockets.push(socket)
    if (!['127.0.0.1', 'localhost'].includes(new URL(socket.url()).hostname)) issues.push('external ws')
    for (const [kind, bucket] of [
      ['framesent', sent],
      ['framereceived', events],
    ]) {
      socket.on(kind, ({ payload }) => {
        try {
          bucket.push({ ...JSON.parse(String(payload)), connection, at: now() })
        } catch {
          issues.push('non-json socket frame')
        }
      })
    }
  })
  return () => until(() => !inFlight.size && now() - lastActivity >= 500, 'Home network did not settle')
}
function sanitize(event) {
  const data = event.event ?? event
  return {
    at: event.at,
    connection: event.connection,
    type: data.type,
    seq: data.seq ?? event.seq,
    turn: data.turn_id ?? event.turn_id,
    session: data.session_id ?? event.session_id,
    call: data.tool_call_id ?? data.metadata?.tool_call_id,
    status: data.metadata?.status,
    lab: data.course_lab?.origin?.id,
  }
}
async function execute(c, chromium, label, fn, options = {}) {
  const dir = c.out + '/live/' + label
  fs.mkdirSync(dir, { recursive: true })
  const entry = { label, ok: false, started: Date.now(), screens: [] }
  c.report.scenarios.push(entry)
  try {
    await c.stack(
      label,
      async s => {
        const profile = c.sandbox('browser')
        const ctx = await chromium.launchPersistentContext(profile, {
          headless: true,
          baseURL: s.origin,
          viewport: { width: 1440, height: 900 },
          hasTouch: !!options.touch,
          locale: 'en-US',
          serviceWorkers: 'block',
          extraHTTPHeaders: { Origin: s.origin },
          args: [
            '--disable-background-networking',
            '--disable-component-update',
            '--disable-sync',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
            '--proxy-server=http://127.0.0.1:9',
            '--proxy-bypass-list=localhost;127.0.0.1',
          ],
        })
        c.contexts.add(ctx)
        const page = ctx.pages()[0] ?? (await ctx.newPage())
        const x = {
          ...s,
          c,
          page,
          ctx,
          dir,
          issues: [],
          requests: [],
          sockets: [],
          events: [],
          sent: [],
          previews: [],
          pending: [],
        }
        const shot = async (name, target = page) => {
          const file = name + '.png'
          await target.screenshot({ path: dir + '/' + file, timeout: 8000 })
          const tree = await target.locator('body').ariaSnapshot({ timeout: 4000 })
          // Do not retain private course text, hrefs or chats in the accessibility index.
          entry.screens.push({
            file,
            at: now(),
            sha256: c.digest(dir + '/' + file),
            treeHash: c.hash(tree),
            roles: tree
              .split('\n')
              .map(l => l.match(/^\s*- ([a-z]+)/)?.[1])
              .filter(Boolean),
          })
        }
        const homeReady = observe(page, x)
        ctx.on('page', p => observe(p, x))
        try {
          await s.login(ctx)
          if (!options.accounts) {
            const status = await get(ctx, '/api/settings/studio-setup')
            assert(!status.configured, 'Fresh home already has a configured provider')
            const done = await ctx.request.put('/api/settings/studio-setup', {
              data: { language: 'en', intent: 'course' },
            })
            assert(done.ok(), 'Cannot set language on isolated account')
          }
          const metrics = await fn({ ...x, shot, homeReady, inventory: () => inventory(x) })
          await Promise.all(x.pending)
          Object.assign(entry, metrics)
          assert(entry.screens.length >= 3, 'Missing before/action/restoration screenshots')
          if (!label.startsWith('agent/')) {
            assert(!started(x).length, 'Unrequested turn')
            const forbidden = x.requests.filter(
              r =>
                ['POST', 'PATCH', 'PUT'].includes(r.method) &&
                /\/(attempts?|grade|mastery|plans?|submit|discover|pilot|turns?|generate-title|studio-setup\/(?:test|connect))\b/i.test(
                  r.path
                )
            )
            assert(!forbidden.length, 'Unexpected learning or provider write')
          }
          assert(
            !x.issues.some(q => q.startsWith('external') || q.startsWith('page ')),
            'External or page error'
          )
          if (label.startsWith('layout/')) assert(!x.issues.length, 'Browser errors in visual audit')
        } catch (e) {
          if (!page.isClosed()) await shot('failure').catch(() => {})
          throw e
        } finally {
          await ctx.close()
          c.contexts.delete(ctx)
          const receipts = x.previews.map(({ at, status, done, request, body }) => ({
            at,
            status,
            done,
            op: request.op,
            change: request.change,
            origin: request.origin.kind,
            id: request.origin.id,
            page: request.origin.page,
            version: request.origin.version,
            state: body?.state,
            requestHash: c.hash(JSON.stringify(request)),
            responseHash: body ? c.hash(JSON.stringify(body)) : null,
          }))
          c.save('live/' + label + '/trace.json', {
            requests: x.requests,
            issues: x.issues,
            receipts,
            sent: x.sent.map(sanitize),
            events: x.events.map(sanitize),
          })
          assert(!ctx.pages().length, 'Browser context still open')
        }
      },
      options
    )
    entry.ok = true
  } catch (e) {
    entry.error = c.safe(e)
    c.report.failures.push(label + ' ' + entry.error)
    if (
      c.contexts.size ||
      /Startup failed|launchPersistentContext|Browser context still open|port not released/.test(
        entry.error
      )
    )
      throw e
  }
  entry.finished = Date.now()
  c.save('live/' + label + '/result.json', entry)
  return entry
}
async function inventory(x) {
  const res = {}
  for (const url of ['/api/task-board', '/api/sessions', '/api/learner/learning-data']) {
    const data = await get(x.ctx, url)
    // The inventory timestamp describes this read. Compare all of the durable fields.
    if (url === '/api/learner/learning-data') {
      delete data.generated_at
      res.surfaces = Object.fromEntries(data.surfaces.map(s => [s.key, { count: s.count, bytes: s.bytes }]))
    }
    res[url] = x.c.hash(JSON.stringify(data))
  }
  return res
}
async function home(x) {
  const { page, ctx, shot, requests } = x
  await page.goto('/studio')
  const input = page.getByRole('textbox', { name: /What would you like to ask|想问什么/ })
  await input.waitFor()
  await shot('before')
  assert.equal(await button(page, /^(Ask|问助手)$/).getAttribute('aria-pressed'), 'true')
  const draft = 'QA 草稿 甲',
    note = 'QA 手记 乙'
  await input.fill(draft)
  await input.dispatchEvent('compositionstart')
  await input.dispatchEvent('keydown', { key: 'Enter', keyCode: 229, isComposing: true, bubbles: true })
  await input.dispatchEvent('compositionend')
  assert.equal(await input.inputValue(), draft)
  assert(!new URL(page.url()).searchParams.has('draft'))
  const mode = button(page, /^(Note|随手记)$/)
  await mode.click()
  const field = page.locator('[data-canvas-hero] input:not([type=file])').first()
  await field.fill(note)
  await button(page, /^(Ask|问助手)$/).click()
  assert.equal(await input.inputValue(), draft)
  await mode.click()
  assert.equal(await field.inputValue(), note)
  const count = () => requests.filter(r => r.method === 'POST' && /task-board\/cards/.test(r.path)).length
  await ctx.setOffline(true)
  try {
    await field.press('Enter')
    await page.locator('[role=alert]:visible').first().waitFor()
    assert.equal(await field.inputValue(), note)
    await shot('failed-save')
  } finally {
    await ctx.setOffline(false)
  }
  const baseline = count()
  await field.press('Enter')
  await page.keyboard.press('Enter')
  await until(async () => (await field.inputValue()) === '', 'Note not saved')
  assert.equal(count() - baseline, 1, 'Duplicate note')
  const board = JSON.stringify(await get(ctx, '/api/task-board'))
  assert(board.includes(note) && !board.includes(draft))
  await button(page, /^(Ask|问助手)$/).click()
  await input.press('Enter')
  await page.waitForURL(/draft=/)
  await until(async () => (await value(editor(page))) === draft, 'Prepared question lost')
  assert.equal(started(x).length, 0)
  await shot('prepared')
  const file = page.locator('input[type=file][accept*="image"]').last()
  await file.waitFor({ state: 'attached' })
  const bytes = await page.screenshot({ clip: { x: 0, y: 0, width: 64, height: 64 } })
  await file.setInputFiles({ name: 'qa-attachment.png', mimeType: 'image/png', buffer: bytes })
  await page
    .locator('img[src^="blob:"],img[src^="data:image"],[title="qa-attachment.png"]')
    .last()
    .waitFor()
  assert.equal(await value(editor(page)), draft)
  await shot('attachment')
  await page.goBack()
  await input.waitFor()
  await shot('restored')
  const sample = page.locator('[data-node^="sample:"] article button').first()
  const original = page.url()
  await sample.click()
  await page.waitForURL(/\/courses\/[^?]+/)
  assert.notEqual(page.url(), original)
  await shot('sample')
  return { savedNotes: 1, autoSent: started(x).length }
}

function assets(c, requests) {
  const files = [
    ...new Set(
      requests.map(r => decodeURIComponent(r.path)).filter(f => /^\/_next\/static\/.*\.(js|css)$/.test(f))
    ),
  ]
  return files.map(f => {
    const file = f.slice('/_next/'.length)
    assert(!file.includes('..'))
    const contents = fs.readFileSync(path.join(c.next, file))
    return { file, bytes: contents.length, gzip: gzipSync(contents).length }
  })
}
async function nextReceipt(x, op, action) {
  const n = x.previews.length
  await action()
  const item = await until(
    () => x.previews.slice(n).find(p => p.request.op === op && p.body),
    'No ' + op + ' receipt'
  )
  assert(
    item.status === 200 &&
      item.request.request_id === item.body.request_id &&
      item.request.rev === item.body.rev
  )
  return item.body
}
async function measureCard(x, card) {
  const { page, c, shot, requests, previews, ctx } = x
  const launch = button(page, card.title)
  const dialog = page.locator('dialog[open]').last()
  const pick = dialog.locator('button[aria-keyshortcuts="2"]').first()
  const session = await ctx.newCDPSession(page)
  const samples = []
  const before = await inventory(x)
  for (const cold of [true, false]) {
    await session.send('Network.enable')
    await session.send('Network.setCacheDisabled', { cacheDisabled: cold })
    for (let i = 0; i < 30; i++) {
      const initial = requests.length,
        pre = previews.length
      if (cold) await page.goto('/studio')
      await launch.waitFor()
      // Include the wide-screen chat rail's initial hydration in the home baseline.
      if (cold) await x.homeReady()
      if (i === 0) await shot(cold ? 'cold-before' : 'warm-before')
      assert.equal(previews.length, pre, 'Eager lab data request')
      const begin = requests.length
      const start = now()
      await launch.click()
      await pick.waitFor({ timeout: 3000 })
      await dialog.locator('section svg,section [data-blue]').first().waitFor({ timeout: 3000 })
      assert(await pick.isEnabled())
      const ready = now() - start
      const receipt = await until(() => previews.slice(pre).find(q => q.body), 'Missing live prepare')
      assert(
        receipt.request.origin.id === card.id &&
          receipt.request.op === 'prepare' &&
          receipt.body.state === 'await_prediction' &&
          !receipt.body.comparison
      )
      const bytes = Buffer.byteLength(JSON.stringify(receipt.body))
      if (i === 0) {
        const tree = await dialog.ariaSnapshot()
        const markup = await dialog.innerHTML()
        const leakage =
          /\b(?:expect|trajectory|first_diff|duration_weight|comparison|oracle)\b|15\s*km|1\/5|[✕✓]\s*(?:Contradiction|Consistent)/i
        assert(!leakage.test(tree) && !leakage.test(markup), 'Prediction leakage')
        await shot(cold ? 'cold-active' : 'warm-active')
      }
      const first = now()
      await pick.click()
      assert.equal(await pick.getAttribute('aria-pressed'), 'true')
      const delta = assets(c, requests.slice(begin))
      const preload = assets(c, requests.slice(initial, begin)).map(a => a.file)
      const unique = delta.filter(a => !preload.includes(a.file))
      samples.push({
        cold,
        ready,
        firstInput: now() - first,
        receipt: receipt.done - start,
        bytes,
        unique,
        preload,
      })
      await page.keyboard.press('Escape')
      await dialog.waitFor({ state: 'hidden' })
    }
  }
  await shot('restored')
  c.save('live/cards/' + card.id + '/samples.json', samples)
  const after = await inventory(x)
  assert.deepEqual(after, before, 'Practice added records')
  for (const cold of [true, false]) {
    const times = samples.filter(s => s.cold === cold).map(s => s.ready)
    assert(
      times.length === 30 && Math.max(...times) <= 3000 && p95(times) <= 1000,
      'Readiness budget exceeded'
    )
  }
  return { before, after, sampleCount: samples.length }
}
async function interaction(x, card) {
  const { page, shot, requests, sent } = x
  await page.goto('/studio')
  const open = button(page, card.title)
  await open.waitFor()
  const before = await inventory(x)
  await shot('before')
  await open.click()
  const dialog = page.locator('dialog[open]').last()
  const pick = dialog.locator('button[aria-keyshortcuts="' + (card === cards[2] ? 1 : 2) + '"]').first()
  async function predict() {
    await pick.click()
    await button(dialog, /^(All experiments|全部实验)$/).click()
    const picker = experimentList(page)
    await picker.waitFor()
    await page.keyboard.press('Escape')
    await picker.waitFor({ state: 'hidden' })
    assert.equal(await pick.getAttribute('aria-pressed'), 'true', 'Closing the picker lost the prediction')
    return nextReceipt(x, 'reveal', () => button(dialog, /^(Reveal|揭晓)$/).click())
  }
  const result = await predict()
  assert.deepEqual(result.comparison.after, card.answer)
  await shot('revealed')
  const metrics = {}
  if (card === cards[0]) {
    await dialog.getByText('15', { exact: true }).first().waitFor()
    assert((await dialog.innerText()).match(/60\s*km\s*÷\s*4\s*h/))
    const old = await nextReceipt(x, 'reveal', () => button(dialog, /old total time|原来的总时间/).click())
    assert.deepEqual(old.comparison.after, ['30', '15'])
    await shot('old-clock')
    const neutral = await nextReceipt(x, 'reveal', () => button(dialog, /None of these|都不是/).click())
    assert.equal(neutral.rule_ref, null)
    const revised = await nextReceipt(x, 'reveal', () => button(dialog, /Total distance|总路程/).click())
    assert.deepEqual(revised.comparison.after, ['15', '15'])
    const slider = dialog.getByRole('slider')
    await nextReceipt(x, 'prepare', () => slider.press('End'))
    await until(async () => (await slider.getAttribute('aria-valuenow')) === '1', 'Keyboard endpoint')
    // aria-valuenow updates before the 120 ms transform transition finishes.
    await sleep(250)
    const handle = await slider.boundingBox(),
      box = await slider.locator('..').boundingBox()
    const start = handle.x + handle.width / 2,
      y = handle.y + handle.height / 2
    await page.mouse.move(start, y)
    const n = requests.length,
      ws = sent.length,
      previewTimes = []
    await page.mouse.down()
    for (let i = 1; i <= 105; i++) {
      const oldValue = await slider.getAttribute('transform'),
        t = now()
      await page.mouse.move(start - (box.width * 0.56 * i) / 105, y)
      await slider.evaluate(
        (node, prev) =>
          new Promise((resolve, reject) => {
            const begin = performance.now()
            const tick = () =>
              node.getAttribute('transform') !== prev
                ? resolve()
                : performance.now() - begin > 500
                  ? reject(Error('Stale geometry'))
                  : requestAnimationFrame(tick)
            requestAnimationFrame(tick)
          }),
        oldValue
      )
      previewTimes.push(now() - t)
    }
    assert.equal(requests.length - n + sent.length - ws, 0, 'Request during drag')
    const release = now()
    const dropped = await nextReceipt(x, 'prepare', () => page.mouse.up())
    assert.equal(dropped.change, 'home')
    Object.assign(metrics, { previewTimes, receiptMs: now() - release, dragRequests: 0 })
    assert(p95(previewTimes) <= 100)
  } else if (card === cards[1]) {
    await dialog.getByText('8/40', { exact: true }).waitFor()
    assert.equal(await dialog.locator('[data-blue]').count(), 100)
    assert.equal(await dialog.locator('[data-dim="false"]').count(), 40)
    await nextReceipt(x, 'prepare', () => button(dialog, /Switch the given|切换已知/).click())
    const swapped = await predict()
    assert.equal(swapped.comparison.derived.denominator, 10)
    await dialog.getByText('8/10', { exact: true }).first().waitFor()
    assert.equal(await dialog.locator('[data-dim="false"]').count(), 10)
  } else {
    await dialog.locator('tr[aria-current="true"]').waitFor()
    assert.deepEqual(await dialog.locator('tr[aria-current="true"] td').allTextContents(), [
      '1',
      '0',
      '0',
      '1',
      '0',
    ])
    await nextReceipt(x, 'prepare', () => button(dialog, /Entered without a badge|未佩证却进场/).click())
    assert.deepEqual((await predict()).comparison.after, [true, false])
  }
  await shot('changed')
  await nextReceipt(x, 'prepare', () => button(dialog, /^Undo$|^撤销$/).click())
  await shot('undo')
  await page.keyboard.press('Escape')
  await dialog.waitFor({ state: 'hidden' })
  await open.click()
  await pick.waitFor()
  await shot('reopened')
  assert.deepEqual(await inventory(x), before, 'Unrequested learning write')
  return { id: card.id, answers: result.comparison.after, ...metrics }
}

export async function pickerIsolation({ page, ctx, shot }) {
  await importExample(ctx, 'The outward and return distances are equal.')
  await page.goto('/studio')
  await button(page, /^Questions$/).click()
  const draft = 'Why does the return trip take longer?\nCheck my prediction.'
  const question = page.locator('[data-open="true"] #studio-doubts textarea')
  await question.fill(draft)
  await shot('before')

  const ride = button(page, cards[0].title)
  const desk = page.locator('[data-mode="full"]')
  const trigger = button(desk, /^All experiments$/)
  const lower = desk.locator('aside button[aria-keyshortcuts="1"]')
  const number = desk.locator('aside input')
  const picker = experimentList(page)
  const options = picker.locator('nav button')
  const focused = target => target.evaluate(el => el === document.activeElement)
  async function open() {
    await trigger.click()
    await picker.waitFor()
  }
  async function draftIntact() {
    assert.equal(await question.count(), 1, 'Question wall closed behind workbench')
    assert.equal(await question.inputValue(), draft)
  }
  async function retained(numeric = false) {
    await picker.waitFor({ state: 'hidden' })
    assert(await focused(trigger), 'Focus did not return to All experiments')
    if (numeric) assert.equal(await number.inputValue(), '42')
    else assert.equal(await lower.getAttribute('aria-pressed'), 'true', 'Prediction changed behind picker')
    await draftIntact()
  }
  async function exit() {
    await page.keyboard.press('Escape')
    await desk.waitFor({ state: 'hidden' })
    await draftIntact()
    assert(await focused(ride), 'Focus did not return to the canvas')
  }

  await ride.click()
  await lower.click()
  await trigger.press('Enter')
  await picker.waitFor()
  await shot('picker')
  await page.keyboard.press('Escape')
  await retained()
  await exit()

  await ride.click()
  await lower.click()
  await open()
  await page.mouse.click(2, 2)
  await retained()
  // Click the actual screen coordinates, bypassing Playwright's occlusion check.
  for (const control of [button(desk, /^Return$/), desk.locator('aside button[aria-keyshortcuts="2"]')]) {
    const box = await control.boundingBox()
    await open()
    await page.mouse.click(box.x + box.width - 12, box.y + box.height / 2)
    await retained()
  }
  await open()
  const close = button(picker, /^Close list$/)
  await picker.getByRole('heading', { name: 'All experiments' }).click()
  await page.keyboard.press('Shift+Tab')
  assert(await focused(options.last()), 'Shift+Tab escaped after clicking the title')
  await page.keyboard.press('Tab')
  assert(await focused(close), 'Tab escaped the list')
  await page.keyboard.press('Shift+Tab')
  assert(await focused(options.last()), 'Shift+Tab escaped the list')
  await page.keyboard.press('2')
  await close.click()
  await retained()
  await open()
  await button(picker, cards[0].title).click()
  await retained()

  await open()
  await button(picker, /How much of a cube/).press('Enter')
  await number.waitFor()
  assert(await focused(trigger), 'Keyboard switch lost focus')
  await number.fill('42')
  await open()
  // A focus attempt that reached the numeric field under the former popover must now fail.
  await number.focus()
  assert(await picker.evaluate(el => el.contains(document.activeElement)), 'Numeric field stole focus')
  await page.keyboard.press('Escape')
  await retained(true)
  await exit()

  await ride.click()
  await lower.waitFor()
  await open()
  await button(picker, cards[1].title).click()
  await desk.getByRole('heading', { name: cards[1].title }).waitFor()
  await lower.waitFor()
  assert(await focused(trigger), 'Pointer switch lost focus')

  await lower.click()
  await open()
  await options.first().focus()
  try {
    await page.keyboard.down('Escape')
    await retained()
    const observed = await page.evaluateHandle(() => {
      const key = {}
      window.addEventListener('keydown', e => {
        key.repeatedEscape = e.isTrusted && e.key === 'Escape' && e.repeat
      }, { capture: true, once: true })
      return key
    })
    await page.keyboard.down('Escape')
    assert((await observed.jsonValue()).repeatedEscape, 'No trusted Escape repeat')
    await observed.dispose()
    await shot('held')
    await retained()
  } finally {
    await page.keyboard.up('Escape')
  }
  await exit()
  await shot('restored')
}

const historySeed = String.raw`
import asyncio,json,sys
from deeptutor.services.courses import get_course_service
from deeptutor.services.session import get_session_store
async def seed():
    binding,total=sys.argv[1],int(sys.argv[2])
    course=get_course_service().create(name='Synthetic navigation')
    store=get_session_store()
    ids=[]
    for rank in range(total,0,-1):
        row=await store.create_session(title='QA-title-'+str(rank))
        sid=row['id']
        prefs={'course_id':course.id} if binding=='course' else {'study_library_id':'course:'+course.id}
        await store.update_session_preferences(sid,prefs)
        mid=None
        if rank in (1,total):
            parent=await store.add_message(sid,role='user',content='Q-'+sid)
            mid=await store.add_message(sid,role='assistant',content='ANSWER-'+sid,parent_message_id=parent)
        ids.append([sid,mid])
    print(json.dumps([course.id,*ids[0],ids[-1][0]]))
asyncio.run(seed())
`
async function resume(x, binding, rank) {
  const { python, page, ctx, requests, shot } = x
  const [course, s1, answer, s2] = JSON.parse(
    python(historySeed, [binding, String(rank)])
      .split('\n')
      .at(-1)
  )
  const library = encodeURIComponent('course:' + course),
    root = '/study-desk/' + library + '?view=desk&dt_workspace=&conversation='
  const api = '/api/study-libraries/' + library + '/conversations'
  const history = async () => (await get(ctx, api)).conversations
  const stamp = () =>
    requests.filter(q => q.method === 'POST' && /\/conversations$|^\/api\/sessions$/.test(q.path)).length
  const checks = []
  const assertTarget = async (p, s, n, kind) => {
    await p
      .getByText('ANSWER-' + s, { exact: true })
      .first()
      .waitFor()
    const here = new URL(p.url())
    assert.equal(decodeURIComponent(here.pathname), '/study-desk/course:' + course)
    assert.deepEqual(here.searchParams.getAll('conversation'), [s])
    assert(here.searchParams.get('view') === 'desk' && here.searchParams.get('dt_workspace') === '')
    assert(!(await p.locator('body').innerText()).includes('ANSWER-' + (s === s1 ? s2 : s1)))
    const gets = requests.slice(n).filter(q => q.method === 'GET' && q.path === '/api/sessions/' + s)
    assert(gets.length === 1, 'Expected one detail GET for ' + kind + ', saw ' + gets.length)
    const marker = await p.getByText(/uses its original course scope|旧课内对话使用/).isVisible()
    assert.equal(marker, binding === 'course')
    assert.equal(await editor(p).isEditable(), true)
    checks.push({ kind, sid: s, answer: here.searchParams.get('answer'), detailGets: gets.length })
  }
  let n = requests.length
  await page.goto('/courses/' + course + '?conversation=' + s1 + '&dt_workspace=&answer=' + answer)
  await assertTarget(page, s1, n, 'legacy')
  await shot('before')
  // S1 is visible. Update only S2 through the real session store, then reopen S1.
  python(
    "import asyncio,sys;from deeptutor.services.session import get_session_store;asyncio.run(get_session_store().add_message(sys.argv[1],role='user',content='QA-later'))",
    [s2]
  )
  const rows = await history()
  assert(rows.length === rank && rows[rank - 1].session_id === s1 && rows[0].session_id === s2)
  assert(rows.every(r => r.binding === binding))
  const draft = 'QA-draft-' + s1
  await editor(page).fill(draft)
  const toggle = button(page, /Conversation history|对话历史/)
  const link = s => page.locator('a[href*="conversation=' + s + '"]').first()
  await toggle.click()
  n = requests.length
  await link(s2).click()
  await assertTarget(page, s2, n, 'same-page')
  assert(!(await value(editor(page))).includes(draft))
  await shot('s2')
  if (!(await link(s1).isVisible())) await toggle.click()
  n = requests.length
  const [tab] = await Promise.all([
    ctx.waitForEvent('page', { timeout: 12000 }),
    link(s1).click({ modifiers: ['ControlOrMeta'] }),
  ])
  try {
    await assertTarget(tab, s1, n, 'new-tab')
    await shot('history-tab', tab)
  } finally {
    await tab.close()
  }
  n = requests.length
  await link(s1).click()
  await assertTarget(page, s1, n, 'history')
  await shot('restored')
  await until(async () => (await value(editor(page))) === draft, 'Draft not restored to S1')
  n = requests.length
  await page.reload()
  await assertTarget(page, s1, n, 'refresh')
  n = requests.length
  await page.goto(root + s1 + '&answer=999999999')
  await assertTarget(page, s1, n, 'invalid-answer')
  n = requests.length
  await page.goto(root + s2)
  await assertTarget(page, s2, n, 'explicit-desk')
  await page.goBack()
  await page
    .getByText('ANSWER-' + s1, { exact: true })
    .first()
    .waitFor()
  await shot('back')
  assert.equal(stamp(), 0)
  if (rank === 2) {
    // Apply real transport latency, then leave the page before a successful read can settle.
    const cdp = await ctx.newCDPSession(page)
    await cdp.send('Network.enable')
    await cdp.send('Network.emulateNetworkConditions', {
      offline: false,
      latency: 350,
      downloadThroughput: -1,
      uploadThroughput: -1,
    })
    try {
      await Promise.all([
        page.waitForRequest(r => new URL(r.url()).pathname === '/api/sessions/' + s1),
        page.goto(root + s1, { waitUntil: 'domcontentloaded' }),
      ])
      await page.goto(root + s2, { waitUntil: 'domcontentloaded' })
      await page
        .getByText('ANSWER-' + s2, { exact: true })
        .first()
        .waitFor({ timeout: 25000 })
      await sleep(700)
      assert(!(await page.locator('body').innerText()).includes('ANSWER-' + s1))
      await shot('late')
    } finally {
      await cdp.send('Network.emulateNetworkConditions', {
        offline: false,
        latency: 0,
        downloadThroughput: -1,
        uploadThroughput: -1,
      })
      await cdp.detach()
    }
  }
  if (rank === 2 && binding === 'study_library') {
    // A quota-bound real IndexedDB transaction must leave the unsaved draft in place.
    const cdp = await ctx.newCDPSession(page)
    const origin = new URL(page.url()).origin
    const typed = 'QA-unsaved-' + 'X'.repeat(2048)
    await page.goto(root + s1)
    await page
      .getByText('ANSWER-' + s1, { exact: true })
      .first()
      .waitFor()
    if (!(await link(s2).isVisible())) await toggle.click()
    await cdp.send('Storage.overrideQuotaForOrigin', { origin, quotaSize: 1 })
    try {
      await editor(page).fill(typed)
      await link(s2).click()
      await page.locator('[role=alert]:visible').first().waitFor()
      assert.equal(await value(editor(page)), typed)
      assert.equal(new URL(page.url()).searchParams.get('conversation'), s1)
      await shot('quota-refusal')
    } finally {
      await cdp.send('Storage.overrideQuotaForOrigin', { origin })
      await cdp.detach()
    }
  }
  const invalid = []
  for (const dest of [
    root,
    root + s1 + '&conversation=' + s2,
    root + 'missing',
    root.replace('dt_workspace=&', 'dt_workspace=unrelated&') + s1,
  ]) {
    await page.goto(dest)
    await page.locator('[role=alert]:visible').first().waitFor()
    assert(
      !(await page.locator('body').innerText()).includes('ANSWER-') && !(await editor(page).isVisible())
    )
    invalid.push({
      conversationCount: new URL(dest, x.origin).searchParams.getAll('conversation').length,
      workspace: dest.includes('unrelated'),
    })
  }
  const implicit = stamp()
  assert.equal(implicit, 0)
  let explicit = 0
  if (rank === 61) {
    await page.goto(root + s1)
    await page
      .getByText('ANSWER-' + s1, { exact: true })
      .first()
      .waitFor()
    if (binding === 'course') await toggle.click()
    await page.getByRole('button', { name: /^(New library conversation|新建本库对话)$/ }).click()
    await until(
      () =>
        new URL(page.url()).searchParams.get('conversation') &&
        new URL(page.url()).searchParams.get('conversation') !== s1,
      'New conversation not committed'
    )
    const next = new URL(page.url()).searchParams.get('conversation')
    assert(
      next !== s2 && (await history()).some(r => r.session_id === next && r.binding === 'study_library')
    )
    await editor(page).fill('QA new question')
    await shot('new-question')
    assert.equal(await value(editor(page)), 'QA new question')
    assert.equal(stamp(), 1)
    explicit = 1
  }
  assert(
    (await ctx.request.patch('/api/sessions/' + s1 + '/organization', { data: { archived: true } })).ok()
  )
  await page.goto(root + s1)
  await page.locator('[role=alert]:visible').first().waitFor()
  assert(!(await page.locator('body').innerText()).includes('ANSWER-'))
  assert((await ctx.request.delete('/api/courses/' + course)).ok())
  await page.goto(root + s2)
  await page.locator('[role=alert]:visible').first().waitFor()
  assert(!(await page.locator('body').innerText()).includes('ANSWER-'))
  await shot('rejected')
  assert.equal(stamp(), explicit)
  return {
    rank,
    binding,
    s1,
    s2,
    checks,
    invalid,
    created: implicit,
    explicit,
    automatic: started(x).length,
  }
}

function textFile(text) {
  return { name: 'lease.md', mimeType: 'text/markdown', buffer: Buffer.from(text) }
}
async function importExample(ctx, text, name = 'QA fixture', id = randomUUID()) {
  const res = await ctx.request.post('/api/courses/import', {
    multipart: { request_id: id, name, file: textFile(text) },
  })
  assert(res.ok(), 'Import ' + res.status())
  const { course, material } = await res.json()
  assert(course?.id && material?.id && material.version)
  return { course: course.id, material: material.id, version: material.version }
}
async function data(x) {
  const { ctx, page, shot, login, c } = x
  const line = 'Only the violet crew may open cabinet 719 when the latch is cold.'
  const id = randomUUID()
  const a = await importExample(ctx, line, 'QA first', id)
  assert.deepEqual(await importExample(ctx, line, 'QA first', id), a)
  assert((await get(ctx, '/api/courses')).courses.filter(v => v.id === a.course).length === 1)
  const twin = await importExample(ctx, line, 'QA twin')
  assert(a.version === twin.version && a.course !== twin.course)
  const uri = o => '/api/courses/' + o.course + '/materials/' + o.material
  const url = '/courses/' + a.course + '?material=' + a.material + '#materials'
  const switchAccount = async account => {
    // A repeated #materials navigation can leave the previous account's document in place.
    await page.goto('about:blank')
    await login(ctx, account)
    const navigation = await page.goto(url, { waitUntil: 'networkidle' })
    assert(navigation?.request().isNavigationRequest(), 'Account switch did not load a new document')
  }
  const payload = (o, word = 'violet', text = line) => {
    const start = Array.from(text.slice(0, text.indexOf(word))).length
    return {
      run_id: 'lease',
      request_id: randomUUID(),
      rev: 1,
      locale: 'en',
      op: 'prepare',
      change: 'cloze',
      rule: null,
      origin: {
        kind: 'page',
        course_id: o.course,
        material_id: o.material,
        version: o.version,
        page: 1,
        start,
        end: start + Array.from(word).length,
        quote_digest: c.hash(word),
      },
    }
  }
  const call = async (req, allowed = [200]) => {
    const res = await ctx.request.post(preview, { data: req })
    assert(allowed.includes(res.status()), 'Preview HTTP ' + res.status() + ' expected ' + allowed)
    const d = await res.json()
    if (!res.ok()) assert(!JSON.stringify(d).includes('violet'), 'Stale text in refusal')
    return d
  }
  await page.goto(url)
  await page
    .getByText(/lease\.md/)
    .first()
    .waitFor()
  await shot('before')
  const before = await inventory(x)
  const req = payload(a),
    pre = await call(req)
  assert(!pre.comparison && pre.state === 'await_prediction')
  const reveal = { ...req, rev: 2, op: 'reveal', request_id: randomUUID(), binding_ref: pre.binding_ref }
  assert.equal((await call(reveal)).comparison.original, 'violet')
  await call({ ...reveal, origin: payload(twin).origin }, [409])
  assert.deepEqual(await inventory(x), before)
  const denied = []
  const otherScope = await ctx.request.post(preview + '?dt_workspace=qa-absent', { data: reveal })
  assert([403, 404, 409].includes(otherScope.status()), 'Wrong workspace accepted previous binding')
  for (const account of ['b', 'c']) {
    await switchAccount(account)
    await call(reveal, [403, 404])
    const original = await ctx.request.get(uri(a) + '/pages/1')
    assert([403, 404].includes(original.status()))
    await page
      .getByRole('heading', { name: /^(Course not found|Could not load this course|未找到课程|无法加载这门课程)$/ })
      .waitFor()
    assert(!/violet|cabinet 719|QA first|lease\.md/i.test(await page.locator('body').innerText()))
    await shot('denied-' + account)
    denied.push(account)
  }
  await switchAccount('a')
  assert.equal((await call(reveal)).comparison.original, 'violet')
  const changed = line.replace('violet', 'silver').replace('719', '811')
  const replaced = await ctx.request.put(uri(a) + '/original?expected_version=' + a.version, {
    multipart: { file: textFile(changed) },
  })
  assert(replaced.ok())
  const current = { ...a, version: c.hash(changed) }
  await until(
    async () => {
      const res = await ctx.request.get(uri(a) + '/pages/1')
      if (!res.ok()) return false
      const d = await res.json()
      return d.version === current.version && d.page.text.includes('811')
    },
    'Replacement never became readable',
    30000
  )
  await call(reveal, [409])
  const b = payload(current, 'silver', changed)
  const fresh = await call(b)
  const rev = { ...b, op: 'reveal', rev: 2, binding_ref: fresh.binding_ref, request_id: randomUUID() }
  assert.equal((await call(rev)).comparison.original, 'silver')
  await page.reload({ waitUntil: 'networkidle' })
  await page
    .getByText(/lease\.md/)
    .first()
    .waitFor()
  await shot('new-version')
  assert((await ctx.request.delete(uri(a))).ok())
  await call(rev, [403, 404, 409])
  await page.reload({ waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'QA first', exact: true }).first().waitFor()
  assert(!/violet|silver/.test(await page.locator('body').innerText()))
  await shot('withdrawn')
  return { before, denied, version: a.version, newVersion: current.version, retryId: id, twin: twin.course }
}

const LAB = 'run_reasoning_lab'
const LOOKUP = 'course_lookup'
function call(name, args) {
  return { id: 'qa-' + randomUUID(), type: 'function', function: { name, arguments: JSON.stringify(args) } }
}
async function provider(x, mode, fn) {
  const source = await importExample(
    x.ctx,
    'Only the violet crew may enter the north observatory after sunset.'
  )
  const log = [],
    faults = []
  const delays = new Set()
  let ended = false
  function waitForReply(res, ms) {
    return new Promise(resolve => {
      function finish(ready) {
        clearTimeout(timer)
        delays.delete(cancel)
        res.off('close', cancel)
        resolve(ready)
      }
      const cancel = () => finish(false)
      const timer = setTimeout(() => finish(true), ms)
      delays.add(cancel)
      // IncomingMessage closes on a normally consumed body too. The response
      // stays open until the client disconnects or we send the delayed reply.
      res.once('close', cancel)
    })
  }
  let probe = true,
    span,
    turn = 0,
    stage = 0
  const server = http.createServer(async (req, res) => {
    try {
      assert(req.method === 'POST' && req.url === '/v1/chat/completions')
      const parts = []
      for await (const part of req) parts.push(part)
      if (ended || res.destroyed) return
      const body = JSON.parse(Buffer.concat(parts).toString())
      const tools = body.tools?.map(t => t.function.name) ?? []
      let content = 'OK',
        calls = []
      const entry = { at: now(), tools, probe }
      log.push(entry)
      // The session title streams separately and must not advance the scripted tool turn.
      const titleRequest =
        !tools.length &&
        body.messages?.some(
          m =>
            m.role === 'system' &&
            typeof m.content === 'string' &&
            /^(You generate a concise, descriptive title for a conversation|你需要为一段对话生成一个简洁的标题)/.test(
              m.content
            )
        )
      if (!probe && titleRequest) {
        entry.title = true
        content = 'Review the course exercise'
      } else if (!probe && (tools.length || body.stream)) {
        // Count model steps within the actual browser turn, excluding streamed titles.
        const submitted = started(x).length
        if (turn !== submitted) {
          turn = submitted
          stage = 0
        }
        entry.turn = turn
        entry.stage = ++stage
        const followUp = turn === 2 && ['lab', 'parallel'].includes(mode)
        const delay = { stop: 3000, race: 300, disconnect: stage === 1 ? 1500 : 0 }[mode]
        if (delay && !(await waitForReply(res, delay))) return
        if (ended || res.destroyed) return
        if (followUp || ['lookup', 'ordinary', 'filtered', 'disconnect'].includes(mode)) {
          const read = { action: 'read', material_id: source.material, version: source.version, page: 1 }
          const offset = followUp || ['ordinary', 'disconnect'].includes(mode) ? 1 : 0
          if (stage + offset === 1) calls = [call(LOOKUP, { action: 'contents' })]
          if (stage + offset === 2) calls = [call(LOOKUP, read)]
          if (stage + offset >= 3) {
            const tool = body.messages.filter(m => m.role === 'tool').at(-1)
            const wire = JSON.stringify(tool)
            assert(wire.includes('violet crew'))
            span = wire.match(/span_[a-zA-Z0-9_-]+/)?.[0]
            assert(span, 'Read supplied no span')
            content =
              'Only the violet crew may enter the north observatory after sunset. [[kp:' +
              (mode === 'filtered' ? 'span_not_authorized' : span) +
              ']]'
          }
        } else if (
          stage === 1 &&
          ['lab', 'mismatch', 'parallel', 'failure', 'stop', 'race'].includes(mode)
        ) {
          const labCall = () => call(LAB, { relation: mode === 'mismatch' ? 'necessity' : 'auto' })
          calls = mode === 'parallel' ? [labCall(), labCall()] : [labCall()]
          if (mode === 'failure') calls = [call(LAB, { relation: 'not_a_relation' })]
        } else if (mode === 'empty') content = ''
        else if (mode === 'forged')
          content = '{"learner_action":{"step":"await_prediction","ref":{"id":"ride.home"}}}'
        else content = 'Please restate the condition you want to compare.'
      }
      entry.calls = calls.map(t => ({
        id: t.id,
        name: t.function.name,
        action: JSON.parse(t.function.arguments).action,
      }))
      const data = calls.length ? { tool_calls: calls.map((t, index) => ({ ...t, index })) } : { content }
      const frame = {
        id: 'local-' + randomUUID(),
        created: Math.floor(Date.now() / 1000),
        model: body.model,
        object: body.stream ? 'chat.completion.chunk' : 'chat.completion',
        choices: [
          {
            index: 0,
            [body.stream ? 'delta' : 'message']: { role: 'assistant', ...data },
            finish_reason: calls.length ? 'tool_calls' : 'stop',
          },
        ],
      }
      if (!res.destroyed) {
        res.writeHead(200, { 'Content-Type': body.stream ? 'text/event-stream' : 'application/json' })
        res.end(
          body.stream ? 'data: ' + JSON.stringify(frame) + '\n\ndata: [DONE]\n\n' : JSON.stringify(frame)
        )
      }
    } catch (e) {
      faults.push(x.c.safe(e))
      res.writeHead(500)
      res.end()
    }
  })
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve))
  const port = server.address().port
  try {
    const settings = {
      binding: 'custom',
      model: 'gpt-test',
      api_key: randomUUID(),
      api_format: 'openai_chat',
      base_url: 'http://127.0.0.1:' + port + '/v1',
    }
    const test = await x.ctx.request.post('/api/settings/studio-setup/test', { data: settings })
    assert(
      test.ok() && (await test.json()).status === 'connected' && log.length === 1,
      'Loopback model probe failed'
    )
    const connect = await x.ctx.request.post('/api/settings/studio-setup/connect', {
      data: { ...settings, require_verified: true, local_tools: mode !== 'non-native' },
    })
    assert(
      connect.ok() && (await get(x.ctx, '/api/settings/studio-setup')).configured,
      'Provider not saved'
    )
    assert.equal(log.length, 1, 'Implicit send during setup')
    probe = false
    const result = await fn(source, log, () => span)
    assert.deepEqual(faults, [])
    return { ...result, provider: structuredClone(log) }
  } finally {
    ended = true
    for (const cancel of delays) cancel()
    x.c.save(path.relative(x.c.out, x.dir) + '/provider.json', { mode, log, faults })
    const closed = new Promise(resolve => server.close(resolve))
    server.closeAllConnections()
    await closed
    await x.c.released(port)
  }
}
// Close the live native socket without replacing the browser transport or injecting frames.
async function disconnectTurn(x, command) {
  const socket = x.sockets[command.connection - 1]
  assert(!socket.isClosed() && new URL(socket.url()).pathname === '/ws')
  const cdp = await x.ctx.newCDPSession(x.page)
  try {
    const { result } = await cdp.send('Runtime.evaluate', { expression: 'WebSocket.prototype' })
    const { objects } = await cdp.send('Runtime.queryObjects', { prototypeObjectId: result.objectId })
    const closed = await cdp.send('Runtime.callFunctionOn', {
      objectId: objects.objectId,
      arguments: [{ value: socket.url() }],
      functionDeclaration: `function (url) {
        const matches = this.filter(ws => ws.url === url && ws.readyState === WebSocket.OPEN)
        if (matches.length === 1) matches[0].close(4000, 'QA connection test')
        return matches.length
      }`,
    })
    assert.equal(closed.result.value, 1, 'Expected a single live turn socket')
    await until(() => socket.isClosed(), 'Turn socket did not close')
  } finally {
    await cdp.detach()
  }
}
async function checkFiltered(page) {
  await page.getByText(/could not tie the answer|could not be checked/i).first().waitFor()
  const body = page.locator('body')
  const leaked = /span_not_authorized|violet crew/i
  assert(
    !leaked.test(await body.innerText()) && !leaked.test(await body.ariaSnapshot()),
    'Refused citation visible'
  )
  const source = /Open .* at (Page|block) \d+|打开.*第.*[页段]|lease\.md|span_not_authorized/i
  for (const role of ['button', 'link']) assert.equal(await page.getByRole(role, { name: source }).count(), 0)
  const links = page.locator('a[href*="span_not_authorized"],a[href*="/studio/study?"][href*="material="]')
  assert.equal(await links.count(), 0)
}
async function agent(x, mode, card = cards[0]) {
  return provider(x, mode, async (source, log, span) => {
    const { page, ctx, shot, sent, events, previews } = x
    await page.goto('/chat?scope=course%3A' + source.course + '&course=' + source.course + '&from=studio')
    await editor(page).waitFor()
    await shot('before')
    const usesLab = ['lab', 'parallel', 'mismatch', 'failure', 'stop', 'race'].includes(mode)
    if (['no-lookup', 'no-permission', 'off', 'non-native'].includes(mode)) {
      // The UI cannot request a reduced server tool list. Exercise the public WS contract
      // with an explicit lab AND a restrictive ceiling. Never use this path for a UI pass.
      const command = {
        type: 'start_turn',
        protocol_version: '2.0',
        client_submission_id: randomUUID(),
        content: 'Which entry condition applies?',
        course_id: source.course,
        capability: 'chat',
        course_lab: {
          origin: { id: card.id, rev: 1, kind: 'pack' },
          change: card.change,
          rule: null,
          locale: 'en',
        },
        allowed_builtin_tools: mode === 'no-lookup' ? [LAB] : mode === 'no-permission' ? [] : [LOOKUP, LAB],
      }
      await shot('restricted')
      await page.evaluate(
        command =>
          new Promise((resolve, reject) => {
            const ws = new WebSocket('ws://' + location.host + '/ws')
            const deadline = setTimeout(() => {
              ws.close()
              reject(Error('Restricted turn timeout'))
            }, 35000)
            ws.onopen = () => ws.send(JSON.stringify(command))
            ws.onmessage = e => {
              if (['done', 'protocol_error'].includes(JSON.parse(e.data).type)) {
                clearTimeout(deadline)
                ws.close()
                resolve()
              }
            }
            ws.onerror = () => {
              clearTimeout(deadline)
              reject(Error('WebSocket failed'))
            }
          }),
        command
      )
      const terminal = await until(() => events.find(e => e.type === 'done'), 'No restricted terminal')
      assert(
        log.some(l => !l.probe) &&
          log.every(r => !r.tools.includes(LAB)) &&
          !events.some(e => e.metadata?.learner_action?.ref) &&
          !previews.length,
        'Tool ceiling violated'
      )
      if (mode === 'no-permission') assert(log.every(r => !r.tools.length))
      await shot('restored')
      return {
        mode,
        turn: terminal.turn_id,
        session: terminal.session_id,
        status: terminal.metadata.status,
      }
    }
    if (usesLab) {
      const trigger = button(
        page,
        /让助手检验|Test with (?:the )?assistant|Check with (?:the )?assistant|Ask .*check|experiment|推理实验/i
      )
      if (await trigger.isVisible()) await trigger.click()
      await button(page, card.title).click()
      if (await trigger.isVisible()) await trigger.click()
    }
    assert(!started(x).length && log.length === 1, 'Sent without confirmation')
    await editor(page).fill(
      usesLab ? 'Check the selected case.' : 'Who may enter the north observatory after sunset?'
    )
    await shot('confirm')
    await button(page, /^(Send|Send message|发送|发送消息)$/i).click()
    await until(() => started(x).length, 'No real start_turn')
    const command = started(x)[0]
    if (usesLab) assert.equal(command.course_lab?.origin?.id, card.id)
    else assert(!('course_lab' in command))
    await until(() => log.some(r => !r.probe && !r.title), 'No real provider request', 30000)
    if (['stop', 'race'].includes(mode)) {
      const stop = button(page, /stop|停止/i)
      await stop.click()
      await until(() => sent.some(e => e.type === 'cancel_turn'), 'Stop produced no cancellation')
      await shot('stopping')
    }
    if (mode === 'disconnect') {
      await until(() => events.some(e => e.turn_id && e.seq > 0), 'No live turn to disconnect')
      assert(!events.some(e => e.type === 'done'), 'Turn already completed before disconnect')
      await disconnectTurn(x, command)
      await shot('disconnected')
    }
    const terminal = await until(
      () => events.find(e => e.type === 'done' && e.turn_id),
      'No authoritative terminal',
      60000
    )
    const successful = mode === 'lab' || mode === 'parallel'
    const expand = page.getByRole('button', { name: /^(Expand activity|展开活动)$/ })
    if (successful || (await expand.isVisible())) {
      await expand.click()
      const back = page.getByRole('button', { name: /^(Back to conversation|返回对话)$/ })
      await back.waitFor()
      await shot('expanded')
      // The activity drawer overlays the composer and intercepts the follow-up Send click.
      await back.click()
      await back.waitFor({ state: 'hidden' })
    }
    const turn = events.filter(e => e.turn_id === terminal.turn_id)
    const result = turn.find(e => e.type === 'result')
    const active = result?.metadata?.learner_action
    const tools = turn.filter(e => e.type === 'tool_result')
    const status = terminal.metadata.status
    if (successful) {
      assert.equal(status, 'completed')
      assert(result.seq < terminal.seq && result.at <= terminal.at && active?.step === 'await_prediction')
      assert(!result.metadata.metadata?.learner_action)
      assert.deepEqual(active.ref, {
        origin: command.course_lab.origin,
        change: command.course_lab.change,
        rule: command.course_lab.rule,
      })
      assert(!/expect|comparison|derived|first_diff/.test(JSON.stringify([active, tools])))
      const actual = tools.filter(e => e.metadata.tool_metadata?.state === 'await_prediction')
      assert.equal(actual.length, 1)
      const native = log.find(l => l.calls?.some(t => t.name === LAB))
      assert(native.tools.includes(LOOKUP) && native.tools.includes(LAB))
      if (mode === 'parallel') {
        assert.equal(native.calls.filter(t => t.name === LAB).length, 2)
        assert.equal(tools.length, 2)
        assert(tools.some(t => /duplicate/i.test(t.content)), 'Duplicate lab call not rejected')
      }
      assert(
        native.calls.some(t =>
          turn.some(e => e.type === 'tool_call' && JSON.stringify(e.metadata).includes(t.id))
        )
      )
      const prepared = await until(
        () => previews.find(p => p.body?.state === 'await_prediction' && p.at >= terminal.at),
        'No new prepare after done'
      )
      assert.equal(prepared.request.origin.id, card.id)
      const predict = page.locator('button[aria-keyshortcuts="2"]:visible').first()
      await predict.click()
      const reveal = await nextReceipt(x, 'reveal', () => button(page, /^Reveal$|^揭晓$/).click())
      assert.deepEqual(reveal.comparison.after, card.answer)
      const cli = JSON.parse(
        x.c.check(x.c.bin, ['-B', '-S', '-m', 'deeptutor.packs', 'check', '--json'], x.vars)
      )
      const checked = cli.results.find(r => r.id === card.id)
      assert(checked.ok)
      assert.deepEqual([checked.before, checked.after], [reveal.comparison.before, reveal.comparison.after])
      await shot('predicted')
      const change = [
        /One hour each way|各骑一小时/,
        /Switch the given|切换已知/,
        /Entered without|未佩证/,
      ][cards.indexOf(card)]
      const revised = await nextReceipt(x, 'prepare', () => button(page, change).click())
      assert.notEqual(revised.change, card.change)
      await button(page, /Ask about this step|带这一步|用这一步/).click()
      await until(async () => (await value(editor(page))).trim(), 'Follow-up draft not mounted')
      assert.equal(started(x).length, 1)
      await shot('draft')
      await button(page, /^(Send|Send message|发送|发送消息)$/i).click()
      const follow = await until(() => started(x)[1], 'No follow-up')
      assert(!('course_lab' in follow) && follow.session_id === terminal.session_id)
      const followDone = await until(
        () =>
          events.find(
            e => e.type === 'done' && e.turn_id !== terminal.turn_id && e.session_id === terminal.session_id
          ),
        'Follow-up did not complete',
        30000
      )
      assert.equal(followDone.metadata.status, 'completed', 'Follow-up failed')
      assert(log.some(r => r.turn === 2 && r.calls?.some(t => t.action === 'read')))
      assert.equal(started(x).length, 2)
      assert(await predict.isVisible(), 'Conversation displaced the experiment')
    } else if (['stop', 'race'].includes(mode)) {
      const cancel = sent.find(e => e.type === 'cancel_turn')
      const ack = await until(
        () => events.find(e => e.type === 'command_ack' && e.command_id === cancel.command_id),
        'No ACK'
      )
      assert(ack.turn_id === terminal.turn_id && ['cancelled', 'canceled', 'completed'].includes(status))
      if (status !== 'completed') assert(!active && !previews.length)
      if (mode === 'stop') {
        assert(ack.accepted && cancel.turn_id === terminal.turn_id && cancel.at < terminal.at)
        assert(status === 'cancelled' && tools.length === 0)
      }
    } else if (['lookup', 'ordinary'].includes(mode)) {
      const calls = log.flatMap(r => r.calls)
      assert.deepEqual(
        calls.map(t => t.action),
        mode === 'lookup' ? ['contents', 'read'] : ['read']
      )
      assert(status === 'completed' && span() && tools.length >= calls.length)
      const citations = result.metadata.metadata.course_citations
      assert(
        JSON.stringify(citations).includes(span()) && JSON.stringify(citations).includes(source.version)
      )
      const link = button(page, /Open .* (Page|block)|打开.*第.*[页段]|lease\.md/i)
      await link.click()
      const dialog = page.getByRole('dialog').last()
      await dialog
        .getByText(/violet crew/)
        .first()
        .waitFor()
      await shot('source')
      await page.keyboard.press('Escape')
      assert(await link.evaluate(node => node === document.activeElement))
    } else {
      assert(!active && !previews.length, 'Untrusted action mounted')
      if (mode === 'filtered') {
        const verdict = result.metadata.metadata.course_citations
        // The rejected id belongs in the audit trail. No citation was authorized in this answer.
        assert(span() && verdict.unknown.includes('span_not_authorized'))
        assert.deepEqual(verdict.citations, [])
        assert.deepEqual(verdict.cited, [])
        assert(!JSON.stringify(verdict.answer_segments).includes('span_not_authorized'))
        await checkFiltered(page)
        await shot('filtered')
      }
      if (mode === 'mismatch') assert(tools.some(t => t.metadata.tool_metadata?.state === 'needs_binding'))
      if (['off', 'non-native'].includes(mode)) assert(log.every(r => !r.tools.includes(LAB)))
    }
    assert.equal(new Set(turn.filter(e => e.type === 'done').map(e => e.seq)).size, 1)
    if (mode === 'disconnect') {
      assert(status === 'completed' && started(x).length === 1 && terminal.connection !== command.connection)
      assert(turn.some(e => e.connection === command.connection && e.seq > 0), 'Wrong turn resumed')
      assert(
        sent.some(
          e =>
            e.connection === terminal.connection &&
            e.at < terminal.at &&
            ['resume_from', 'subscribe_turn', 'subscribe_session'].includes(e.type) &&
            (e.turn_id === terminal.turn_id || e.session_id === terminal.session_id)
        ),
        'No resume request after disconnect'
      )
    }
    const count = started(x).length
    const stored = await get(ctx, '/api/sessions/' + terminal.session_id)
    assert(stored.session_id === terminal.session_id && stored.messages.length > 0)
    await page.reload()
    await page.locator('main').waitFor()
    await sleep(500)
    assert.equal(started(x).length, count)
    if (mode === 'filtered') await checkFiltered(page)
    await shot('reopened')
    return {
      mode,
      status,
      turn: terminal.turn_id,
      session: terminal.session_id,
      seq: terminal.seq,
      action: active?.step,
      toolResults: tools.length,
      span: span(),
      count,
    }
  })
}
export const agentModes = [
  'no-lookup',
  'no-permission',
  'lookup',
  'ordinary',
  'non-native',
  'off',
  'parallel',
  'mismatch',
  'forged',
  'filtered',
  'empty',
  'failure',
  'stop',
  'race',
  'disconnect',
]
export async function runLive(c) {
  const { chromium } = await import('@playwright/test')
  c.report.scenarios = []
  const scenario = (label, fn, opts) => execute(c, chromium, label, fn, opts)
  if (c.base === c.sha) return runVisual(c, scenario)
  corpus(c)
  await scenario('home/command', home)
  await scenario('interaction/picker', pickerIsolation)
  for (const card of cards) {
    await scenario('cards/' + card.id, x => measureCard(x, card))
    await scenario('interaction/' + card.id, x => interaction(x, card))
  }
  for (const binding of ['course', 'study_library'])
    for (const rank of [2, 61, 201]) {
      await scenario('resume/' + binding + '-' + rank, x => resume(x, binding, rank))
    }
  await scenario('data/isolation', data, { accounts: true })
  for (const card of cards) await scenario('agent/' + card.id, x => agent(x, 'lab', card))
  for (const mode of agentModes)
    await scenario('agent/' + mode, x => agent(x, mode), { enabled: mode !== 'off' })
  await runBlind(c, scenario)
  await runVisual(c, scenario)
}
