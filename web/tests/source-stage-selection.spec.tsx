import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { SourceStage } from '@/features/learner-studio/reasoning/SourceStage'
import { labCopy } from '@/features/learner-studio/reasoning/copy'
import { quoteDigest } from '@/lib/reasoning-labs-api'

const page = vi.hoisted(() => vi.fn())
vi.mock('react-i18next', () => ({ useTranslation: () => ({ i18n: { language: 'en' } }) }))
vi.mock('@/lib/course-materials-api', () => ({
  listMaterialPages: async () => ({ version: 'v1', pages: [{ number: 1, status: 'available' }] }),
  getMaterialPage: page,
}))

function openSource(text: string, body_chars?: number) {
  const target = { kind: 'page' as const, courseId: 'course', materialId: 'handout', version: 'v1', page: 1 }
  page.mockResolvedValue({ version: 'v1', page: { text, number: 1, status: 'available', body_chars } })
  const onPick = vi.fn()
  render(<SourceStage target={target} copy={labCopy.en} onPick={onPick} scan={false} index={0}
    manual={false} onNext={vi.fn()} onClose={vi.fn()} onReload={vi.fn()} />)
  return onPick
}

it.each(['A ', '🚲 A '])('chooses only visible slide text after %s, even if notes contain a qualifier', async left => {
  const body = left + 'bicycle has wheels.'
  const onPick = openSource(body + '\nOnly the speaker reads these words.', Array.from(body).length)
  await waitFor(() => expect(onPick).toHaveBeenCalledOnce())
  const start = Array.from(left).length
  expect(onPick.mock.calls[0][0]).toMatchObject({
    left, original: 'bicycle', right: ' has wheels.', multiple: false,
    origin: { start, end: start + 7, quote_digest: await quoteDigest('bicycle') },
  })
})

it('offers only the slide body for manual selection and no next sentence from notes', async () => {
  const body = 'Never open the box.'
  const onPick = openSource(body + '\nOnly the speaker reads these words.', body.length)
  expect(await screen.findByRole('textbox')).toHaveValue(body)
  expect(screen.queryByRole('button', { name: labCopy.en.next })).toBeNull()
  expect(onPick).not.toHaveBeenCalled()
})

it('does not treat a notes-only slide as an unbounded page', async () => {
  const onPick = openSource('Only the speaker reads these words.', 0)
  expect(await screen.findByRole('alert')).toHaveTextContent(labCopy.en.source_only)
  expect(onPick).not.toHaveBeenCalled()
})

it.each([
  ['🌱 Never ', 'ignore', ' the note.'],
  ['Neither ', 'answer', ' is correct.'],
  ['There are ', 'specific', ' heat effects.'],
  ['We shouldn’t ', 'ignore', ' the note.'],
  ['We cannot ', 'count', ' them.'],
  ['', 'Nevertheless', ' it works.'],
])('leaves negations and stop words visible in %s%s%s', async (left, original, right) => {
  const onPick = openSource(left + original + right)
  const start = Array.from(left).length
  const origin = { start, end: start + original.length, quote_digest: await quoteDigest(original) }
  await waitFor(() => expect(onPick).toHaveBeenCalledOnce())
  expect(onPick.mock.calls[0][0]).toMatchObject({ left, original, right, origin })
})

it('offers manual selection when the only long word is a negation and rejects a partial negation', async () => {
  const text = 'Never open the box.'
  const onPick = openSource(text)
  const field = await screen.findByRole('textbox') as HTMLTextAreaElement
  expect(field).toHaveValue(text)
  field.setSelectionRange(1, 5)
  fireEvent.click(screen.getByRole('button', { name: labCopy.en.hide }))
  expect(await screen.findByRole('alert')).toBeVisible()
  expect(onPick).not.toHaveBeenCalled()
  field.setSelectionRange(6, 10)
  fireEvent.click(screen.getByRole('button', { name: labCopy.en.hide }))
  await waitFor(() => expect(onPick).toHaveBeenCalledOnce())
  expect(onPick.mock.calls[0][0]).toMatchObject({ original: 'open', left: 'Never ', right: ' the box.' })
})
