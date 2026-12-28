import { createHash } from 'node:crypto'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WorkbenchEntry } from '@/features/learner-studio/reasoning/WorkbenchEntry'
import LocalWorkbench from '@/features/learner-studio/reasoning/LocalWorkbench'
import { SplitLearnerWorkbench } from '@/features/learner-studio/reasoning/SplitLearnerWorkbench'
import { codePointRange, previewLab, quoteDigest, utf16Range } from '@/lib/reasoning-labs-api'

const f = vi.hoisted(() => ({ list: vi.fn(), page: vi.fn(), replace: vi.fn(), save: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ i18n: { language: 'en' } }) }))
vi.mock('next/navigation', () => ({ useRouter: () => ({ replace: f.replace }) }))
vi.mock('@/lib/course-materials-api', () => ({ listMaterialPages: f.list, getMaterialPage: f.page }))
vi.mock('@/lib/workspace-drafts', () => ({ saveWorkspaceDraft: f.save }))

type Request = Parameters<typeof previewLab>[0]
const ref = 'b'.repeat(64)
const page = { kind: 'page' as const, materialId: 'M', courseId: 'C', version: 'a'.repeat(64), page: 2 }
const pack = (id: string) => ({ kind: 'pack' as const, id, rev: 1 })
const rows = [
  { badge: false, entered: false, necessary: true, converse: true, iff: true },
  { badge: false, entered: true, necessary: false, converse: true, iff: false },
  { badge: true, entered: false, necessary: true, converse: false, iff: false },
  { badge: true, entered: true, necessary: true, converse: true, iff: true },
]

function response(q: Request) {
  const { request_id, run_id, rev, origin, change, rule, op } = q
  const reveal = op === 'reveal'
  const base = { schema: 'lab-artifact.v1', request_id, run_id, rev, origin, change, mode: 'teaching',
    binding_ref: ref, rule_ref: rule, prompt: 'Predict the result',
    state: reveal ? 'await_acceptance' : 'await_prediction',
    allowed: reveal ? ['revise', 'undo', 'dismiss'] : ['predict', 'reveal', 'dismiss'] }
  const comparison = (data: object) => reveal ? { comparison: { first_diff: null, oracle: 'test.v1', ...data } } : {}
  if (origin.kind === 'page') return {
    ...base, profile: null, response: { kind: 'self_check' },
    view: { kind: 'cloze', page: 2, page_kind: 'slide', left: '🌱 ', right: ' members may vote.' },
    ...(reveal ? { comparison: { original: 'Only', source_verified: true } } : {}),
  }
  if (origin.id === 'books.blue') return {
    ...base, profile: 'cond_prob.grid.v1', response: { kind: 'rational' },
    view: { kind: 'grid', total: 100, starred: 10, both: 8, blueBefore: 10, blueAfter: 40 },
    ...comparison({ before: ['4/5', '4/5'], after: ['4/5', '1/5'],
      derived: { cells_before: [8, 2, 2, 88], cells_after: [8, 32, 2, 58], numerator: 8, denominator: 40 } }),
  }
  if (origin.id === 'logic.badge') return {
    ...base, profile: 'logic.necessity.v1', response: { kind: 'boolean' },
    view: { kind: 'logic', event: 'entered', required: 'wore a badge', ...(
      change === 'stay_out' ? { badge: true, entered: false } : { badge: false, entered: true }) },
    ...comparison({ before: [true, true], after: [false, true], derived: { rows } }),
  }
  return {
    ...base, profile: 'trip.home.v1', response: { kind: 'rational', unit: 'km/h' },
    view: { kind: 'trip', outKmh: 30, backKmh: 10, outHours: 1 },
    ...comparison({ before: ['20', '20'], after: rule === 'total_rate' ? ['15', '15'] : ['20', '15'],
      derived: { hours: ['1', '3'], km: ['30', '30'], total_km: '60', total_h: '4' } }),
  }
}
const calls: Request[] = []
const send = vi.fn<(q: Request) => Promise<Response>>()
const button = (name: string) => screen.findByRole('button', { name })
const click = async (name: string) => fireEvent.click(await button(name))
beforeEach(() => {
  calls.length = 0
  send.mockReset().mockImplementation(async q => Response.json(response(q)))
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    expect(url.split('?')[0]).toBe('/api/reasoning-labs/preview')
    expect(init).toMatchObject({ method: 'POST', mode: 'same-origin', cache: 'no-store' })
    const q = JSON.parse(String(init.body))
    calls.push(q)
    return send(q)
  }))
})
afterEach(() => vi.unstubAllGlobals())

it('keeps predictions local, reveals authoritative rates, rebinds a changed rule and supports undo', async () => {
  render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
  await screen.findByRole('slider')
  expect(screen.queryByText('15')).toBeNull()
  expect(document.body.innerHTML).not.toContain('60 km')
  expect(calls).toHaveLength(1)
  const lower = await button('Lower')
  fireEvent.keyDown(lower, { key: '1' })
  expect(lower).toHaveAttribute('aria-pressed', 'true')
  await click('Reveal')
  expect(await screen.findByText('15')).toBeVisible()
  expect(screen.getByText('20')).toBeVisible()
  expect(screen.getByText('60 km ÷ 4 h')).toBeVisible()
  expect(calls[1]).toMatchObject({ binding_ref: ref, op: 'reveal', rev: 2, run_id: calls[0].run_id })
  expect(calls[1]).not.toHaveProperty('answer')
  await click('Total distance ÷ total time')
  await waitFor(() => expect(screen.getAllByText('15')).toHaveLength(2))
  expect(calls.slice(-2).map(q => [q.op, q.rule])).toEqual([['prepare', 'total_rate'], ['reveal', 'total_rate']])
  await click('Undo')
  await screen.findByText('20')
  await click('None of these')
  await waitFor(() => expect(calls.at(-1)).toMatchObject({ rule: null, rev: 8 }))
  expect(new Set(calls.map(q => q.request_id)).size).toBe(calls.length)
})

it('keeps keyboard focus on the revealed decision and returns once on Escape', async () => {
  const user = userEvent.setup()
  const close = vi.fn()
  const back = vi.spyOn(window.history, 'back').mockImplementation(() => {})
  const view = render(<WorkbenchEntry target={pack('ride.home')} onClose={close} />)
  await user.click(await button('Lower'))
  const reveal = await button('Reveal')
  reveal.focus()
  await user.keyboard('{Enter}')
  expect(await screen.findByRole('heading', { name: 'Rerun with a rule' })).toHaveFocus()
  await user.tab()
  expect(await button('Mean of speeds')).toHaveFocus()
  await user.keyboard('{Escape}')
  expect(back).toHaveBeenCalledTimes(1)
  fireEvent(window, new PopStateEvent('popstate'))
  expect(close).toHaveBeenCalledTimes(1)
  view.unmount()
})

describe('experiment picker', () => {
  beforeEach(() => {
    // jsdom exposes the open attribute but does not implement dialog methods.
    const proto = HTMLDialogElement.prototype
    if (typeof proto.showModal === 'function') return
    proto.showModal = function () { this.open = true }
    proto.close = function () { this.open = false; this.dispatchEvent(new Event('close')) }
    return () => {
      Reflect.deleteProperty(proto, 'showModal')
      Reflect.deleteProperty(proto, 'close')
    }
  })

  it('consumes a held Escape without cancelling the workbench or reaching the background', async () => {
    const background = vi.fn()
    const back = vi.spyOn(window.history, 'back').mockImplementation(() => {})
    render(<div onKeyDown={background}><WorkbenchEntry target={pack('ride.home')} onClose={vi.fn()} /></div>)
    await click('Lower')
    const workbench = screen.getByRole('dialog', { name: 'Learning workbench' })
    const trigger = await button('All experiments')
    fireEvent.click(trigger)
    const escape = { key: 'Escape' }
    expect(fireEvent.keyDown(trigger, escape)).toBe(false)
    expect(fireEvent.keyDown(trigger, { ...escape, repeat: true })).toBe(false)
    expect(fireEvent(workbench, new Event('cancel', { cancelable: true }))).toBe(false)
    expect(back).not.toHaveBeenCalled()
    expect(background).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog', { name: 'All experiments' })).toBeNull()
    expect(trigger).toHaveFocus()
    expect(await button('Lower')).toHaveAttribute('aria-pressed', 'true')
    fireEvent.keyUp(trigger, escape)
    fireEvent.keyDown(trigger, escape)
    expect(back).toHaveBeenCalledTimes(1)
  })

  it('hands focus to the new experiment once without reclaiming it after loading', async () => {
    let finish!: () => void
    render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
    await click('Lower')
    send.mockImplementationOnce(q => new Promise(resolve => { finish = () => resolve(Response.json(response(q))) }))
    await click('All experiments')
    await click('Which books count?')
    await screen.findByRole('heading', { name: 'Which books count?' })
    expect(await button('All experiments')).toHaveFocus()
    const back = await button('Return')
    back.focus()
    await act(async () => finish())
    await button('Explain now')
    expect(back).toHaveFocus()
  })
})

it('leaves Escape to composing text and the embedded conversation editor', () => {
  const close = vi.fn()
  render(<SplitLearnerWorkbench containerMode="embedded" stage={<button>Inspect</button>} right={<textarea />} onClose={close} />)
  const stage = screen.getByRole('button', { name: 'Inspect' })
  expect(fireEvent.keyDown(stage, { key: 'Escape', isComposing: true })).toBe(true)
  expect(fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Escape' })).toBe(true)
  expect(close).not.toHaveBeenCalled()
  fireEvent.keyDown(stage, { key: 'Escape' })
  expect(close).toHaveBeenCalledTimes(1)
})

it('does not take focus back if the learner moved away while waiting for Reveal', async () => {
  let finish!: () => void
  render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
  await click('Lower')
  send.mockImplementationOnce(q => new Promise(resolve => { finish = () => resolve(Response.json(response(q))) }))
  const reveal = await button('Reveal')
  reveal.focus()
  fireEvent.click(reveal)
  await waitFor(() => expect(calls).toHaveLength(2))
  const back = await button('Return')
  back.focus()
  await act(async () => finish())
  await button('Mean of speeds')
  expect(back).toHaveFocus()
})

it('drags only geometry, then sends one prepare on release or arrow key', async () => {
  render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
  const slider = await screen.findByRole('slider')
  slider.setPointerCapture = vi.fn()
  vi.spyOn(slider.closest('svg')!, 'getBoundingClientRect').mockReturnValue({ left: 0, width: 534 } as DOMRect)
  fireEvent.pointerDown(slider, { pointerId: 1, button: 0 })
  fireEvent.pointerMove(slider, { pointerId: 1, clientX: 240 })
  fireEvent.pointerMove(slider, { pointerId: 1, clientX: 340 })
  expect(screen.getByText('Recalculation pending')).toBeVisible()
  expect(calls).toHaveLength(1)
  fireEvent.pointerUp(slider, { pointerId: 1, clientX: 340 })
  const moved = await screen.findByRole('slider')
  expect(calls.map(q => q.change)).toEqual(['home', 'equal_time'])
  fireEvent.keyDown(moved, { key: 'ArrowLeft' })
  await waitFor(() => expect(calls.map(q => q.change)).toEqual(['home', 'equal_time', 'home']))
})

it('keeps book identities across the cover change and shows unreduced counts and four cells', async () => {
  render(<LocalWorkbench target={pack('books.blue')} onClose={vi.fn()} />)
  await click('Before')
  const stars = screen.getAllByText('★')
  expect(stars).toHaveLength(10)
  expect(screen.queryByText('8/40')).toBeNull()
  await click('Give 30 unstarred books blue covers')
  await click('Explain now')
  expect(await screen.findByText('8/10')).toBeVisible()
  expect(screen.getByText('8/40')).toBeVisible()
  expect(screen.getAllByText('★').every((node, index) => node === stars[index])).toBe(true)
  const table = screen.getByRole('table')
  expect(within(table).getAllByRole('cell').map(cell => cell.textContent)).toEqual(['8', '8', '2', '32', '2', '2', '88', '58'])
  await click('Switch the given group')
  await waitFor(() => expect(calls.at(-1)?.change).toBe('swap_given'))
})

it('shows both directions and all four compatibility rows only after disclosure', async () => {
  render(<LocalWorkbench target={pack('logic.badge')} onClose={vi.fn()} />)
  await screen.findByText('Only students with badges entered.')
  expect(screen.queryByRole('table')).toBeNull()
  expect(screen.queryByText('B ⇒ E')).toBeNull()
  await click('Explain now')
  expect(await screen.findByText('✕ Contradiction')).toBeVisible()
  expect(screen.getByText('✓ Consistent')).toBeVisible()
  expect(screen.getAllByText('B ⇒ E')).toHaveLength(2)
  expect(screen.getAllByText('E ⇒ B')).toHaveLength(2)
  expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(5)
  await click('Entered without a badge')
  await waitFor(() => expect(calls.at(-1)?.change).toBe('enter_without_badge'))
})

it.each([503, 0])('keeps the prediction on failure %i and never invents a value on retry', async status => {
  render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
  await click('Lower')
  send.mockImplementationOnce(async () => { if (!status) throw new TypeError(); return new Response('', { status }) })
  await click('Reveal')
  expect(await screen.findByText('Previous receipt')).toBeVisible()
  expect(screen.queryByText('15')).toBeNull()
  await click('Retry')
  expect(await screen.findByText('15')).toBeVisible()
  expect(screen.getByText('Your prediction · Lower')).toBeVisible()
  expect(calls[2]).toMatchObject({ rev: 3, op: 'reveal', binding_ref: ref })
})

it('reads only the selected page, masks text and ARIA, compares literally and returns without grading', async () => {
  const close = vi.fn()
  const back = vi.spyOn(window.history, 'back').mockImplementation(() => {})
  f.list.mockResolvedValue({ version: page.version, pages: [1, 2, 3].map(number => ({ status: 'available', number })) })
  f.page.mockResolvedValue({ version: page.version, page: { number: 2, status: 'available', text: '🌱 Only members may vote.' } })
  render(<WorkbenchEntry target={page} onClose={close} />)
  const field = await screen.findByRole('textbox')
  const container = screen.getByRole('dialog')
  expect(container.innerHTML).not.toContain('Only')
  expect(f.page).toHaveBeenCalledExactlyOnceWith('C', 'M', 2)
  expect(calls[0]).toMatchObject({ origin: { course_id: 'C', material_id: 'M', start: 2, end: 6, page: 2,
    quote_digest: createHash('sha256').update('Only').digest('hex') }, change: 'cloze', rule: null })
  fireEvent.change(field, { target: { value: 'Oly' } })
  await click('Compare with original')
  expect(await screen.findByText('n', { selector: 'mark' })).toBeVisible()
  expect(container.querySelector('blockquote')).toHaveTextContent('🌱 Only members may vote.')
  await click('View original')
  expect(back).toHaveBeenCalledTimes(1)
  expect(close).not.toHaveBeenCalled()
  fireEvent(window, new PopStateEvent('popstate'))
  expect(close).toHaveBeenCalledExactlyOnceWith(2)
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(f.save).not.toHaveBeenCalled()
  expect(JSON.stringify(calls)).not.toContain('Oly')
})

it('ignores a late response after dismissal and never stages a draft automatically', async () => {
  let finish!: () => void
  send.mockImplementationOnce(q => new Promise(resolve => { finish = () => resolve(Response.json(response(q))) }))
  const view = render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
  await waitFor(() => expect(calls).toHaveLength(1))
  view.unmount()
  await act(async () => finish())
  expect(document.body.textContent).not.toContain('Predict the result')
  expect(f.save).not.toHaveBeenCalled()
})

it('rejects leakage in prepare and mismatched generations', async () => {
  const q: Request = { op: 'prepare', request_id: 'x', run_id: 'run', rev: 1, origin: pack('ride.home'), locale: 'en', rule: null, change: 'home' }
  for (const extra of [{ request_id: 'old' }, { rev: 0 }, { run_id: 'other' }, { comparison: {} }, { schema: 'v2' }, { view: {} }]) {
    send.mockResolvedValueOnce(Response.json({ ...response(q), ...extra }))
    await expect(previewLab(q, new AbortController().signal)).rejects.toMatchObject({ reason: 'unsupported' })
  }
})

it('maps surrogate pairs in both directions and hashes multi-block UTF-8 without SubtleCrypto', async () => {
  expect(codePointRange('🌱原词', 2, 4)).toEqual({ start: 1, end: 3 })
  expect(utf16Range('🌱原词', 1, 3)).toEqual({ start: 2, end: 4 })
  expect(() => codePointRange('🌱原词', 1, 2)).toThrow()
  vi.stubGlobal('crypto', {})
  for (const quote of ['abc', '🌱假定价格不变'.repeat(24), 'a'.repeat(56)]) {
    expect(await quoteDigest(quote)).toBe(createHash('sha256').update(quote).digest('hex'))
  }
})

it.each([
  ['', '假定总量', '不变，份额会下降。'],
  ['', '只有经过校准的仪表', '，才可以用于测量。'],
  ['车辆先行驶了', '三分钟', '，随后又行驶了两分钟。'],
  ['The sampler collected ', '120 litres', ' in half an hour.'],
])('masks a meaningful phrase while keeping negations visible in %s%s%s', async (left, phrase, right) => {
  f.list.mockResolvedValue({ version: page.version, pages: [{ status: 'available', number: 2 }] })
  f.page.mockResolvedValue({ version: page.version, page: { number: 2, status: 'available', text: left + phrase + right } })
  send.mockImplementationOnce(async q => Response.json({
    ...response(q), view: { kind: 'cloze', page: 2, page_kind: 'slide', left, right },
  }))
  render(<LocalWorkbench target={page} scan onClose={vi.fn()} />)
  await screen.findByPlaceholderText('Type it or say it aloud')
  expect(document.querySelector('blockquote')?.textContent).toBe(left + right)
  expect(calls[0].origin).toMatchObject({ start: left.length, end: left.length + phrase.length, quote_digest: await quoteDigest(phrase) })
})

it('offers manual selection for open questions without proposing an answer', async () => {
  const text = '为什么颜色会改变？'
  f.list.mockResolvedValue({ version: page.version, pages: [{ status: 'available', number: 2 }] })
  f.page.mockResolvedValue({ version: page.version, page: { number: 2, status: 'available', text } })
  render(<LocalWorkbench target={page} scan onClose={vi.fn()} />)
  expect(await screen.findByRole('textbox')).toHaveValue(text)
  expect(await button('View original')).toBeVisible()
  expect(calls).toHaveLength(0)
})

it('limits automatic discovery to three readable units, prefers a qualifier and supports manual selection', async () => {
  f.list.mockResolvedValue({ version: page.version, pages: [1, 2, 3, 4, 5].map(number => ({
    status: 'available', number, ocr: number === 3, ocr_confidence: 0.2,
  })) })
  f.page.mockImplementation(async (_course, _material, number) => ({
    version: page.version, page: { number, status: 'available', text: number === 2 ? '🌱 Only members may vote.' : 'Another sentence ' + number + '.' },
  }))
  render(<LocalWorkbench target={{ ...page, page: 1 }} scan onClose={vi.fn()} />)
  await screen.findByPlaceholderText('Type it or say it aloud')
  expect(calls).toHaveLength(1)
  await click('Select a phrase')
  const field = await screen.findByRole('textbox') as HTMLTextAreaElement
  expect(f.page.mock.calls.map(call => call[2])).toEqual([1, 2, 4, 1, 2, 4])
  expect(field.value).toBe('🌱 Only members may vote.')
  field.setSelectionRange(3, 7)
  await click('Hide selection')
  await screen.findByPlaceholderText('Type it or say it aloud')
  expect(calls.map(q => q.origin)).toEqual([calls[0].origin, calls[0].origin])
  expect(document.body.innerHTML).not.toContain('Only')
})

it.each([[403, 'Access has changed'], [404, 'Access has changed'], [409, 'The source changed'], [422, 'Check the selection']] as const)(
  'removes old results for HTTP %i', async (status, message) => {
    render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
    await click('Explain now')
    await screen.findByText('15')
    send.mockResolvedValueOnce(new Response('', { status }))
    await click('One hour each way')
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(screen.queryByText('15')).toBeNull()
    expect(screen.queryByText('Previous receipt')).toBeNull()
    expect(screen.queryByText('Retry')).toBeNull()
  })

it('stages only the visible step, with no answer, when explicitly asked', async () => {
  render(<LocalWorkbench target={pack('ride.home')} onClose={vi.fn()} />)
  await click('Ask about this step')
  await waitFor(() => expect(f.replace).toHaveBeenCalledTimes(1))
  expect(f.save.mock.calls[0][0].text).toContain('Predict the result')
  expect(f.save.mock.calls[0][0].text).not.toContain('15')
  expect(calls.map(q => q.op)).toEqual(['prepare'])
})

it.each([
  {
    id: 'law.overdetermination', change: 'add_cause_b', profile: 'logic.but_for_causation.v1',
    view: { kind: 'causation', actorA: 'West fire', actorB: 'East fire', outcome: 'Warehouse destroyed' },
    responseKind: 'boolean', before: [true, true], after: [false, true],
    derived: { without_a_before: false, without_a_after: true,
      minimal_sets_before: [['A']], minimal_sets_after: [['A'], ['B']] },
    explanation: 'A alone is a sufficient set.',
  },
  {
    id: 'ergodic.gamble', change: 'add_volatility', profile: 'decision.ergodicity.v1',
    view: { kind: 'ergodicity', gainPct: 50, lossPct: 40, betPct: 100 },
    responseKind: 'rational', before: ['441/400', '441/400'], after: ['441/400', '9/10'],
    derived: { heads: '3/2', tails: '3/5', round_mean: '21/20', variance: '81/400',
      paths: ['9/4', '9/10', '9/10', '9/25'], kelly_fraction: '1/4', break_even_fraction: '1/2',
      kelly_pair: '81/80', half_stake_pair: '1', half_kelly_pair: '323/320' },
    explanation: 'Each mixed path has a multiplier of 9/10.',
  },
] as const)('requires and renders the server explanation only on reveal for $id', async sample => {
  const { id, change, profile, view, responseKind, before, after, derived, explanation } = sample
  const data = { before, after, derived, first_diff: null, oracle: 'test.v1' }
  const receipt = (q: Request) => ({ ...response(q), profile, view, response: { kind: responseKind } })
  const q: Request = { op: 'reveal', request_id: 'x', run_id: 'r', rev: 2, origin: pack(id),
    locale: 'en', rule: null, change, binding_ref: ref }
  for (const extra of [{}, { explanation: ' ' }, { explanation, unexpected: true }]) {
    send.mockResolvedValueOnce(Response.json({ ...receipt(q), comparison: { ...data, ...extra } }))
    await expect(previewLab(q, new AbortController().signal)).rejects.toMatchObject({ reason: 'unsupported' })
  }
  send.mockImplementation(async req => Response.json({
    ...receipt(req), ...(req.op === 'reveal' && { comparison: { ...data, explanation } }),
  }))
  render(<LocalWorkbench target={pack(id)} onClose={vi.fn()} />)
  const reveal = await button('Explain now')
  expect(screen.queryByText(explanation)).toBeNull()
  fireEvent.click(reveal)
  expect(await screen.findByText(explanation)).toBeVisible()
  if (id === 'law.overdetermination') expect(screen.getByText('{A}, {B}')).toBeVisible()
})

it('keeps an exact numeric prediction local and validates both rounding traces on rerun', async () => {
  send.mockImplementation(async q => {
    const base = response(q)
    const rerun = q.rule === 'cancel_first'
    const payload = {
      ...base, profile: 'cs.precision_cancel.v1', prompt: 'Predict the selected expression.',
      view: { kind: 'precision', bigBefore: 100, bigAfter: 10000, small: 1, precisionDigits: 4 },
      response: { kind: 'rational' },
      ...(q.op === 'reveal' && { comparison: {
        before: ['1', '1'], after: [rerun ? '1' : '0', '1'], oracle: 'integer_half_even.v1',
        first_diff: rerun ? null : 'rounding',
        derived: { precision_digits: '4', exact_sums: ['101', '10001'], rounded_sums: ['101', '10000'],
          residuals: ['1', '0'], differences: ['0', '0'] },
        rule_labels: { add_first: 'Add first', cancel_first: 'Cancel A first' },
        traces: { add_first: { before: '101 − 100', after: '10001 → 10000' },
          cancel_first: { before: '1 + (100 − 100)', after: '1 + (10000 − 10000)' } },
        explanation: 'The first addition rounds the sum.',
      } }),
    }
    return Response.json(payload)
  })
  render(<LocalWorkbench target={pack('float.cancel')} onClose={vi.fn()} />)
  const input = await screen.findByRole('textbox', { name: /Your prediction/ })
  const reveal = await button('Reveal')
  expect(screen.queryByText('10001 → 10000')).toBeNull()
  fireEvent.change(input, { target: { value: '1/0' } })
  expect(reveal).toBeDisabled()
  fireEvent.change(input, { target: { value: '0' } })
  fireEvent.click(reveal)
  expect(await screen.findByText('10001 → 10000')).toBeVisible()
  expect(screen.getByText('1 + (10000 − 10000)')).toBeVisible()
  expect(calls[1]).not.toHaveProperty('answer')
  await click('Cancel A first')
  await waitFor(() => expect(calls.slice(-2).map(q => [q.op, q.rule])).toEqual([
    ['prepare', 'cancel_first'], ['reveal', 'cancel_first'],
  ]))
  expect(await button('Cancel A first')).toHaveAttribute('aria-pressed', 'true')
})
