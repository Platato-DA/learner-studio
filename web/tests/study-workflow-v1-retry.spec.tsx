import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { PracticeEditor } from '@/components/manual-study/ManualPractice'
import { NoteEditor } from '@/components/manual-study/ManualNotes'
import { manualDraftKey } from '@/lib/manual-study-drafts'

const api = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/lib/api', () => ({ apiFetch: api.fetch }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'en' } }) }))
vi.mock('next/link', () => ({ default: ({ href, children }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a href={href}>{children}</a> }))
const requestId = '11111111-1111-4111-8111-111111111111'
it('cold-loads a real v1 attempt envelope and serializes the original payload with the same UUID and no new empty fields', async () => {
  const identity = { account: 'compat:attempt', workspace: 'w', kind: 'attempt' as const }
  const data = { topic: '自由主题', question: 'Original question', answer: 'Original answer', reflection: '', rating: 'good' }
  localStorage.setItem(manualDraftKey(identity), JSON.stringify({ version: 1, requestId, updatedAt: 1, data }))
  api.fetch.mockResolvedValue({ ok: false, status: 503, json: async () => ({ detail: 'offline' }) })
  render(<PracticeEditor identity={identity} onDone={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Save practice' }))
  await waitFor(() => expect(api.fetch).toHaveBeenCalledTimes(1))
  const body = JSON.parse(api.fetch.mock.calls[0][1].body)
  expect(body).toEqual({ request_id: requestId, ...data })
  expect(body).not.toHaveProperty('tags')
  expect(body).not.toHaveProperty('sources')
  await screen.findByRole('alert')
})
it('cold-loads a v1 note creation retry with exactly its original metadata and request UUID', async () => {
  const identity = { account: 'compat:note', workspace: 'w', kind: 'note' as const, notebook: 'n' }
  const data = { topic: '自由主题', title: 'Original title', output: 'Original note', containsAiContent: false, notebookId: 'n' }
  localStorage.setItem(manualDraftKey(identity), JSON.stringify({ version: 1, requestId, updatedAt: 1, data }))
  api.fetch.mockResolvedValue({ ok: false, status: 503, json: async () => ({ detail: 'offline' }) })
  render(<NoteEditor identity={identity} notebook={{ id: 'n', name: 'N' }} onDone={vi.fn()} onChangeNotebook={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Save learning note' }))
  await waitFor(() => expect(api.fetch).toHaveBeenCalledTimes(1))
  expect(JSON.parse(api.fetch.mock.calls[0][1].body)).toEqual({ record_type: 'manual', client_request_id: requestId, title: data.title, summary: data.title, user_query: '', output: data.output,
    metadata: { topic: data.topic, contains_ai_content: false, authorship: 'human' }, notebook_ids: ['n'] })
  await screen.findByRole('alert')
})
