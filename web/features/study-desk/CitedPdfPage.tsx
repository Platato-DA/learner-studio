'use client'

import { useEffect, useRef, useState } from 'react'
import { loadPdfjs, pdfjsCMapUrl, pdfjsWasmUrl } from '@/lib/pdfjs-loader'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'

export function CitedPdfPage({ original, page, bytes }: { original: string; page: number; bytes?: ArrayBuffer }) {
  const { copy } = useSpaceCopy()
  const canvas = useRef<HTMLCanvasElement>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  useEffect(() => {
    let active = true
    let task: { destroy(): Promise<void> } | undefined
    let render: { cancel(): void } | undefined
    const node = canvas.current
    if (!node) return
    async function draw(target: HTMLCanvasElement) {
      const pdfjs = await loadPdfjs()
      if (!active) return
      const loading = pdfjs.getDocument({
        // PDF.js transfers the data buffer to its worker. Keep the verified
        // bytes available if this view is mounted again.
        ...(bytes ? { data: bytes.slice(0) } : { url: original }),
        withCredentials: true,
        wasmUrl: pdfjsWasmUrl(),
        cMapUrl: pdfjsCMapUrl(),
        cMapPacked: true,
      })
      task = loading
      const sheet = await (await loading.promise).getPage(page)
      if (!active) return
      const base = sheet.getViewport({ scale: 1 })
      const viewport = sheet.getViewport({ scale: 1000 / base.width })
      target.width = viewport.width
      target.height = viewport.height
      const paint = sheet.render({ canvas: target, viewport })
      render = paint
      await paint.promise
      if (active) setStatus('ready')
    }
    void draw(node).catch(() => { if (active) setStatus('failed') })
    return () => {
      active = false
      render?.cancel()
      void task?.destroy().catch(() => undefined)
    }
  }, [original, page, bytes])

  return <div>
    {status !== 'ready' && <p role="status" className="text-sm">{status === 'loading'
      ? copy('正在打开 PDF 原页…', 'Opening the PDF page…')
      : copy('PDF 预览不可用，可打开原文件核对。', 'PDF preview is unavailable. Open the original file to check it.')}</p>}
    <canvas ref={canvas} hidden={status !== 'ready'} className="h-auto max-w-full border border-[var(--border)]"
      aria-label={copy(`PDF 原件第 ${page} 页`, `Original PDF page ${page}`)} role="img" />
  </div>
}
