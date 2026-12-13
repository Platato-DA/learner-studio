// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { activeWorkspaceId } from './workspace-scope'
import { fetchAuthStatus } from './auth'
import { recoveryPrincipal } from './recovery-principal'

export type WorkspaceDraft = {
  text: string
  attachments: { filename: string; base64?: string; mimeType?: string }[]
}

// Material page snapshots are memory-only. Their JPEG base64 never enters
// IndexedDB: within the session the in-memory copy still restores the image
// for the current turn, but after a refresh only the stripped record remains,
// so a stale page image cannot be sent against a document that may have
// changed. Ordinary user image attachments keep persisting in full.
const PAGE_IMAGE = /^page-\d+\.jpg$/
const sessionPageImages = new Map<string, Map<string, string>>()

function stripPageImages(draft: WorkspaceDraft): WorkspaceDraft {
  if (!draft.attachments.some(file => PAGE_IMAGE.test(file.filename) && file.base64)) return draft
  return {
    ...draft,
    attachments: draft.attachments.map(file => (
      PAGE_IMAGE.test(file.filename) && file.base64
        ? { filename: file.filename, mimeType: file.mimeType }
        : file
    )),
  }
}

/** Mirror the base64 a write carries into session memory, keyed by the draft's
   page-image filenames. Entries a draft no longer carries drop out, so a
   removed attachment cannot resurrect, and a replaced page keeps only the
   newest image. */
function rememberPageImages(draftKey: string, attachments: WorkspaceDraft['attachments']): void {
  const images = new Map<string, string>()
  for (const file of attachments) {
    if (!PAGE_IMAGE.test(file.filename)) continue
    const base64 = file.base64 ?? sessionPageImages.get(draftKey)?.get(file.filename)
    if (base64) images.set(file.filename, base64)
  }
  if (images.size) sessionPageImages.set(draftKey, images)
  else sessionPageImages.delete(draftKey)
}

function restorePageImages(draftKey: string, draft: WorkspaceDraft | undefined): WorkspaceDraft | undefined {
  const images = sessionPageImages.get(draftKey)
  if (!draft || !images?.size) return draft
  for (const file of draft.attachments) {
    if (!file.base64 && images.has(file.filename)) file.base64 = images.get(file.filename)
  }
  return draft
}
async function key(
  workspaceId = activeWorkspaceId(),
  pathname = window.location.pathname
): Promise<string> {
  const location = `${workspaceId}:${pathname}`
  // The resolved principal already names the owner — the same mapping
  // clearWorkspaceDrafts uses — so a draft saves offline as well as online.
  // Only an unresolved identity (a cold start before the first status answer)
  // needs the network round-trip at all.
  const principal = recoveryPrincipal()
  if (principal) {
    return `${principal.startsWith('user:') ? principal.slice(5) : 'local-admin'}:${location}`
  }
  const status = await fetchAuthStatus()
  if (!status || (status.enabled && (!status.authenticated || !status.user_id)))
    throw new Error('Account identity is unavailable for saving drafts.')
  return `${status.user_id || 'local-admin'}:${location}`
}

async function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('deeptutor-workspace-drafts', 1)
    request.onupgradeneeded = () => request.result.createObjectStore('drafts')
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

export async function saveWorkspaceDraft(
  draft: WorkspaceDraft,
  workspaceId?: string,
  pathname?: string,
  options: { append?: boolean; seed?: boolean; assertCurrent?: () => void } = {}
): Promise<void> {
  const draftKey = await key(workspaceId, pathname)
  options.assertCurrent?.()
  const db = await database()
  try {
    options.assertCurrent?.()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction('drafts', 'readwrite')
      const store = tx.objectStore('drafts')
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
      tx.onabort = () => reject(tx.error)
      if (options.append || options.seed) {
        // A hand-off may arrive from another tab. Preserve an existing card draft atomically.
        const previous = store.get(draftKey)
        previous.onsuccess = () => {
          try {
            options.assertCurrent?.()
            const prior = previous.result as WorkspaceDraft | undefined
            if (options.seed && (prior?.text || prior?.attachments.length)) return
            // The composer textarea normalizes source line endings when a learner edits the draft.
            const priorText = prior?.text ?? ''
            const hasPrompt = options.append && priorText.replace(/\r\n?/g, '\n')
              .includes(draft.text.replace(/\r\n?/g, '\n'))
            // A repeat hand-off of the same page is idempotent. Page snapshots
            // persist without their base64, so content comparison cannot tell
            // them apart: the newest click replaces the same-named snapshot
            // rather than accumulating base64-less duplicates.
            const incomingPages = new Set(draft.attachments
              .filter(file => PAGE_IMAGE.test(file.filename))
              .map(file => file.filename))
            const kept = (prior?.attachments ?? []).filter(existing => !(
              PAGE_IMAGE.test(existing.filename) && incomingPages.has(existing.filename)
            ))
            const additions = draft.attachments.filter(file => (
              PAGE_IMAGE.test(file.filename) || !file.base64 || !prior?.attachments.some(
                existing => existing.filename === file.filename && existing.base64 === file.base64,
              )
            ))
            if (prior && hasPrompt && !additions.length) return
            const merged = {
              text: hasPrompt ? priorText : [priorText, draft.text].filter(Boolean).join('\n\n'),
              attachments: [...kept, ...additions],
            }
            rememberPageImages(draftKey, merged.attachments)
            store.put(stripPageImages(merged), draftKey)
          } catch (error) {
            reject(error)
            tx.abort()
          }
        }
      } else if (draft.text || draft.attachments.length) {
        rememberPageImages(draftKey, draft.attachments)
        store.put(stripPageImages(draft), draftKey)
      } else {
        sessionPageImages.delete(draftKey)
        store.delete(draftKey)
      }
    })
  } finally {
    db.close()
  }
}

export async function readWorkspaceDraft(
  workspaceId?: string,
  pathname?: string
): Promise<WorkspaceDraft | undefined> {
  const draftKey = await key(workspaceId, pathname)
  const db = await database()
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('drafts', 'readonly')
      const store = tx.objectStore('drafts')
      const request = store.get(draftKey)
      tx.oncomplete = () => resolve(restorePageImages(draftKey, request.result))
      tx.onerror = () => reject(tx.error)
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}

/** Move the current unsent message with an explicit composer assignment. */
export async function transferWorkspaceDraft(destination: string): Promise<void> {
  const source = activeWorkspaceId()
  if (source === destination) return
  const draft = await readWorkspaceDraft()
  if (!draft || (!draft.text && !draft.attachments.length)) return
  const prior = await readWorkspaceDraft(destination, '/chat')
  await saveWorkspaceDraft(
    {
      text: [prior?.text, draft.text].filter(Boolean).join('\n\n'),
      attachments: [...(prior?.attachments || []), ...draft.attachments],
    },
    destination,
    '/chat'
  )
  await saveWorkspaceDraft({ text: '', attachments: [] })
}

/**
 * Drop the drafts this account left behind in the browser.
 *
 * Called after the server confirms a learning-data deletion: a draft is a copy
 * of what was typed, so keeping it would leave the deleted words recoverable on
 * this device. The owner comes from the already-resolved principal rather than
 * a status request, so this never races the deletion's own refresh. Other
 * accounts on the same browser keep their own keys.
 */
export async function clearWorkspaceDrafts(workspaceId?: string): Promise<void> {
  if (typeof indexedDB === 'undefined') return
  const principal = recoveryPrincipal()
  if (principal === null) return
  const owner = `${principal.startsWith('user:') ? principal.slice(5) : 'local-admin'}:`
  const prefix = workspaceId === undefined ? owner : `${owner}${workspaceId}:`
  for (const draftKey of sessionPageImages.keys()) {
    if (draftKey.startsWith(prefix)) sessionPageImages.delete(draftKey)
  }
  const db = await database()
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction('drafts', 'readwrite')
      const store = tx.objectStore('drafts')
      const request = store.openKeyCursor()
      request.onsuccess = () => {
        const cursor = request.result
        if (!cursor) return
        if (String(cursor.key).startsWith(prefix)) store.delete(cursor.key)
        cursor.continue()
      }
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}
