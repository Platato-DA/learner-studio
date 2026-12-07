'use client'

import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { invalidateClientCache } from '@/lib/client-cache'
import { clearFailedSubmissionsForOwner } from '@/lib/failed-submissions'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { clearWorkspaceDrafts } from '@/lib/workspace-drafts'
import { apiFetch } from '@/shared/api/client'

// Keep inventory and confirmation on the primary workspace, even if settings
// was opened from a different workspace.
const INVENTORY_URL = '/api/learner/learning-data?dt_workspace='
const DELETE_URL = '/api/learner/learning-data/delete?dt_workspace='
const CONFIRM_WORD = 'delete'

type Surface = {
  key: string
  label: string
  unit: string
  count: number
  bytes: number
  present: boolean
  note: string
  detail?: {
    pages?: number
    readable_pages?: number
    files?: number
  }
}

type Excluded = { key: string; label: string; reason: string }

type Inventory = {
  workspace: string
  surfaces: Surface[]
  totals: { bytes: number; surfaces_present: number }
  excluded: Excluded[]
  deletable_scope: string[]
}

type DeleteResult = {
  changed: boolean
  deleted: Record<string, { count: number; bytes: number }>
  detached_resources: number
  tombstone: string
  note: string
}

/** Surfaces whose rows are counted, not measured: they free no disk bytes. */
const RECORD_KEYS = ['conversations', 'practice_review', 'learner_profile'] as const

function formatBytes(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return '0 B'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

function surfaceCount(surface: Surface, t: (key: string, values?: Record<string, unknown>) => string) {
  if (!surface.count) return t('Nothing stored')
  if (surface.key === 'course_materials' && surface.detail?.pages) {
    return t('{{value}} of {{total}} pages readable', {
      value: surface.detail.readable_pages ?? 0,
      total: surface.detail.pages,
    })
  }
  return t('{{value}} stored', { value: surface.count })
}

/**
 * The one place a student can delete the learning data this account derived.
 *
 * It opens with the inventory rather than a warning: the counts come from the
 * server, which counted the files on disk, so the range is a fact the student
 * can check before confirming. The delete stays disabled until the word is
 * typed, and the surfaces sent to the server are the ones it just reported —
 * the client never invents a scope.
 */
export function LearningDataDelete() {
  const { t } = useTranslation()
  const [inventory, setInventory] = useState<Inventory | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  const [armed, setArmed] = useState(false)
  const [typed, setTyped] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<DeleteResult | null>(null)
  const [refusal, setRefusal] = useState('')

  // `t` is deliberately absent from the deps: a translator that changes
  // identity on every render would restart this fetch in a loop. The failure
  // is stored as a flag and translated at render time instead.
  const load = useCallback(async (alive: () => boolean) => {
    setLoading(true)
    setLoadFailed(false)
    try {
      const response = await apiFetch(INVENTORY_URL, { cache: 'no-store', skipAuthRedirect: true })
      if (!response.ok) throw new Error(`inventory ${response.status}`)
      const body = (await response.json()) as Inventory
      if (alive()) setInventory(body)
    } catch {
      if (alive()) setLoadFailed(true)
    } finally {
      if (alive()) setLoading(false)
    }
  }, [])

  useEffect(() => {
    let live = true
    void load(() => live)
    return () => {
      live = false
    }
  }, [load])

  const matches = typed.trim() === CONFIRM_WORD
  const surfaces = inventory?.surfaces ?? []
  const freed = result
    ? Object.values(result.deleted).reduce((total, entry) => total + entry.bytes, 0)
    : 0

  async function submit() {
    if (!inventory || !matches || submitting) return
    const principalEpoch = recoveryPrincipalEpoch()
    setSubmitting(true)
    setRefusal('')
    try {
      const response = await apiFetch(DELETE_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm: typed.trim(), scope: inventory.deletable_scope }),
        skipAuthRedirect: true,
      })
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}))
        setRefusal(String(detail?.detail || response.status))
        return
      }
      const body = (await response.json()) as DeleteResult
      if (recoveryPrincipalEpoch() !== principalEpoch) return
      setResult(body)
      setArmed(false)
      setTyped('')
      // The server removed what it stored; these are the copies this browser
      // kept so a refresh would not lose them. They go after the receipt, so a
      // failed deletion leaves the drafts intact.
      invalidateClientCache('')
      if (inventory.deletable_scope.includes('conversations')) {
        clearFailedSubmissionsForOwner('')
        await clearWorkspaceDrafts('').catch(() => undefined)
      }
      await load(() => true)
    } catch {
      setRefusal(t('Could not reach the server.'))
    } finally {
      setSubmitting(false)
    }
  }

  // Records free no bytes, so they are named by count instead: a deletion that
  // wiped conversations must not read as "0 B freed, nothing happened".
  const recordReceipt = result
    ? RECORD_KEYS.filter(key => (result.deleted[key]?.count ?? 0) > 0)
        .map(key =>
          key === 'learner_profile'
            ? t('Profile cleared')
            : t('{{value}} removed from {{surface}}', {
                value: result.deleted[key].count,
                surface: key === 'conversations' ? t('conversations') : t('the review schedule'),
              }),
        )
        .join(' · ')
    : ''

  return (
    <section
      aria-labelledby="learning-data-delete-title"
      className="mb-6 rounded-xl border border-[var(--border)] px-4 py-4"
    >
      <h2 id="learning-data-delete-title" className="text-sm font-medium">
        {t('Delete learning data in the default workspace')}
      </h2>
      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
        {t(
          'Permanently removes the records listed below from the default workspace, plus the listed account preferences.',
        )}
      </p>

      {loading && (
        <p role="status" className="mt-3 text-xs text-[var(--muted-foreground)]">
          {t('Reading what is stored…')}
        </p>
      )}

      {loadFailed && (
        <div role="alert" className="mt-3 flex items-center justify-between gap-3 text-xs text-[var(--destructive)]">
          <span>{t('Could not read what is stored.')}</span>
          <button type="button" onClick={() => void load(() => true)} className="font-medium underline">
            {t('Try again')}
          </button>
        </div>
      )}

      {inventory && (
        <>
          <h3 className="mt-4 text-xs font-medium">{t('What is stored')}</h3>
          <dl className="mt-2 space-y-1.5">
            {surfaces.map(surface => (
              <div key={surface.key} className="flex flex-wrap items-baseline justify-between gap-x-4">
                <dt className="text-xs">{t(surface.label)}</dt>
                <dd className="text-xs tabular-nums text-[var(--muted-foreground)]">
                  {surfaceCount(surface, t)}
                  {surface.bytes > 0 && (
                    <span className="ml-2">{t('{{size}} on disk', { size: formatBytes(surface.bytes) })}</span>
                  )}
                </dd>
              </div>
            ))}
          </dl>
          <p className="mt-2 text-xs tabular-nums text-[var(--muted-foreground)]">
            {t('{{size}} on disk', { size: formatBytes(inventory.totals.bytes) })}
          </p>

          <h3 className="mt-4 text-xs font-medium">{t('Not deleted by this action')}</h3>
          <ul className="mt-2 space-y-1">
            {inventory.excluded.map(item => (
              <li key={item.key} className="text-xs text-[var(--muted-foreground)]">
                <span className="text-[var(--foreground)]">{t(item.label)}</span>
                {' — '}
                {t(item.reason)}
              </li>
            ))}
          </ul>

          {result && (
            <div role="status" className="mt-4 text-xs text-[var(--muted-foreground)]">
              <p>
                {result.changed
                  ? t('Deleted. {{size}} freed; a record of this deletion was saved.', {
                      size: formatBytes(freed),
                    })
                  : t('Nothing was left to remove.')}
              </p>
              {recordReceipt && <p className="mt-1">{recordReceipt}</p>}
            </div>
          )}

          {refusal && (
            <div role="alert" className="mt-3 text-xs text-[var(--destructive)]">
              <p>{t('The deletion was refused.')}</p>
              <p className="mt-1 break-words">{refusal}</p>
            </div>
          )}

          {!armed ? (
            <button
              type="button"
              onClick={() => {
                setArmed(true)
                setResult(null)
              }}
              className="mt-4 rounded-lg border border-[var(--border)] px-3 py-1.5 text-xs font-medium hover:bg-[var(--muted)]"
            >
              {t('Delete my learning data')}
            </button>
          ) : (
            <div className="mt-4 rounded-lg border border-[var(--destructive)]/40 px-3 py-3">
              <label htmlFor="learning-data-confirm" className="text-xs font-medium">
                {t('Type {{word}} to confirm', { word: CONFIRM_WORD })}
              </label>
              <input
                id="learning-data-confirm"
                value={typed}
                autoComplete="off"
                spellCheck={false}
                onChange={event => setTyped(event.target.value)}
                aria-describedby="learning-data-confirm-hint"
                className="mt-2 w-40 rounded-md border border-[var(--border)] bg-transparent px-2 py-1 text-xs"
              />
              <p id="learning-data-confirm-hint" className="mt-1 text-xs text-[var(--muted-foreground)]">
                {t('This cannot be undone.')}
              </p>
              <div className="mt-3 flex items-center gap-2">
                <button
                  type="button"
                  disabled={!matches || submitting}
                  onClick={() => void submit()}
                  className="rounded-lg bg-[var(--destructive)] px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40"
                >
                  {submitting ? t('Deleting…') : t('Delete permanently')}
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => {
                    setArmed(false)
                    setTyped('')
                  }}
                  className="rounded-lg px-3 py-1.5 text-xs hover:bg-[var(--muted)]"
                >
                  {t('Cancel')}
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  )
}

export default LearningDataDelete
