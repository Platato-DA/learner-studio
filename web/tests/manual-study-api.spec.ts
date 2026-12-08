import { expect, it, vi } from 'vitest'
import { getManualSummary, listManualAttempts, ManualStudyError, saveManualAttempt, saveManualNote } from '@/lib/manual-study-api'
import { capabilityForPath } from '@/lib/capability-routes'
import { PRIMARY_NAV } from '@/components/sidebar/nav-entries'

const transport = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/lib/api', () => ({ apiFetch: transport.fetch }))
const ok = (data: unknown) => ({ ok: true, json: async () => data })

it('manual study requires no model while other learning routes retain their model gate', () => {
  expect(capabilityForPath('/learning/today')).toBeNull()
  expect(capabilityForPath('/learning/mastery')).toBe('llm')
  expect(capabilityForPath('/learning/today-other')).toBe('llm')
  // The studio home replaced the /learning/today nav entry; exactly one Today
  // destination exists and it stays ungated.
  const todayRows = PRIMARY_NAV.filter(row => row.href === '/studio' || row.href === '/learning/today')
  expect(todayRows).toHaveLength(1)
  expect(todayRows[0].href).toBe('/studio')
  expect(todayRows[0].requires).toBeUndefined()
})

it('captures workspace and time zone explicitly and sends immutable request IDs with expected exercise revision', async () => {
  transport.fetch.mockResolvedValue(ok({}))
  await getManualSummary('America/New_York', 'scope a')
  expect(transport.fetch.mock.calls[0][0]).toBe('/api/manual-study/summary?timezone=America%2FNew_York&dt_workspace=scope+a')
  await listManualAttempts('exercise a', 'scope a', 20)
  const history = new URL(transport.fetch.mock.calls[1][0], 'http://local')
  expect(history.searchParams.get('exercise_id')).toBe('exercise a')
  expect(history.searchParams.get('offset')).toBe('20')
  const input = { request_id: crypto.randomUUID(), exercise_id: crypto.randomUUID(), expected_revision: 3, topic: '', question: 'Q', answer: 'A', reflection: 'R', rating: 'hard' as const }
  await saveManualAttempt(input, 'scope a')
  expect(JSON.parse(transport.fetch.mock.calls[2][1].body)).toEqual(input)
})

it('requires an explicit notebook receipt and never uses AI summary endpoints', async () => {
  const input = { requestId: crypto.randomUUID(), notebookId: 'native', title: 'Title', output: '# Human note', topic: 'Music', containsAiContent: false }
  transport.fetch.mockResolvedValueOnce(ok({ record: { id: 'r1' }, added_to_notebooks: [] }))
  await expect(saveManualNote(input, 'w')).rejects.toThrow(/not confirmed/)
  transport.fetch.mockResolvedValueOnce(ok({ record: { id: 'r1', type: 'manual', revision: 1 }, added_to_notebooks: ['native'] }))
  await expect(saveManualNote(input, 'w')).resolves.toMatchObject({ id: 'r1', revision: 1 })
  const [url, init] = transport.fetch.mock.calls[0]
  expect(url).toBe('/api/notebooks/actions/add-record?dt_workspace=w')
  expect(JSON.parse(init.body)).toMatchObject({ record_type: 'manual', client_request_id: input.requestId, user_query: '', notebook_ids: ['native'], metadata: { topic: 'Music', authorship: 'human', contains_ai_content: false } })
  expect(url).not.toContain('with-summary')
})

it('edits the native record with its revision and reports 409 without retrying', async () => {
  transport.fetch.mockResolvedValue({ ok: false, status: 409, json: async () => ({ detail: 'new version' }) })
  await expect(saveManualNote({ requestId: crypto.randomUUID(), notebookId: 'n', recordId: 'r', expectedRevision: 2, title: 'T', output: 'Body', topic: '', containsAiContent: true }, 'w')).rejects.toMatchObject({ status: 409 })
  expect(transport.fetch).toHaveBeenCalledTimes(1)
  expect(JSON.parse(transport.fetch.mock.calls[0][1].body)).toMatchObject({ expected_revision: 2 })
  expect(new ManualStudyError(409, 'changed')).toBeInstanceOf(Error)
})
