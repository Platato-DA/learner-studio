'use client'

import { useState } from 'react'
import { copyText } from '@/lib/clipboard'
import { downloadMarkdown } from '@/lib/chat-export'
import { secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'

export function OutputActions({ text, title, record }: { text: string; title: string; record: object }) {
  const { copy } = useSpaceCopy()
  const [copied, setCopied] = useState<'idle' | 'copied' | 'failed'>('idle')
  return <div className="flex flex-wrap items-center gap-2">
    <button type="button" className={secondaryClass} onClick={() =>
      void copyText(text).then(() => setCopied('copied'), () => setCopied('failed'))}>
      {copied === 'copied' ? copy('已复制', 'Copied') : copy('复制', 'Copy')}
    </button>
    <button type="button" className={secondaryClass} onClick={() => downloadMarkdown(text, title, record)}>
      {copy('导出 Markdown', 'Export Markdown')}
    </button>
    <span aria-live="polite" className={copied === 'failed' ? 'text-xs text-[var(--destructive)]' : 'sr-only'}>
      {copied === 'failed' ? copy('无法访问剪贴板，可导出 Markdown。', 'The clipboard is unavailable. You can export Markdown.')
        : copied === 'copied' ? copy('已复制', 'Copied') : ''}
    </span>
  </div>
}
