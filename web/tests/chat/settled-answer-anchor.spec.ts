import fc from 'fast-check'
import { describe, expect, it } from 'vitest'

import {
  CHAT_SCROLL_FADE,
  SETTLED_ANSWER_TOP_INSET,
  settledAnswerScrollTop,
} from '@/features/chat/components/settled-answer-anchor'

/**
 * BUG-2 / CAND-04. jsdom has no layout engine, so the geometry the UX run
 * measured is encoded here as numbers and the anchor rule is checked against
 * the readable band of the chat scrollport: the 32 px top fade and the 40 px
 * bottom fade of its mask are not readable, and the 48 px bottom padding sits
 * under the bottom fade.
 *
 * Scrollport heights below are the transcript area left on a 720 px tall
 * window once the app header and the no-model composer are laid out
 * (the 720 px wide window wraps the composer notice onto more lines).
 */
const SHORT_SCREENS = [
  { name: '900x720', clientHeight: 404 },
  { name: '720x720', clientHeight: 352 },
]
const PADDING_BOTTOM = 48
const COLUMN_TOP = 24
const USER_BUBBLE = 64
const TURN_GAP = 36

function singleTurn(answerHeight: number) {
  const answerTop = COLUMN_TOP + USER_BUBBLE + TURN_GAP
  return { answerTop, answerHeight, scrollHeight: answerTop + answerHeight + PADDING_BOTTOM }
}

/** Where the answer's first line sits inside the scrollport for a given scrollTop. */
function answerTopInViewport(answerTop: number, scrollTop: number) {
  return answerTop - scrollTop
}

describe('settledAnswerScrollTop', () => {
  it.each(SHORT_SCREENS)('keeps a failed answer and its explanation readable on $name', ({ clientHeight }) => {
    // Trace toggle, error card (icon + explanation), then Retry / setup buttons.
    const geometry = singleTurn(clientHeight + 40)
    const bottom = geometry.scrollHeight - clientHeight
    // The defect: pinned to the bottom, the card's top is above the scrollport.
    expect(answerTopInViewport(geometry.answerTop, bottom)).toBeLessThan(CHAT_SCROLL_FADE.top)

    const scrollTop = settledAnswerScrollTop({ ...geometry, clientHeight, failed: true })
    expect(scrollTop).not.toBeNull()
    const top = answerTopInViewport(geometry.answerTop, scrollTop!)
    expect(top).toBe(SETTLED_ANSWER_TOP_INSET)
    expect(top).toBeGreaterThanOrEqual(CHAT_SCROLL_FADE.top)
    // The explanation line (first ~3 lines of the card) is inside the readable band.
    expect(top + 72).toBeLessThanOrEqual(clientHeight - CHAT_SCROLL_FADE.bottom)
    // The anchor never asks for a position past the end of the transcript.
    expect(scrollTop!).toBeLessThan(bottom)
  })

  it.each(SHORT_SCREENS)('anchors a short single-turn reply clipped by the fades on $name', ({ clientHeight }) => {
    const geometry = singleTurn(clientHeight - 60)
    const bottom = geometry.scrollHeight - clientHeight
    expect(answerTopInViewport(geometry.answerTop, bottom)).toBeLessThan(SETTLED_ANSWER_TOP_INSET)
    const scrollTop = settledAnswerScrollTop({ ...geometry, clientHeight, failed: false })
    expect(answerTopInViewport(geometry.answerTop, scrollTop!)).toBe(SETTLED_ANSWER_TOP_INSET)
  })

  it.each(SHORT_SCREENS)('leaves a fully visible failure at the live end on $name', ({ clientHeight }) => {
    const geometry = singleTurn(160)
    expect(settledAnswerScrollTop({ ...geometry, clientHeight, failed: true })).toBeNull()
  })

  it('keeps following the live end for a long successful reply in a long conversation', () => {
    const clientHeight = 404
    const answerTop = 6400
    const answerHeight = 1800
    expect(settledAnswerScrollTop({
      answerTop, answerHeight, scrollHeight: answerTop + answerHeight + PADDING_BOTTOM, clientHeight, failed: false,
    })).toBeNull()
  })

  it('shows the top of a failed answer taller than the scrollport instead of bottom whitespace', () => {
    const clientHeight = 352
    const answerTop = 4200
    const answerHeight = 900
    const scrollTop = settledAnswerScrollTop({
      answerTop, answerHeight, scrollHeight: answerTop + answerHeight + PADDING_BOTTOM, clientHeight, failed: true,
    })
    expect(answerTopInViewport(answerTop, scrollTop!)).toBe(SETTLED_ANSWER_TOP_INSET)
  })

  it('either reveals the answer top in the readable band or leaves the live end alone', () => {
    fc.assert(fc.property(
      fc.integer({ min: 200, max: 1200 }),
      fc.integer({ min: 0, max: 20000 }),
      fc.integer({ min: 20, max: 4000 }),
      fc.boolean(),
      (clientHeight, before, answerHeight, failed) => {
        const answerTop = COLUMN_TOP + before
        const scrollHeight = answerTop + answerHeight + PADDING_BOTTOM
        const bottom = Math.max(0, scrollHeight - clientHeight)
        const scrollTop = settledAnswerScrollTop({ answerTop, answerHeight, scrollHeight, clientHeight, failed })
        if (scrollTop === null) {
          // A transcript too short to scroll cannot place the answer any lower.
          const readableAtBottom = answerTopInViewport(answerTop, bottom) >= Math.min(answerTop, SETTLED_ANSWER_TOP_INSET)
          const longSuccessfulReply = !failed && answerHeight > clientHeight
          expect(readableAtBottom || longSuccessfulReply).toBe(true)
          return
        }
        expect(scrollTop).toBeGreaterThanOrEqual(0)
        expect(scrollTop).toBeLessThan(bottom)
        expect(answerTopInViewport(answerTop, scrollTop)).toBeGreaterThanOrEqual(Math.min(answerTop, SETTLED_ANSWER_TOP_INSET))
        expect(answerTopInViewport(answerTop, scrollTop)).toBeLessThanOrEqual(SETTLED_ANSWER_TOP_INSET)
      },
    ), { numRuns: 300 })
  })
})
