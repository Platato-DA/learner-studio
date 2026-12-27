import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { CanvasHome } from '@/features/learner-studio/canvas/CanvasHome'
import { CanvasCard } from '@/features/learner-studio/canvas/CanvasCard'
import { IdeaCanvas, type IdeaCanvasApi } from '@/features/learner-studio/canvas/IdeaCanvas'
import type { CanvasItem } from '@/features/learner-studio/canvas/canvas-store'

const board = vi.hoisted(() => ({ items: [] as CanvasItem[], samplesPending: false }))
vi.mock('next/navigation', () => ({ useRouter: () => ({}), useSearchParams: () => new URLSearchParams() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (value: string) => value, i18n: { language: 'en' } }) }))
vi.mock('@/features/learner-studio/shared', () => ({
  useStudioCourses: () => ({ courses: [] }), useTodayAgenda: () => ({}), useAccountEpoch: () => 1,
}))
vi.mock('@/features/learner-studio/canvas/canvas-store', async original => ({
  ...await original<typeof import('@/features/learner-studio/canvas/canvas-store')>(),
  useCanvasItems: () => ({
    items: board.items, board: {}, doubts: { data: [] }, practice: { data: {} }, manualReview: { data: {} }, samples: { data: board.samplesPending ? undefined : [], pending: board.samplesPending },
  }),
}))
vi.mock('@/lib/task-board-api', () => ({
  createTaskCard: async (title: string) => {
    board.items = [item('task:' + title, new Date(Date.UTC(2026, 10, 17) + board.items.length * 850).toISOString()), ...board.items]
    return { created_card_id: title }
  },
}))
vi.mock('@/lib/studio-setup-api', () => ({ getStudioSetup: async () => ({ configured: false }) }))
vi.mock('@/lib/today-api', () => ({ getStudyAgenda: async () => ({ tasks: [] }) }))
vi.mock('@/lib/studio-conversation', () => ({ recentStudySessions: async () => [] }))
vi.mock('@/features/learner-studio/canvas/DoubtSheet', () => ({ DoubtSheet: () => null }))
vi.mock('@/features/learner-studio/TaskDetail', () => ({ TaskDetail: () => null }))
vi.mock('@/features/learner-studio/StudioQuickAsk', () => ({ StudioQuickAsk: () => null }))

afterEach(() => { vi.unstubAllGlobals() })

const item = (ref: string, createdAt: string): CanvasItem => ({
  ref, entity: 'idea', title: ref, createdAt, payload: {},
})

function positionsOf(container: HTMLElement) {
  return Object.fromEntries(
    [...container.querySelectorAll<HTMLElement>('[data-node]')].map(node => [
      node.dataset.node!, [node.style.left, node.style.top, node.style.getPropertyValue('--r'), node.style.getPropertyValue('--d')],
    ]),
  )
}

it('keeps every existing card in place when a new unpositioned card arrives', async () => {
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(() => 1050)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockImplementation(() => 840)
  const first = [
    item('a', '2026-11-14T00:00:00Z'),
    item('b', '2026-11-15T00:00:00Z'),
    item('c', '2026-11-16T00:00:00Z'),
  ]
  const view = render(<IdeaCanvas items={first} renderCard={() => null} onMove={() => {}} onOpen={() => {}} />)
  await act(async () => {})
  const before = positionsOf(view.container)
  expect(Object.keys(before).sort()).toEqual(['a', 'b', 'c'])

  view.rerender(<IdeaCanvas items={[...first, item('new', '2026-11-17T00:00:00Z')]} renderCard={() => null} onMove={() => {}} onOpen={() => {}} />)
  await act(async () => {})
  const after = positionsOf(view.container)
  expect(Object.keys(after).sort()).toEqual(['a', 'b', 'c', 'new'])
  for (const ref of ['a', 'b', 'c']) {
    expect(after[ref], `${ref} must not move`).toEqual(before[ref])
  }
})

it('keeps positions stable across unrelated rerenders once assigned', async () => {
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(() => 1050)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockImplementation(() => 840)
  const items = [
    item('a', '2026-11-14T00:00:00Z'),
    item('b', '2026-11-15T00:00:00Z'),
  ]
  const view = render(<IdeaCanvas items={items} renderCard={() => null} onMove={() => {}} onOpen={() => {}} />)
  await act(async () => {})
  const before = positionsOf(view.container)

  // A content edit rebuilds the items array without touching ref/pos/createdAt.
  view.rerender(<IdeaCanvas items={items.map(row => ({ ...row, title: row.title + ' edited' }))} renderCard={() => null} onMove={() => {}} onOpen={() => {}} />)
  await act(async () => {})
  expect(positionsOf(view.container)).toEqual(before)
})

it('keeps positions when the capture hero changes height as a card arrives', async () => {
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(() => 1050)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockImplementation(() => 840)
  const heroElement = document.createElement('div')
  let heroHeight = 220
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function (this: HTMLElement) {
    return this === heroElement ? 440 : 0
  })
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
    return this === heroElement ? heroHeight : 0
  })
  const hero = { current: heroElement }
  const first = [
    item('a', '2026-11-14T00:00:00Z'),
    item('b', '2026-11-15T00:00:00Z'),
    item('c', '2026-11-16T00:00:00Z'),
  ]
  const view = render(<IdeaCanvas items={first} hero={hero} renderCard={() => null} onMove={() => {}} onOpen={() => {}} />)
  await act(async () => {})
  const before = positionsOf(view.container)

  heroHeight = 320
  view.rerender(<IdeaCanvas items={[...first, item('new', '2026-11-17T00:00:00Z')]} hero={hero} renderCard={() => null} onMove={() => {}} onOpen={() => {}} />)
  await act(async () => {})
  const after = positionsOf(view.container)
  for (const ref of ['a', 'b', 'c']) {
    expect(after[ref], `${ref} must not move when the hero grows`).toEqual(before[ref])
  }
})

// jsdom does not lay out the articles. Supply measured browser dimensions
// and read the resulting real card width, rotation and world transform.
function measureStage(w: number, h: number, heroHeight = 268) {
  const stage = { w, h, dock: 68 }
  const observers = new Set<() => void>()
  vi.stubGlobal('ResizeObserver', class {
    constructor(private readonly resize: () => void) {}
    observe() { observers.add(this.resize) }
    disconnect() { observers.delete(this.resize) }
  })
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(() => stage.w)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockImplementation(() => stage.h)
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function (this: HTMLElement) {
    return this.hasAttribute('data-canvas-hero') ? 440 : parseFloat(this.style.width) || 0
  })
  vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(() => stage.h - stage.dock)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
    if (this.hasAttribute('data-canvas-hero')) return heroHeight + (this.querySelector('[role="status"]') ? 40 : 0)
    if (this.matches('[data-capture-status]')) return 40
    const ref = this.dataset.node
    if (!ref) return 0
    if (ref.startsWith('sample:')) return 208
    if (ref.startsWith('review:')) return 160
    return 118
  })
  return { stage, resize: () => act(() => { observers.forEach(resize => resize()) }) }
}

function assertSafeCards(container: HTMLElement, stage: { w: number; h: number; dock: number }) {
  const nodes = [...container.querySelectorAll<HTMLElement>('[data-node]')]
  const hero = container.querySelector<HTMLElement>('[data-canvas-hero]')
  const height = hero?.offsetHeight || 220
  const occupied = [{
    ref: 'capture', left: (stage.w - 440) / 2, right: (stage.w + 440) / 2,
    top: (stage.h - height) / 2, bottom: (stage.h + height) / 2,
  }]
  for (const node of nodes) {
    expect(node.querySelector('article')).toBeInTheDocument()
    const world = node.parentElement!
    const transform = /translate3d\(([-.\d]+)px, ([-.\d]+)px, 0\) scale\(([-.\d]+)\)/.exec(world.style.transform)!
    const scale = Number(transform[3])
    const d = Number(node.style.getPropertyValue('--d'))
    const x = Number(transform[1]) + (parseFloat(node.style.left) + parseFloat(world.style.getPropertyValue('--px')) * d) * scale
    const y = Number(transform[2]) + (parseFloat(node.style.top) + parseFloat(world.style.getPropertyValue('--py')) * d) * scale
    const angle = Math.abs(parseFloat(node.style.getPropertyValue('--r'))) * Math.PI / 180
    const width = (node.offsetWidth * Math.cos(angle) + node.offsetHeight * Math.sin(angle)) * scale
    const height = (node.offsetHeight * Math.cos(angle) + node.offsetWidth * Math.sin(angle)) * scale
    const ref = node.dataset.node!
    const rect = { ref, left: x - width / 2, right: x + width / 2, top: y - height / 2, bottom: y + height / 2 }
    if (node.dataset.overflow) {
      expect(rect.left, ref).toBeGreaterThan(stage.w)
    } else {
      expect(rect.left, ref).toBeGreaterThanOrEqual(24)
      expect(rect.right, ref).toBeLessThanOrEqual(stage.w - 24)
      expect(rect.top, ref).toBeGreaterThanOrEqual(62)
      expect(rect.bottom, ref).toBeLessThanOrEqual(stage.h - Math.max(stage.dock, 84))
    }
    for (const other of occupied) {
      expect(rect.left >= other.right || rect.right <= other.left
        || rect.top >= other.bottom || rect.bottom <= other.top, ref + ' overlaps ' + other.ref).toBe(true)
    }
    occupied.push(rect)
  }
}

it('submits consecutive captures through the home form, highlighting related cards in place and exposing overflow in the feed', async () => {
  const { stage } = measureStage(934, 739)
  const user = userEvent.setup()
  board.items = ['math', 'law'].map(key => ({
    ...item('sample:' + key, '2026-11-01T00:00:00Z'), entity: 'sample',
    payload: { key, title: { en: key }, description: { en: 'Example' } },
  }))
  board.items.push({ ...item('review:due', '2026-11-01T00:00:00Z'), entity: 'review', payload: { due: 2 } })
  const { container } = render(<CanvasHome scope="" />)
  fireEvent.click(screen.getByRole('button', { name: 'Note' }))
  const capture = screen.getByRole('textbox')
  const save = async (title: string) => {
    const before = positionsOf(container)
    fireEvent.change(capture, { target: { value: title } })
    await user.type(capture, '{Enter}')
    const after = positionsOf(container)
    expect(Object.keys(after)).toHaveLength(Object.keys(before).length + 1)
    for (const ref in before) expect(after[ref], ref).toEqual(before[ref])
    expect(container.querySelector('[data-captured]')?.getAttribute('data-node')).toBe('task:' + title)
    assertSafeCards(container, stage)
  }
  for (let index = 1; index <= 5; index++) await save('WaveCard' + index)
  expect(container.querySelectorAll('[data-overflow]')).toHaveLength(0)
  await save('WaveCard1 followup')
  expect(container.querySelector('[data-node="task:WaveCard1"]')).toHaveAttribute('data-grouped')
  for (let index = 6; index <= 11; index++) await save('WaveCard' + index)
  expect(container.querySelectorAll('[data-overflow]').length).toBeGreaterThan(0)
  const overflow = [...container.querySelectorAll<HTMLElement>('[data-overflow]')].map(node => node.dataset.node)
  await user.click(screen.getByRole('button', { name: /more · View list/ }))
  const feed = [...container.querySelectorAll<HTMLElement>('[data-feed-card]')].map(node => node.dataset.feedCard)
  for (const ref of overflow) expect(feed).toContain(ref)
})

it('fits zoom, recenter, and further captures to the screen and restores the same slots after a staggered reload', async () => {
  const { stage, resize } = measureStage(934, 739, 309)
  const user = userEvent.setup()
  const match = window.matchMedia
  vi.stubGlobal('matchMedia', (query: string) => query.includes('prefers-reduced-motion')
    ? { ...match(query), matches: true } : match(query))
  const samples: CanvasItem[] = ['math', 'law'].map(key => ({
    ...item('sample:' + key, '9999-01-01T00:00:00.000Z'), entity: 'sample',
    payload: { key, title: { en: key }, description: { en: 'Example' } },
  }))
  board.items = samples
  const view = render(<CanvasHome scope="" />)
  const { container } = view
  fireEvent.click(screen.getByRole('button', { name: 'Note' }))
  const capture = screen.getByRole('textbox')
  const save = async (index: number) => {
    const before = positionsOf(container)
    fireEvent.change(capture, { target: { value: 'WaveCard' + index } })
    await user.type(capture, '{Enter}')
    resize()
    const after = positionsOf(container)
    for (const ref in before) expect(after[ref], ref).toEqual(before[ref])
    assertSafeCards(container, stage)
  }
  resize()
  for (let index = 1; index <= 5; index++) await save(index)
  expect(container.querySelectorAll('[data-overflow]')).toHaveLength(0)
  const initial = positionsOf(container)
  const world = container.querySelector<HTMLElement>('[data-node]')!.parentElement!
  const initialTransform = world.style.transform
  await user.click(screen.getByRole('button', { name: 'Zoom out' }))
  expect(world.style.transform).not.toBe(initialTransform)
  assertSafeCards(container, stage)
  expect(container.querySelectorAll('[data-overflow]')).toHaveLength(0)
  for (let index = 6; index <= 22; index++) await save(index)
  expect(screen.getByRole('button', { name: /more · View list/ })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Zoom in' }))
  assertSafeCards(container, stage)
  await user.click(screen.getByRole('button', { name: 'Back to center' }))
  expect(world.style.transform).toBe(initialTransform)
  assertSafeCards(container, stage)
  const centered = positionsOf(container)
  for (const ref in initial) expect(centered[ref], ref).toEqual(initial[ref])
  const zoomIn = screen.getByRole('button', { name: 'Zoom in' })
  for (let click = 0; click < 3; click++) {
    await user.click(zoomIn)
    const scale = Number(/scale\(([^)]+)\)/.exec(world.style.transform)![1])
    expect(scale).toBeGreaterThan(0.8)
    expect(container.querySelectorAll('[data-node]:not([data-overflow])').length).toBeGreaterThan(0)
    assertSafeCards(container, stage)
  }
  await user.click(screen.getByRole('button', { name: 'Back to center' }))
  expect(world.style.transform).toBe(initialTransform)
  expect(positionsOf(container)).toEqual(centered)
  view.unmount()

  // The board can resolve before the samples when the tab reloads.
  board.items = board.items.filter(row => row.entity !== 'sample')
  board.samplesPending = true
  const reloaded = render(<CanvasHome scope="" />)
  board.items = [...board.items, ...[...samples].reverse()]
  board.samplesPending = false
  reloaded.rerender(<CanvasHome scope="" />)
  await act(async () => {})
  resize()
  assertSafeCards(reloaded.container, stage)
  expect(positionsOf(reloaded.container)).toEqual(centered)
})

it('projects a saved pin above the resized dock before placing related cards and restores its saved anchor on expansion', () => {
  const { stage, resize } = measureStage(1204, 879)
  const dock = { current: document.createElement('div') }
  const cam = { current: null as IdeaCanvasApi | null }
  const pinned = { ...item('task:saved', '2026-11-14T00:00:00Z'), pos: { x: 47, y: 321, r: -2 } }
  const onMove = vi.fn()
  const draw = (items: CanvasItem[]) => (
    <IdeaCanvas items={items} cam={cam} dock={dock} captured={items[0].ref} related={items.map(row => row.ref)}
      renderCard={row => <CanvasCard item={row} />} onMove={onMove} onOpen={() => {}} />
  )
  const view = render(draw([pinned]))
  assertSafeCards(view.container, stage)
  Object.assign(stage, { w: 1094, h: 839, dock: 98 })
  resize()
  assertSafeCards(view.container, stage)
  const before = positionsOf(view.container)[pinned.ref]
  view.rerender(draw([item('task:new', '2026-11-15T00:00:00Z'), pinned]))
  expect(positionsOf(view.container)[pinned.ref]).toEqual(before)
  assertSafeCards(view.container, stage)
  Object.assign(stage, { w: 1300, h: 980, dock: 68 })
  resize()
  expect(positionsOf(view.container)[pinned.ref].slice(0, 2)).toEqual(['47px', '321px'])
  expect(onMove).not.toHaveBeenCalled()
  assertSafeCards(view.container, stage)
  act(() => cam.current!.zoomAt(0.8, stage.w / 2, stage.h / 2))
  assertSafeCards(view.container, stage)
  Object.assign(stage, { w: 1094, h: 839, dock: 98 })
  resize()
  assertSafeCards(view.container, stage)
  expect(onMove).not.toHaveBeenCalled()
})

it('keeps the user camera and existing positions on capture after zooming', () => {
  const { stage } = measureStage(1094, 839)
  const cam = { current: null as IdeaCanvasApi | null }
  const old = item('task:old', '2026-11-14T00:00:00Z')
  const other = item('task:new', '2026-11-15T00:00:00Z')
  const draw = (items: CanvasItem[]) => (
    <IdeaCanvas items={items} cam={cam} captured={items[0].ref} related={items.map(row => row.ref)}
      renderCard={row => <CanvasCard item={row} />} onMove={() => {}} onOpen={() => {}} />
  )
  const view = render(draw([old]))
  act(() => cam.current!.zoomAt(0.8, stage.w / 2, stage.h / 2))
  const before = cam.current!.snapshot()
  const original = positionsOf(view.container)[old.ref]
  view.rerender(draw([other, old]))
  expect(cam.current!.snapshot()).toEqual(before)
  expect(positionsOf(view.container)[old.ref]).toEqual(original)
  expect(view.container.querySelector('[data-node="task:new"]')).not.toHaveAttribute('data-overflow')
  assertSafeCards(view.container, stage)
})
