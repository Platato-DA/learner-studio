'use client'

import { useEffect, useState } from 'react'
import { FolderOpen } from 'lucide-react'
import { apiFetch } from '@/shared/api/client'
import { folderPreview } from './local-path'

export default function LocalDataDirectory({ chinese }: { chinese: boolean }) {
  const [path, setPath] = useState('')
  const [opening, setOpening] = useState(false)
  const [error, setError] = useState(false)

  useEffect(() => {
    const request = new AbortController()
    void apiFetch('/api/settings/local-data-directory', { cache: 'no-store', signal: request.signal })
      .then(async response => {
        if (!response.ok) return
        const data = await response.json() as { path: string }
        if (!request.signal.aborted) setPath(data.path)
      })
      .catch(() => {})
    return () => request.abort()
  }, [])

  async function open() {
    if (opening) return
    setOpening(true)
    setError(false)
    try {
      const response = await apiFetch('/api/settings/local-data-directory/open', { method: 'POST' })
      if (!response.ok) setError(true)
    } catch {
      setError(true)
    } finally {
      setOpening(false)
    }
  }

  if (!path) return null
  return <div className="studio-card space-y-3">
    <h2 className="text-base font-semibold">{chinese ? '数据目录' : 'Data folder'}</h2>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <code className="min-w-0 break-all text-xs text-[var(--muted-foreground)]">{folderPreview(path)}</code>
      <button className="studio-pill" type="button" disabled={opening} onClick={() => void open()}>
        <FolderOpen size={16} aria-hidden />{chinese ? '打开数据目录' : 'Open data folder'}
      </button>
    </div>
    <details className="text-xs text-[var(--muted-foreground)]">
      <summary className="cursor-pointer">{chinese ? '查看完整路径' : 'Show full path'}</summary>
      <code className="mt-2 block break-all select-all">{path}</code>
    </details>
    {error && <p role="alert" className="text-sm text-[var(--destructive)]">{chinese ? '无法打开文件管理器。请展开完整路径并复制。' : 'Could not open the file manager. Expand the full path to copy it.'}</p>}
  </div>
}
