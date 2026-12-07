'use client'

import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { scopedUrl } from '@/lib/workspace-scope'
import { downloadStudyFile, exportStudyBackup, previewStudyBackup, restoreStudyBackup, type StudyBackupPreview, type StudyBackupRestore } from '@/lib/study-backup-api'
import { buttonClass, primaryClass, inputClass, panelClass, StudyField } from './shared'

function BackupCounts({ counts }: { counts: Record<string, number> }) {
  const { t, i18n } = useTranslation()
  const labels: Record<string, string> = { exercises: 'Practice exercises', attempts: 'Practice attempts', notebooks: 'Notebooks', notes: 'Learning notes', records: 'Saved notes', manual_notes: 'Manual notes' }
  const taskLabels: Record<string, [string, string]> = {
    courses: ['Personal courses', '个人课程'],
    tasks: ['Learning tasks', '学习任务'],
    artifact_versions: ['Artifact versions', '产物版本'],
    task_sources: ['Saved task source references', '任务资料引用'],
    learner_doubts: ['Saved questions', '已记录的疑问'],
  }
  const items = Object.entries(counts).filter(([key, value]) => (key in labels || key in taskLabels) && typeof value === 'number')
  return <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">{items.map(([key, value]) => <div key={key} className="min-w-0 rounded-lg bg-[var(--muted)]/50 p-3"><dt className="break-words text-xs text-[var(--muted-foreground)]">{taskLabels[key]?.[i18n.language.startsWith('zh') ? 1 : 0] ?? t(labels[key])}</dt><dd className="mt-1 text-xl font-semibold tabular-nums">{value}</dd></div>)}</dl>
}
export function StudyBackupPanel({ workspace, canRestore = true }: { workspace: string; canRestore?: boolean }) {
  const { t, i18n } = useTranslation()
  const zh = i18n.language.startsWith('zh')
  const [preview, setPreview] = useState<StudyBackupPreview>()
  const [restored, setRestored] = useState<StudyBackupRestore>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [notice, setNotice] = useState<string>()
  const [name, setName] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const alive = useRef(true)
  const pending = useRef(false)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const begin = () => { if (pending.current) return false; pending.current = true; setBusy(true); setError(undefined); setNotice(undefined); return true }
  const end = () => { pending.current = false; if (alive.current) setBusy(false) }
  const exportPackage = async () => {
    if (!begin()) return
    try { const data = await exportStudyBackup(workspace); if (alive.current) { downloadStudyFile(data, `learning-data-${new Date().toISOString().slice(0, 10)}.zip`); setNotice(t('Learning data package downloaded. Keep it in a safe local folder.')) } }
    catch (err) { if (alive.current) setError(err instanceof Error ? err.message : String(err)) }
    finally { end() }
  }
  const inspect = async (file?: File) => {
    if (!canRestore || !file || !begin()) return
    setPreview(undefined); setRestored(undefined); setConfirmed(false)
    try {
      if (file.size > 50 * 1024 * 1024) throw new Error(t('Choose a backup package smaller than 50 MiB.'))
      const result = await previewStudyBackup(file, workspace)
      if (alive.current) setPreview(result)
    } catch (err) { if (alive.current) setError(err instanceof Error ? err.message : String(err)) }
    finally { end() }
  }
  const restore = async () => {
    if (!canRestore || !preview || !confirmed || !begin()) return
    try {
      const result = await restoreStudyBackup(preview.preview_token, name, workspace)
      if (alive.current) { setRestored(result); setNotice(t('Restored into a new workspace. Your current workspace is unchanged.')) }
    } catch (err) { if (alive.current) setError(err instanceof Error ? err.message : String(err)) }
    finally { end() }
  }
  return <section className={`${panelClass} space-y-5`} aria-labelledby="study-backup-title">
    <div><h2 id="study-backup-title" className="text-lg font-semibold">{t('Learning data backup')}</h2><p className="mt-2 text-sm leading-7 text-[var(--muted-foreground)]">{t('Back up saved exercises, answer history, review dates, notebooks, and their links. Original files and browser drafts are handled separately. Model credentials are excluded.')}</p></div>
    <p className="text-sm leading-7 text-[var(--muted-foreground)]">{zh ? '学习包还包含此工作区的个人课程、任务与产物历史、资料引用及已记录的疑问。学习页和相关会话留在原工作区。' : 'The package also includes this workspace’s personal courses, tasks, artifact history, source references and saved questions. Study pages and their conversations stay in the original workspace.'} <Link className="font-medium text-[var(--foreground)] underline underline-offset-4" href={scopedUrl('/studio/methods', workspace)}>{zh ? '前往学法单独导出学法卡' : 'Export your cards separately from Study Methods'}</Link></p>
    <button className={primaryClass} disabled={busy} type="button" onClick={() => void exportPackage()}>{busy ? t('Working…') : t('Download learning data package')}</button>
    {canRestore ? <div className="border-t border-[var(--border)] pt-5"><h3 className="font-semibold">{t('Restore a learning data package')}</h3><p className="mt-2 text-sm leading-7 text-[var(--muted-foreground)]">{t('Choose a local package to inspect its contents. Restoring creates a new learning workspace and keeps your current data.')}</p><label className="mt-3 studio-file-choice">{t('Choose learning data package')}<input className="sr-only" type="file" accept=".zip,application/zip" disabled={busy} onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; void inspect(file) }} /></label></div> : <p className="text-sm leading-7 text-[var(--muted-foreground)]">{zh ? '请在本地恢复工作区预览并恢复学习包。' : 'Preview and restore this package in a local recovery workspace.'}</p>}
    {canRestore && preview && <div className="space-y-4 rounded-lg border border-[var(--border)] p-4"><h3 className="font-semibold">{t('Package preview')}</h3>{preview.source && <p className="break-words text-sm leading-7">{t('Source')}: {preview.source.display_name}<span className="ml-2 text-xs text-[var(--muted-foreground)]">{new Date(preview.source.exported_at).toLocaleString(i18n.language)}</span></p>}<BackupCounts counts={preview.counts} /><p className="text-sm leading-7">{t('Original files are not included: this package preserves their references. Browser drafts need their separate draft file.')}</p>{preview.warnings.length > 0 && <div role="status" className="space-y-1 text-sm leading-7">{preview.warnings.map(warning => <p key={warning}>{zh && warning.startsWith('Saved tasks and artifact history') ? '已保存的任务和产物历史包含在内。会话关联、待确认建议、机构权限和用量记录单独管理。' : zh && warning.startsWith('Study pages stay') ? '学习页、原始资料和关联会话留在原工作区。请前往学法单独导出学法卡。' : t(warning)}</p>)}</div>}
      <StudyField label={t('New workspace name (optional)')}><input className={inputClass} value={name} maxLength={100} onChange={event => setName(event.target.value)} disabled={busy || Boolean(restored)} /></StudyField>
      {!restored && <><label className="flex min-h-11 items-start gap-3 text-sm leading-7"><input className="mt-2 shrink-0" type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)} />{t('I have reviewed this package and want to restore it into a new workspace.')}</label><button className={primaryClass} type="button" disabled={busy || !confirmed} onClick={() => void restore()}>{busy ? t('Working…') : t('Restore into new workspace')}</button></>}
    </div>}
    {restored && <div role="status" className="space-y-3 rounded-lg bg-[var(--muted)]/50 p-4"><p className="break-words font-semibold">{restored.display_name}</p><p className="text-sm leading-7">{t('Saved notes, exercises, and review dates are ready in the restored workspace. Reattach original files there when needed.')}</p><Link className={buttonClass} href={scopedUrl('/studio', restored.workspace_id)}>{t('Open restored workspace')}</Link></div>}
    {notice && <p role="status" className="text-sm leading-7">{notice}</p>}{error && <div role="alert" className="rounded-lg border border-[var(--destructive)]/40 p-3 text-sm leading-7"><p>{t('The data operation did not complete. Your existing workspace has been kept.')}</p><p className="break-words text-xs text-[var(--muted-foreground)]">{error}</p></div>}
  </section>
}
