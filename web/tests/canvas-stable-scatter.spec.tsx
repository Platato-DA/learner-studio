import { act, render } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { IdeaCanvas } from '@/features/learner-studio/canvas/IdeaCanvas'
import type { CanvasItem } from '@/features/learner-studio/canvas/canvas-store'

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
