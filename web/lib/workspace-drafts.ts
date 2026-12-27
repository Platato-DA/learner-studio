// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { activeWorkspaceId } from './workspace-scope'
import { fetchAuthStatus } from './auth'
import { clearCourseValues } from './course-recovery'
import { recoveryPrincipal } from './recovery-principal'
import { randomUuid } from './random-uuid'

export type CoursePageSnapshot = {
  kind: 'course_page_snapshot'
  courseId: string
  materialId: string
  version: string
  page: number
  snapshotId: string
}

export type WorkspaceDraftAttachment = {
  filename: string
  base64?: string
  mimeType?: string
  source?: CoursePageSnapshot
}

export type CoursePageAttachment = WorkspaceDraftAttachment & { source: CoursePageSnapshot; base64: string }

export type WorkspaceDraft = {
  text: string
  attachments: WorkspaceDraftAttachment[]
}

// Each editor owns its own version. Missing records and pre-version drafts
// are distinct, and a failed transaction never advances the editor's view.
export type WorkspaceDraftVersion = { key?: string; revision?: string | null }
type StoredDraft = WorkspaceDraft & { revision?: string }

function revisionOf(draft: StoredDraft | undefined) {
  return draft ? draft.revision ?? null : undefined
}

// JPEG bytes live only in the tab which fetched this exact snapshot. A
// different tab may have committed a new image under the same draft key.
const sessionPageImages = new Map<string, Map<string, string>>()

function snapshotKey(source: CoursePageSnapshot) {
  return JSON.stringify([source.snapshotId, source.courseId, source.materialId, source.version, source.page])
}

function samePage(a: CoursePageSnapshot, b: CoursePageSnapshot) {
  return a.courseId === b.courseId && a.materialId === b.materialId && a.version === b.version && a.page === b.page
}

function restorePageImages(draftKey: string, draft: WorkspaceDraft | undefined): WorkspaceDraft | undefined {
  const images = sessionPageImages.get(draftKey)
  if (!draft || !images?.size) return draft
  for (const file of draft.attachments) {
    if (file.source?.kind !== 'course_page_snapshot') continue
    const base64 = images.get(snapshotKey(file.source))
    if (base64) file.base64 = base64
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
  options: { append?: boolean; seed?: boolean; assertCurrent?: () => void; version?: WorkspaceDraftVersion } = {}
): Promise<void> {
  const expected = options.version && { ...options.version }
  const draftKey = await key(workspaceId, pathname)
  options.assertCurrent?.()
  const db = await database()
  try {
    options.assertCurrent?.()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction('drafts', 'readwrite')
      const store = tx.objectStore('drafts')
      // Stage the memory update alongside the IDB write. A successful put
      // can still be rolled back, and a seed may not write anything at all.
      let nextImages: Map<string, string> | undefined
      let revision: string | undefined
      const write = (value: WorkspaceDraft) => {
        const images = new Map<string, string>()
        const attachments = value.attachments.map(file => {
          const source = file.source
          if (source?.kind !== 'course_page_snapshot') return file
          const id = snapshotKey(source)
          const base64 = file.base64 ?? sessionPageImages.get(draftKey)?.get(id)
          if (base64) images.set(id, base64)
          return { filename: file.filename, mimeType: file.mimeType, source }
        })
        if (value.text || attachments.length) {
          revision = randomUuid()
          store.put({ text: value.text, attachments, revision }, draftKey)
        } else store.delete(draftKey)
        nextImages = images
      }
      tx.oncomplete = () => {
        if (nextImages && options.version) options.version.revision = revision
        if (nextImages?.size) sessionPageImages.set(draftKey, nextImages)
        else if (nextImages) sessionPageImages.delete(draftKey)
        resolve()
      }
      tx.onerror = () => reject(tx.error)
      tx.onabort = () => reject(tx.error)
      if (options.append || options.seed || expected) {
        // A hand-off may arrive from another tab. Preserve an existing card draft atomically.
        const previous = store.get(draftKey)
        previous.onsuccess = () => {
          try {
            options.assertCurrent?.()
            const prior = previous.result as StoredDraft | undefined
            if (expected && (expected.key !== draftKey || expected.revision !== revisionOf(prior))) {
              reject(new DOMException('The draft changed in another tab.', 'VersionError'))
              return
            }
            if (!options.append && !options.seed) return write(draft)
            if (options.seed && (prior?.text || prior?.attachments.length)) return
            // The composer textarea normalizes source line endings when a learner edits the draft.
            const priorText = prior?.text ?? ''
            const hasPrompt = options.append && priorText.replace(/\r\n?/g, '\n')
              .includes(draft.text.replace(/\r\n?/g, '\n'))
            // A repeated page hand-off replaces only that page/version.
            // User uploads are content-deduplicated independently of snapshots.
            const incoming = draft.attachments.flatMap(file =>
              file.source?.kind === 'course_page_snapshot' ? [file.source] : [])
            const kept = (prior?.attachments ?? []).filter(({ source }) =>
              source?.kind !== 'course_page_snapshot' || !incoming.some(page => samePage(source, page)))
            const additions = draft.attachments.filter(file =>
              file.source || !file.base64 || !kept.some(existing =>
                !existing.source && existing.filename === file.filename && existing.base64 === file.base64))
            if (prior && hasPrompt && !additions.length) return
            write({
              text: hasPrompt ? priorText : [priorText, draft.text].filter(Boolean).join('\n\n'),
              attachments: [...kept, ...additions],
            })
          } catch (error) {
            reject(error)
            tx.abort()
          }
        }
      } else {
        write(draft)
      }
    })
  } finally {
    db.close()
  }
}

export async function readWorkspaceDraft(
  workspaceId?: string,
  pathname?: string,
  version?: WorkspaceDraftVersion
): Promise<WorkspaceDraft | undefined> {
  const draftKey = await key(workspaceId, pathname)
  const db = await database()
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('drafts', 'readonly')
      const store = tx.objectStore('drafts')
      const request = store.get(draftKey)
      tx.oncomplete = () => {
        const stored = request.result as StoredDraft | undefined
        if (version) {
          version.key = draftKey
          version.revision = revisionOf(stored)
        }
        resolve(restorePageImages(draftKey, stored && { text: stored.text, attachments: stored.attachments }))
      }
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
  const sourceVersion = {}
  const destinationVersion = {}
  const draft = await readWorkspaceDraft(source, undefined, sourceVersion)
  if (!draft || (!draft.text && !draft.attachments.length)) return
  const prior = await readWorkspaceDraft(destination, '/chat', destinationVersion)
  await saveWorkspaceDraft(
    {
      text: [prior?.text, draft.text].filter(Boolean).join('\n\n'),
      attachments: [...(prior?.attachments || []), ...draft.attachments],
    },
    destination,
    '/chat',
    { version: destinationVersion }
  )
  await saveWorkspaceDraft({ text: '', attachments: [] }, source, undefined, { version: sourceVersion })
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
  clearCourseValues(...(workspaceId === undefined ? [] : [workspaceId]))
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
      tx.oncomplete = () => {
        for (const draftKey of sessionPageImages.keys()) {
          if (draftKey.startsWith(prefix)) sessionPageImages.delete(draftKey)
        }
        resolve()
      }
      tx.onerror = () => reject(tx.error)
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}
