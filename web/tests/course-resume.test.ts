import assert from 'node:assert/strict'
import { afterEach, beforeEach, test } from 'node:test'
import { DraftFlushError, requestedConversation, resolveCourseConversation, deskMember, readDeskHistory, verifyCourseSession } from '../lib/course-resume'
import { updateRecoveryPrincipal } from '../lib/recovery-principal'
import { getSession } from '../lib/session-api'

const originalFetch = globalThis.fetch
const location = new URL('http://localhost/courses/C?dt_workspace=W#materials')
const row = { session_id: 'S1', binding: 'course' }
const detail = { session_id: 'S1', preferences: { course_id: 'C', session_kind: 'chat' } }
const historyOf = (...conversations: object[]) => ({ library_id: 'course:C', conversations })
const calls: string[] = []
let history: object
let session: object
const resume = (id = 'S1', controller = new AbortController()) =>
  resolveCourseConversation('C', 'W', new URLSearchParams('conversation=' + id + '&answer=5&dt_workspace=W'), controller.signal)

async function open(id = 'S1', controller = new AbortController()) {
  const target = await resume(id, controller)
  const library = 'course:C'
  const history = await readDeskHistory(library, 'W', controller.signal, async signal =>
    (await fetch('/api/study-libraries/course%3AC/conversations?dt_workspace=W', { signal })).json())
  const row = deskMember(history, library, 'W', id)
  if (!row) throw new Error('Unavailable')
  verifyCourseSession(await getSession(id, controller.signal), id, { library, workspace: 'W', binding: row.binding })
  return { ...target, binding: row.binding }
}

beforeEach(() => {
  calls.length = 0
  history = historyOf(row)
  session = detail
  Object.defineProperty(globalThis, 'window', { configurable: true, value: Object.assign(new EventTarget(), { location }) })
  globalThis.fetch = async (input, options) => {
    assert.equal(options?.method ?? 'GET', 'GET')
    calls.push(String(input))
    return Response.json(String(input).includes('/conversations') ? history : session)
  }
})
afterEach(() => {
  globalThis.fetch = originalFetch
  Reflect.deleteProperty(globalThis, 'window')
})

test('only absence allows ordinary navigation', async () => {
  assert.equal(requestedConversation(new URLSearchParams()), null)
  for (const id of ['', ' ', 'S1&conversation=S1', 'S1&conversation=S2', 'bad%2Fid', '..', 'S1&workspace=other']) {
    await assert.rejects(resume(id))
  }
  assert.deepEqual(calls, [])
})

for (const binding of ['course', 'study_library']) {
  for (const position of [61, 201]) {
    test(`${binding} still opens the selected S1 after S2 moves ahead and S1 is #${position}`, async () => {
      const newer = Array.from({ length: position - 1 }, (_, i) => ({ session_id: 'S' + (i + 2), binding }))
      history = historyOf(...newer, { ...row, binding })
      session = binding === 'course' ? detail : { session_id: 'S1', preferences: { study_library_id: 'course:C' } }
      const selected = await open()
      assert.equal(selected.binding, binding)
      assert.deepEqual(calls, ['/api/study-libraries/course%3AC/conversations?dt_workspace=W', '/api/sessions/S1?dt_workspace=W'])
      const target = new URL(selected.href, location.origin)
      assert.equal(target.searchParams.get('answer'), '5')
      assert.equal(target.searchParams.get('dt_workspace'), 'W')
      assert.equal(target.pathname, '/study-desk/course%3AC')
      assert.equal(target.searchParams.get('conversation'), 'S1')
      assert.equal(target.searchParams.get('view'), 'desk')
      assert.equal(target.searchParams.get('return'), '/courses/C?dt_workspace=W#materials')
    })
  }
}

test('missing, unauthorized, conflicting and archived targets never infer a session', async () => {
  for (history of [historyOf({ ...row, session_id: 'S2' }), historyOf(row, row), { ...historyOf(row), library_id: 'course:D' }]) {
    await assert.rejects(open())
  }
  assert.equal(calls.some(url => url.includes('/sessions/')), false)
  history = historyOf(row)
  for (session of [
    { ...detail, session_id: 'S2' }, { ...detail, content_workspace_id: 'other' },
    ...[{ archived: true }, { workspace_id: 'other' }, { course_id: 'D' }, { study_library_id: 'course:C' },
      { session_kind: 'selection_tutor' }].map(change => ({ ...detail, preferences: { ...detail.preferences, ...change } })),
  ]) await assert.rejects(open())
  globalThis.fetch = async () => new Response('', { status: 403 })
  await assert.rejects(open())
})

test('S1 cancellation cannot cancel S2 or accept a late result from a shared history read', async () => {
  const controller = new AbortController()
  const first = open('S1', controller)
  const second = open('S2')
  history = historyOf(row, { ...row, session_id: 'S2' })
  session = { ...detail, session_id: 'S2' }
  const read = globalThis.fetch
  let started!: () => void
  const historyRead = new Promise<void>(resolve => { started = resolve })
  globalThis.fetch = async (url, options) => {
    started()
    return read(url, options)
  }
  await historyRead
  controller.abort()
  await assert.rejects(first, { name: 'AbortError' })
  assert.equal((await second).sessionId, 'S2')
  assert.equal(calls.filter(url => url.includes('/conversations')).length, 1)
  assert.equal(calls.some(url => url.includes('/sessions/S1')), false)
})

test('an account change during draft handoff invalidates the whole decision', async () => {
  const target = resume()
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: 'other' })
  await assert.rejects(target, { name: 'AbortError' })
  assert.deepEqual(calls, [])
})

test('a hung history expires and the same target can make a new read', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const read = () => readDeskHistory('course:C', 'W', new AbortController().signal, async () => ({ library_id: 'course:C', conversations: [] }))
  const hung = readDeskHistory('course:C', 'W', new AbortController().signal, () => new Promise<never>(() => {}))
  const rejected = assert.rejects(hung, { name: 'TimeoutError' })
  t.mock.timers.tick(15000)
  await rejected
  assert.deepEqual(await read(), historyOf())
})

test('failed draft flush stops before the first network read', async () => {
  window.addEventListener('deeptutor:before-workspace-switch', event => {
    (event as CustomEvent<Promise<void>[]>).detail.push(Promise.reject(new Error('draft unavailable')))
  })
  await assert.rejects(resume(), DraftFlushError)
  assert.deepEqual(calls, [])
})
