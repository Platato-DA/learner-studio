// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { activeWorkspaceId } from './workspace-scope'
import { fetchAuthStatus } from './auth'
import { recoveryPrincipal } from './recovery-principal'

export type WorkspaceDraft = {
  text: string
  attachments: { filename: string; base64?: string; mimeType?: string }[]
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
            // A repeat hand-off of the same page is idempotent. Different documents
            // can both have a page-1.jpg, so never discard a different image.
            const additions = draft.attachments.filter(file => !file.base64 || !prior?.attachments.some(
              existing => existing.filename === file.filename && existing.base64 === file.base64,
            ))
            if (prior && hasPrompt && !additions.length) return
            store.put(
              {
                text: hasPrompt ? priorText : [priorText, draft.text].filter(Boolean).join('\n\n'),
                attachments: [...(prior?.attachments ?? []), ...additions],
              },
              draftKey
            )
          } catch (error) {
            reject(error)
            tx.abort()
          }
        }
      } else if (draft.text || draft.attachments.length) store.put(draft, draftKey)
      else store.delete(draftKey)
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
      tx.oncomplete = () => resolve(request.result)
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
