'use client'

import { useEffect, useState } from 'react'
import { ApiError } from '@/shared/api/errors'
import Modal from '@/components/common/Modal'
import { listRemovedCourseMaterials, restoreCourseMaterial, type CourseMaterial } from '@/lib/course-materials-api'
import { secondaryClass } from './shared'
import { useSpaceCopy } from './space-copy'

export function RemovedCourseMaterials({ courseId, lastRemoved, onRestore }: {
  courseId: string
  lastRemoved: CourseMaterial | null
  onRestore: (material: CourseMaterial) => void
}) {
  const { copy } = useSpaceCopy()
  const [open, setOpen] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [items, setItems] = useState<CourseMaterial[] | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [restoreError, setRestoreError] = useState('')
  const [restoring, setRestoring] = useState<string | null>(null)
  const title = copy('已移除的课件', 'Removed materials')

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setLoadError(false)
    setItems(null)
    void listRemovedCourseMaterials(courseId, controller.signal).then(rows => {
      if (!controller.signal.aborted) setItems(rows)
    }).catch(() => { if (!controller.signal.aborted) setLoadError(true) })
    return () => controller.abort()
  }, [courseId, open, attempt])

  async function restore(id: string) {
    if (restoring) return
    setRestoring(id)
    setRestoreError('')
    try {
      const material = await restoreCourseMaterial(courseId, id)
      setOpen(false)
      onRestore(material)
    } catch (error) {
      const code = error instanceof ApiError ? error.code : ''
      setRestoreError(code === 'restore_read_stopping'
        ? copy('上一次读取正在停止，请稍后重试。', 'The previous read is stopping. Try again in a moment.')
        : code === 'restore_duplicate_original'
          ? copy('课程中已有相同原件，可返回课件列表查看。', 'This original is already in the course. Open it from the materials list.')
          : copy('暂时无法恢复这份课件，请重试。', 'This material could not be restored. Try again.'))
    } finally {
      setRestoring(null)
    }
  }

  const error = restoreError && <p role="alert" className="text-sm text-[var(--destructive)]">
    {restoreError}
  </p>

  return <>
    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
      {lastRemoved && <div role="status" className="flex min-w-0 flex-wrap items-center gap-x-2">
        <span className="[overflow-wrap:anywhere]">{copy('已移除', 'Removed')} · {lastRemoved.filename}</span>
        <button type="button" disabled={Boolean(restoring)} onClick={() => void restore(lastRemoved.id)}
          className="min-h-11 underline">{copy('撤销', 'Undo')}</button>
      </div>}
      <button type="button" onClick={() => { setRestoreError(''); setOpen(true) }}
        className="ml-auto min-h-11 text-xs text-[var(--muted-foreground)] underline underline-offset-4">{title}</button>
      {!open && error}
    </div>
    <Modal isOpen={open} onClose={() => setOpen(false)} title={title} width="sm">
      <div className="space-y-3 p-4">
        {loadError ? <div role="alert" className="text-sm">
          {copy('无法加载已移除的课件。', 'Removed materials could not load.')}
          <button type="button" className="ml-2 min-h-11 underline" onClick={() => setAttempt(n => n + 1)}>{copy('重试', 'Try again')}</button>
        </div> : !items ? <p role="status">{copy('正在加载…', 'Loading…')}</p> :
          !items.length ? <p>{copy('没有已移除的课件。', 'No removed materials.')}</p> :
            <ul className="divide-y divide-[var(--border)]">{items.map(item =>
              <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                <span className="min-w-0 text-sm [overflow-wrap:anywhere]">{item.filename}</span>
                <button type="button" className={secondaryClass} disabled={Boolean(restoring)}
                  aria-busy={restoring === item.id} onClick={() => void restore(item.id)}>
                  {copy('恢复', 'Restore')}
                </button>
              </li>)}</ul>}
        {error}
      </div>
    </Modal>
  </>
}
