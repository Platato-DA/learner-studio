import { randomUuid } from './random-uuid'
import { saveWorkspaceDraft } from './workspace-drafts'

/** A question brought from another page owns its own draft, including across Back and reload. */
export async function questionDraftHref(href: string, text: string, workspace: string, assertCurrent: () => void) {
  const url = new URL(href, location.origin)
  const id = randomUuid()
  await saveWorkspaceDraft({ text, attachments: [] }, workspace, questionDraftSlot(id), { assertCurrent })
  assertCurrent()
  url.searchParams.set('draft', id)
  return url.pathname + url.search + url.hash
}

export function questionDraftSlot(id: string | null) {
  return id?.length === 36 && /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(id) ? `/question-draft/${id}` : undefined
}
