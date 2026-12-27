import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  CourseCitationCards,
  type ChatEventLike,
} from '@/features/chat/messages/CourseCitationCards'
import { courseCitationInstanceKey } from '@/lib/course-citations'
import { citationQuoteContext } from '@/features/learner-studio/CourseCitationDialog'
import { mockMaterialPdf } from './setup/material-pdf'

const api = vi.hoisted(() => ({ readPointEvidence: vi.fn(), getMaterialPage: vi.fn() }))

vi.mock('@/lib/course-materials-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/course-materials-api')>()),
  ...api,
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (text: string, options?: Record<string, unknown>) =>
      text.replace(/{{\s*(\w+)\s*}}/g, (_match, name: string) =>
        String(options?.[name] ?? '')
      ),
    i18n: { language: 'en', resolvedLanguage: 'en' },
  }),
}))

const source = (pointId: string, changes: Record<string, unknown> = {}) => ({
  title: 'Confidence intervals',
  snippet: 'A 95% interval covers the truth in 95% of samples.',
  page: 12,
  material_id: 'cm_1',
  version: 'v1',
  page_kind: 'page',
  point_id: pointId,
  ...changes,
})

const events = (sources: unknown[], type = 'sources'): ChatEventLike[] => [
  { type, metadata: { sources } },
]

/**
 * A settled result as the server actually sends it: the capability payload
 * sits at the top level and its annotations one level down.
 */
const settled = (grounding: Record<string, unknown>): ChatEventLike => ({
  type: 'result',
  metadata: { response: '', completed: true, metadata: { course_citations: grounding } },
})

const reading = (changes: Record<string, unknown> = {}) => ({
  point_id: 'kp_1',
  title: 'Confidence intervals',
  material_id: 'cm_1',
  filename: 'lecture-03.pdf',
  version: 'v1',
  status: 'confirmed',
  page: 12,
  quote: 'A 95% interval covers the true value in 95% of samples.',
  evidence: [],
  reason: 'ok',
  stale: false,
  ...changes,
})

const page = (changes: Record<string, unknown> = {}) => ({
  version: 'v1',
  page: {
    number: 12,
    status: 'available',
    reason: '',
    characters: 42,
    ocr: false,
    images: 0,
    text: 'Sampling distribution of the mean, and why the interval widens.',
    ...changes,
  },
})

let pdf: ReturnType<typeof mockMaterialPdf>

beforeEach(() => {
  pdf = mockMaterialPdf()
  api.readPointEvidence.mockReset()
  api.getMaterialPage.mockReset()
  api.readPointEvidence.mockResolvedValue(reading())
  api.getMaterialPage.mockResolvedValue(page())
})

describe('CourseCitationCards', () => {
  it('keeps citation focus inside the dialog and restores the chip on backdrop dismissal', async () => {
    const user = userEvent.setup()
    render(<>
      <button type='button'>Background action</button>
      <CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />
    </>)
    const chip = screen.getByRole('button', { name: /Confidence intervals/ })
    await user.click(chip)
    const dialog = screen.getByRole('dialog', { name: 'Original page' })
    const close = within(dialog).getByRole('button', { name: 'Close' })
    expect(close).toHaveFocus()
    const download = await within(dialog).findByRole('link', { name: 'Download original file' })
    await user.tab({ shift: true })
    expect(download).toHaveFocus()
    await user.tab()
    expect(close).toHaveFocus()
    fireEvent.mouseDown(dialog.parentElement!)
    await waitFor(() => expect(chip).toHaveFocus())
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('retries a failed page in the same citation and keeps its verified quote', async () => {
    const user = userEvent.setup()
    api.getMaterialPage.mockRejectedValueOnce(new Error('The page read timed out.'))
    render(<CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />)
    const chip = screen.getByRole('button', { name: /Confidence intervals/ })
    await user.click(chip)
    const dialog = screen.getByRole('dialog', { name: 'Original page' })
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('The page read timed out.')
    expect(within(dialog).getByText(reading().quote)).toBeVisible()
    await user.click(within(dialog).getByRole('button', { name: 'Try again' }))
    await user.click(await within(dialog).findByRole('button', { name: 'Extracted text' }))
    expect(await within(dialog).findByText(page().page.text)).toBeVisible()
    expect(within(dialog).getByText(reading().quote)).toBeVisible()
    expect(api.readPointEvidence).toHaveBeenCalledTimes(1)
    expect(api.getMaterialPage).toHaveBeenLastCalledWith('statistics', 'cm_1', 12)
    await user.keyboard('{Escape}')
    await waitFor(() => expect(chip).toHaveFocus())
  })

  it('keeps a late page result with its original citation when another chip opens', async () => {
    const user = userEvent.setup()
    let finishFirst!: (result: ReturnType<typeof page>) => void
    api.readPointEvidence.mockResolvedValueOnce(reading()).mockResolvedValueOnce(reading({
      point_id: 'kp_2', page: 3, quote: 'Quote from the second passage.',
    }))
    api.getMaterialPage.mockReturnValueOnce(new Promise(resolve => { finishFirst = resolve }))
      .mockResolvedValueOnce(page({ text: 'Second page text.' }))
    render(<CourseCitationCards courseId='statistics' events={events([
      source('kp_1'), source('kp_2', { title: 'Sampling error', page: 3 }),
    ])} />)
    await user.click(screen.getByRole('button', { name: /Confidence intervals/ }))
    await waitFor(() => expect(api.getMaterialPage).toHaveBeenCalledWith('statistics', 'cm_1', 12))
    await user.keyboard('{Escape}')
    const second = screen.getByRole('button', { name: /Sampling error/ })
    await user.click(second)
    const dialog = screen.getByRole('dialog', { name: 'Original page' })
    await user.click(await within(dialog).findByRole('button', { name: 'Extracted text' }))
    expect(await within(dialog).findByText('Second page text.')).toBeVisible()
    await act(async () => { finishFirst(page({ text: 'Late first page text.' })) })
    expect(within(dialog).getByText('Second page text.')).toBeVisible()
    expect(within(dialog).queryByText('Late first page text.')).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(second).toHaveFocus())
  })

  it('links the exact reading source and a stable conversation answer', () => {
    render(<CourseCitationCards courseId='statistics' events={events([source('kp_1')])} answerId={27}
      studyNavigation={{ workspace: 'study', conversationHref: '/chat/session-1?scope=course%3Astatistics&from=studio&dt_workspace=study', navigate: vi.fn() }} />)
    const passage = screen.getByRole('link', { name: 'Study this passage' })
    const target = new URL(passage.getAttribute('href')!, 'http://localhost')
    expect(target.pathname).toBe('/studio/study')
    expect(Object.fromEntries(target.searchParams)).toMatchObject({ course: 'statistics', material: 'cm_1', version: 'v1', page: '12', dt_workspace: 'study' })
    expect(target.searchParams.get('return')).toBe('/chat/session-1?scope=course%3Astatistics&from=studio&dt_workspace=study&answer=27')
    expect(passage).toHaveAttribute('data-turn-key', 'citation-27')
  })

  it('hides provisional sources when the authoritative result accepts zero citations', () => {
    render(<CourseCitationCards courseId='statistics' events={[
      ...events([source('kp_1')]),
      settled({ gap: 'no_citation', citations: [] }),
    ]} />)
    expect(screen.queryByRole('button', { name: /Confidence intervals/ })).toBeNull()
  })

  it('links the version inspected by the evidence reader to the stored original', async () => {
    const user = userEvent.setup()
    render(<CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />)
    await user.click(screen.getByRole('button', { name: 'Open Confidence intervals at Page 12' }))
    const link = await screen.findByRole('link', { name: 'Download original file' })
    const target = new URL(link.getAttribute('href')!, 'http://localhost')
    expect(target.pathname).toBe('/api/courses/statistics/materials/cm_1/original')
    expect(target.searchParams.get('version')).toBe('v1')
  })

  it('renders one chip per cited passage and dedupes by point_id', () => {
    render(
      <CourseCitationCards
        courseId='statistics'
        events={events([
          source('kp_1'),
          source('kp_1', { title: 'A second passage from the same point' }),
          source('kp_2', { title: 'Sampling error', page: 3, page_kind: 'slide' }),
          { title: 'A knowledge base hit', page: 2 },
        ])}
      />
    )

    const chips = screen.getAllByRole('button', { name: /^Open / })
    expect(chips).toHaveLength(2)
    expect(
      screen.getByRole('button', { name: 'Open Confidence intervals at Page 12' })
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Open Sampling error at Slide 3' })
    ).toBeInTheDocument()
    expect(chips[0]).toHaveTextContent('Page 12')
    expect(chips[1]).toHaveTextContent('Slide 3')
  })

  it('falls back to the filename when a passage has no title', () => {
    render(
      <CourseCitationCards
        courseId='statistics'
        events={events([source('kp_7', { title: '', filename: 'week-04.pdf' })])}
      />
    )

    expect(
      screen.getByRole('button', { name: 'Open week-04.pdf at Page 12' })
    ).toBeInTheDocument()
  })

  it('renders nothing without a course, without point_id, or without sources', () => {
    const bare = render(
      <CourseCitationCards courseId={null} events={events([source('kp_1')])} />
    )
    expect(bare.container).toBeEmptyDOMElement()

    const uncited = render(
      <CourseCitationCards
        courseId='statistics'
        events={events([{ title: 'No point id here', page: 4 }])}
      />
    )
    expect(uncited.container).toBeEmptyDOMElement()

    const empty = render(
      <CourseCitationCards
        courseId='statistics'
        events={[{ type: 'content', metadata: {} }]}
      />
    )
    expect(empty.container).toBeEmptyDOMElement()
  })

  it('opens the cited passage: quote from the server, text from the page', async () => {
    const user = userEvent.setup()
    render(
      <CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />
    )

    await user.click(screen.getByRole('button', { name: /Confidence intervals/ }))

    expect(api.readPointEvidence).toHaveBeenCalledWith('statistics', 'kp_1', { version: 'v1' })
    expect(api.getMaterialPage).toHaveBeenCalledWith('statistics', 'cm_1', 12)

    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(await within(dialog).findByText('lecture-03.pdf · Page 12')).toBeInTheDocument()
    expect(
      within(dialog).getByText('A 95% interval covers the true value in 95% of samples.')
    ).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Extracted text' }))
    expect(
      within(dialog).getByText('Sampling distribution of the mean, and why the interval widens.')
    ).toBeInTheDocument()

    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('holds the page back on a stale reading until the current file is asked for', async () => {
    const user = userEvent.setup()
    api.readPointEvidence.mockResolvedValue(
      reading({
        stale: true,
        reason: 'stale_evidence',
        version: 'v2',
        quote: 'A quote lifted from an older version of the file.',
      })
    )
    api.getMaterialPage.mockResolvedValue({ ...page(), version: 'v2' })
    render(
      <CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />
    )

    await user.click(screen.getByRole('button', { name: /Confidence intervals/ }))

    const dialog = await screen.findByRole('dialog')
    expect(
      within(dialog).getByText(
        'This quote no longer matches the stored file. Read the file again before relying on it.'
      )
    ).toBeInTheDocument()
    expect(
      within(dialog).queryByText('A quote lifted from an older version of the file.')
    ).not.toBeInTheDocument()
    expect(pdf.fetch).not.toHaveBeenCalled()
    expect(api.getMaterialPage).not.toHaveBeenCalled()
    expect(within(dialog).queryByRole('link', { name: 'Download original file' })).not.toBeInTheDocument()
    expect(
      within(dialog).queryByText(
        'Sampling distribution of the mean, and why the interval widens.'
      )
    ).not.toBeInTheDocument()

    await user.click(
      within(dialog).getByRole('button', { name: 'Read the current file (version v2)' })
    )

    expect(api.getMaterialPage).toHaveBeenCalledWith('statistics', 'cm_1', 12)
    expect(await within(dialog).findByText('Current version v2')).toBeInTheDocument()
    expect(within(dialog).getByRole('link', { name: 'Download original file' })).toHaveAttribute('href', expect.stringContaining('version=v2'))
    await user.click(within(dialog).getByRole('button', { name: 'Extracted text' }))
    expect(
      within(dialog).getByText('Sampling distribution of the mean, and why the interval widens.')
    ).toBeInTheDocument()
  })

  it('withholds the earlier quote when the version changes during the page read', async () => {
    const user = userEvent.setup()
    api.getMaterialPage.mockResolvedValue({ ...page(), version: 'v2' })
    render(<CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />)
    await user.click(screen.getByRole('button', { name: /Confidence intervals/ }))
    expect(await screen.findByRole('button', { name: 'Read the current file (version v2)' })).toBeInTheDocument()
    expect(screen.queryByText(reading().quote)).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Download original file' })).not.toBeInTheDocument()
  })

  it('shows the failure reason in place of the quote but keeps the page text', async () => {
    const user = userEvent.setup()
    api.readPointEvidence.mockRejectedValue(new Error('Knowledge point is gone.'))
    render(
      <CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />
    )

    await user.click(screen.getByRole('button', { name: /Confidence intervals/ }))

    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('Knowledge point is gone.')).toBeInTheDocument()
    expect(
      within(dialog).getByText('Sampling distribution of the mean, and why the interval widens.')
    ).toBeInTheDocument()
  })

  it('keeps out-of-course sentences under their own label', () => {
    render(
      <CourseCitationCards
        courseId='statistics'
        events={[
          { type: 'sources', metadata: { sources: [source('kp_1')] } },
          settled({
            ok: true,
            citations: [],
            supplements: ['Bootstrapping resamples the data; that trick is not in this file.'],
            gap: '',
          }),
        ]}
      />
    )

    expect(screen.getByText('Beyond the courseware')).toBeInTheDocument()
    expect(
      screen.getByText('Bootstrapping resamples the data; that trick is not in this file.')
    ).toBeInTheDocument()
  })

  it('renders nothing when the turn settled no citations, no supplement and no gap', () => {
    const clear = render(
      <CourseCitationCards
        courseId='statistics'
        events={[
          settled({ ok: true, citations: [], supplements: [], gap: '' }),
        ]}
      />
    )
    expect(clear.container).toBeEmptyDOMElement()
  })
  it('keeps the chips when a reload carries only the settled result', async () => {
    const user = userEvent.setup()
    render(
      <CourseCitationCards
        courseId='statistics'
        events={[
          settled({
            ok: true,
            gap: '',
            supplements: [],
            paragraphs_without_citation: 0,
            citations: [source('kp_1')],
          }),
        ]}
      />
    )

    const chip = screen.getByRole('button', { name: /Confidence intervals/ })
    await user.click(chip)

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('lecture-03.pdf · Page 12')).toBeInTheDocument()
    expect(
      within(dialog).getByText('A 95% interval covers the true value in 95% of samples.')
    ).toBeInTheDocument()
  })


  it('keeps one citation-card instance across optimistic id reconciliation', () => {
    const events = [{ type: 'result', turn_id: 'turn-1', metadata: {} }]

    expect(courseCitationInstanceKey('s1', 'c1', events, -4)).toBe(
      courseCitationInstanceKey('s1', 'c1', events, 42),
    )
    expect(courseCitationInstanceKey('s1', 'c1', [], -4)).not.toBe(
      courseCitationInstanceKey('s1', 'c1', [], 42),
    )
  })

  it('shows only the passages the answer kept, not everything the turn read', () => {
    render(
      <CourseCitationCards
        courseId='statistics'
        events={[
          {
            type: 'sources',
            metadata: {
              sources: [source('kp_1'), source('kp_2', { title: 'A passage it read and dropped' })],
            },
          },
          settled({
            ok: true,
            gap: '',
            supplements: [],
            paragraphs_without_citation: 0,
            citations: [source('kp_1')],
          }),
        ]}
      />
    )

    expect(screen.getAllByRole('button', { name: /^Open / })).toHaveLength(1)
    expect(screen.queryByText('A passage it read and dropped')).not.toBeInTheDocument()
  })

  it('highlights a verified visual quote at its appended code-point offset and warns to check the original', async () => {
    const quote = 'μ=100'
    const id = 'pg_12_5_abcdef123456'
    api.readPointEvidence.mockResolvedValue(reading({ point_id: id, quote,
      evidence: { page: 12, start: 5, end: 10, quote, ocr: true },
    }))
    api.getMaterialPage.mockResolvedValue(page({ text: '📊图表', visual_text: quote, visual_read: true }))
    render(<CourseCitationCards courseId="statistics" events={events([source(id)])} />)
    fireEvent.click(screen.getByRole('button', { name: /Confidence intervals/ }))
    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByRole('img', { name: 'Original PDF page 12' })).toBeVisible()
    expect(dialog.getByRole('note')).toHaveTextContent('Check this visual transcription')
    fireEvent.click(dialog.getByRole('button', { name: 'Extracted text' }))
    expect(dialog.getByTestId('citation-context').querySelector('mark')).toHaveTextContent(quote)
  })

  it('shows only the cited context with the hit highlighted and a page anchor on the original', async () => {
    const user = userEvent.setup()
    const quote = reading().quote
    const prefix = 'p'.repeat(100)
    const suffix = 's'.repeat(100)
    api.getMaterialPage.mockResolvedValue(page({ text: `${prefix}${quote}${suffix}`, images: 1 }))
    render(<CourseCitationCards courseId='statistics' events={events([source('kp_1')])} />)

    await user.click(screen.getByRole('button', { name: /Confidence intervals/ }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('img', { name: 'Original PDF page 12' })).toBeVisible()
    expect(dialog.querySelector('blockquote')).toHaveTextContent(quote)
    await user.click(within(dialog).getByRole('button', { name: 'Extracted text' }))
    const context = within(dialog).getByTestId('citation-context')
    expect(within(dialog).getByText(/images or charts on this page/)).toBeVisible()
    expect(context.querySelector('mark')).toHaveTextContent(quote)
    expect(context.textContent).toBe(`…${'p'.repeat(80)}${quote}${'s'.repeat(80)}…`)
    const download = within(dialog).getByRole('link', { name: 'Download original file' })
    expect(download).toHaveAttribute('href', expect.stringContaining('#page=12'))
  })

  it('moves to the previous and next citation in the same group', async () => {
    const user = userEvent.setup()
    api.readPointEvidence.mockImplementation((_course, pointId) => Promise.resolve(
      pointId === 'kp_2'
        ? reading({ point_id: 'kp_2', page: 3, quote: 'Second exact quote.' })
        : reading()
    ))
    api.getMaterialPage.mockImplementation((_course, _material, number) => Promise.resolve(page({
      text: number === 3 ? 'Second exact quote. Surrounding page.' : `${reading().quote} Surrounding page.`,
    })))
    render(<CourseCitationCards courseId='statistics' events={events([
      source('kp_1'), source('kp_2', { title: 'Sampling error', page: 3 }),
    ])} />)

    await user.click(screen.getByRole('button', { name: /Confidence intervals/ }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('1 / 2')).toBeInTheDocument()
    expect(await within(dialog).findByRole('img', { name: 'Original PDF page 12' })).toBeVisible()
    await user.click(within(dialog).getByRole('button', { name: 'Next citation' }))

    expect(await within(dialog).findByText('2 / 2')).toBeInTheDocument()
    expect(api.readPointEvidence).toHaveBeenLastCalledWith('statistics', 'kp_2', { version: 'v1' })
    expect((await within(dialog).findAllByText('Second exact quote.')).length).toBeGreaterThan(0)
    expect(await within(dialog).findByRole('img', { name: 'Original PDF page 3' })).toBeVisible()
    expect(pdf.fetch).toHaveBeenCalledTimes(1)
    expect(within(dialog).getByRole('button', { name: 'Next citation' })).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: 'Previous citation' }))
    expect(await within(dialog).findByText('1 / 2')).toBeInTheDocument()
  })


  it('locates a quote after non-BMP characters', () => {
    const quote = '<img src=x onerror=alert(1)> exact quote'
    const text = `😀😀 prefix ${quote} suffix`
    const start = Array.from(`😀😀 prefix `).length
    const end = start + Array.from(quote).length
    const context = citationQuoteContext(text, quote, [{ page: 1, start, end, quote, quote_hash: '', ocr: false }], 1)
    expect(context.hit).toBe(quote)
  })

})

it('opens only the settled source in an active workbench without a dialog', () => {
  const open = vi.fn()
  render(<CourseCitationCards courseId="statistics"
    events={[...events([source('old', { title: 'Draft source' })]), settled({ citations: [source('kp_1')] })]}
    studyNavigation={{ workspace: 'study', conversationHref: '/chat/S', navigate: vi.fn(), onOpenCitation: open }} />)
  expect(screen.queryByText('Draft source')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /Confidence intervals/ }))
  expect(open).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ pointId: 'kp_1', page: 12 }))
  expect(screen.queryByRole('dialog')).toBeNull()
})
