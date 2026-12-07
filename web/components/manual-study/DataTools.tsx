'use client'

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { exportStudyDrafts, previewStudyDraftImport, importStudyDrafts, type DraftIdentity } from '@/lib/manual-study-drafts'
import { downloadStudyFile } from '@/lib/study-backup-api'
import { StudyBackupPanel } from './StudyBackupPanel'
import { buttonClass, primaryClass, panelClass } from './shared'

export function DataTools({ identity, onDone }: { identity: DraftIdentity; onDone: () => void }) {
  const { t } = useTranslation()
  const [candidate, setCandidate] = useState<ReturnType<typeof previewStudyDraftImport>>()
  const [error, setError] = useState<string>()
  const [notice, setNotice] = useState<string>()
  const [busy, setBusy] = useState(false)
  const exportDrafts = () => {
    try { const document = exportStudyDrafts(identity); downloadStudyFile(new Blob([JSON.stringify(document, null, 2)], { type: 'application/json;charset=utf-8' }), `learning-drafts-${new Date().toISOString().slice(0, 10)}.json`); setNotice(t('Draft file downloaded. It contains only drafts from this account and workspace.')); setError(undefined) }
    catch (err) { setError(err instanceof Error ? t(err.message) : String(err)) }
  }
  const inspectDrafts = async (file?: File) => {
    if (!file || busy) return
    setBusy(true); setError(undefined); setNotice(undefined); setCandidate(undefined)
    try { if (file.size > 8 * 1024 * 1024) throw new Error(t('Choose a draft file smaller than 8 MiB.')); setCandidate(previewStudyDraftImport(JSON.parse(await file.text()), identity)) }
    catch (err) { setError(err instanceof SyntaxError ? t('Invalid draft document.') : err instanceof Error ? t(err.message) : String(err)) }
    finally { setBusy(false) }
  }
  const importDrafts = () => {
    if (!candidate) return
    try {
      const result = importStudyDrafts(candidate.document, identity)
      setCandidate(undefined)
      setNotice(t('Imported {{imported}} drafts; kept {{skipped}} existing drafts.', { imported: result.imported, skipped: result.skipped }))
      if (result.volatile) setError(t('Some imported text is only in this page because browser storage is unavailable. Copy it before leaving.'))
    } catch (err) { setError(err instanceof Error ? t(err.message) : String(err)) }
  }
  return <div className="space-y-6"><StudyBackupPanel workspace={identity.workspace} canRestore={identity.account === 'single-user'} />
    <section className={`${panelClass} space-y-4`} aria-labelledby="study-drafts-title"><div><h2 id="study-drafts-title" className="text-lg font-semibold">{t('Browser draft files')}</h2><p className="mt-2 text-sm leading-7 text-[var(--muted-foreground)]">{t('Unsaved drafts live in this browser. Export them separately. Draft files can be imported only into the same verified account and workspace; existing drafts are kept.')}</p></div><button className={buttonClass} type="button" onClick={exportDrafts}>{t('Download browser drafts')}</button>
      <label className="studio-file-choice">{t('Choose browser draft file')}<input type="file" accept=".json,application/json" className="sr-only" disabled={busy} onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; void inspectDrafts(file) }} /></label>
      {candidate && <div className="space-y-3 rounded-lg border border-[var(--border)] p-3"><p className="text-sm">{t('{{count}} drafts found; {{conflicts}} already exist and will be kept.', { count: candidate.count, conflicts: candidate.conflicts })}</p><ul className="max-h-64 space-y-2 overflow-y-auto text-sm">{candidate.items.map((item, index) => <li key={index} className="break-words">{item.entry.data.title || item.entry.data.question || t('Untitled draft')}</li>)}</ul><button className={primaryClass} type="button" disabled={busy || candidate.count === 0} onClick={importDrafts}>{t('Import drafts without replacing existing text')}</button></div>}
      {notice && <p role="status" className="text-sm leading-7">{notice}</p>}{error && <p role="alert" className="break-words text-sm leading-7 text-[var(--destructive)]">{error}</p>}
    </section><button className={buttonClass} type="button" onClick={onDone}>{t('Back to today')}</button>
  </div>
}
