'use client'

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Minus, Plus } from 'lucide-react'
import { apiFetch } from '@/shared/api/client'
import { courseMaterialOriginalUrl } from '@/lib/course-materials-api'
import { loadPdfjs, outputScale, pdfjsCMapUrl, pdfjsWasmUrl, type PdfDocument } from '@/lib/pdfjs-loader'
import { useSpaceCopy } from './space-copy'

type OriginalProps = {
  courseId: string
  materialId: string
  version: string
  workspace?: string
  filename?: string
  page: number | null
  images?: number
  visualRead?: boolean
  children: ReactNode
}

// PDF.js 6 releases the document and worker through the loading task.
function openOriginal(url: string) {
  const request = new AbortController()
  let task: PdfDocument['loadingTask'] | undefined
  const promise = (async () => {
    const pdfjs = await loadPdfjs()
    request.signal.throwIfAborted()
    const response = await apiFetch(url, { cache: 'no-store', signal: request.signal })
    if (!response.ok) throw new Error(`PDF download failed (${response.status})`)
    const data = new Uint8Array(await response.arrayBuffer())
    request.signal.throwIfAborted()
    if (String.fromCharCode(...data.subarray(0, 5)) !== '%PDF-') throw new Error('Invalid PDF header')
    task = pdfjs.getDocument({ data, wasmUrl: pdfjsWasmUrl(), cMapUrl: pdfjsCMapUrl(), cMapPacked: true })
    return task.promise
  })()
  return {
    promise,
    destroy() {
      request.abort()
      void task?.destroy().catch(() => undefined)
    },
  }
}

const control = 'motion-press inline-flex min-h-9 min-w-9 items-center justify-center rounded-lg px-2 text-xs font-medium hover:bg-[var(--muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] aria-pressed:bg-[var(--muted)] aria-disabled:opacity-40'

export function MaterialOriginalPdfViewer({
  courseId, materialId, version, workspace, filename, ...props
}: OriginalProps) {
  if (!filename?.toLowerCase().endsWith('.pdf') || !version) return props.children
  const url = courseMaterialOriginalUrl(courseId, materialId, version, workspace)
  return <PdfViewer key={url} url={url} {...props} />
}

function PdfViewer({ url, page, images = 0, visualRead, children }: Pick<OriginalProps, 'page' | 'images' | 'visualRead' | 'children'> & { url: string }) {
  const { copy } = useSpaceCopy()
  const [visual, setVisual] = useState(true)
  const [zoom, setZoom] = useState(100)
  const [attempt, setAttempt] = useState(0)
  const original = useRef<ReturnType<typeof openOriginal> | null>(null)
  const visualButton = useRef<HTMLButtonElement>(null)
  const release = useCallback(() => {
    original.current?.destroy()
    original.current = null
  }, [])
  useEffect(() => release, [release])
  const getDocument = useCallback(() => {
    original.current ??= openOriginal(url)
    return original.current.promise
  }, [url])

  // Keep the document alive while the parent verifies the next page's version.
  if (!page) return children
  return <div className="space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="inline-flex rounded-xl border border-[var(--border)] bg-[var(--card)] p-0.5">
        <button type="button" className={control} ref={visualButton} aria-pressed={visual}
          onClick={() => setVisual(true)}>{copy('原页画面', 'Original view')}</button>
        <button type="button" className={control} aria-pressed={!visual}
          onClick={() => setVisual(false)}>{copy('提取文本', 'Extracted text')}</button>
      </div>
      {visual && <div className="flex items-center gap-1">
        <button type="button" className={control} aria-label={copy('缩小', 'Zoom out')}
          aria-disabled={zoom === 75} onClick={() => setZoom(Math.max(75, zoom - 25))}><Minus size={15} aria-hidden /></button>
        <button type="button" className={control} onClick={() => setZoom(100)}
          aria-label={copy(`适应宽度，当前 ${zoom}%`, `Fit width, currently ${zoom}%`)}>
          {zoom === 100 ? copy('适应宽度', 'Fit width') : `${zoom}%`}
        </button>
        <button type="button" className={control} aria-label={copy('放大', 'Zoom in')}
          aria-disabled={zoom === 200} onClick={() => setZoom(Math.min(200, zoom + 25))}><Plus size={15} aria-hidden /></button>
      </div>}
    </div>
    {visual ? <PdfCanvas key={`${page}:${attempt}`} page={page} zoom={zoom} getDocument={getDocument}
      retry={() => {
        visualButton.current?.focus({ preventScroll: true })
        release()
        setAttempt(attempt + 1)
      }} /> : <>
      {images > 0 && !visualRead && <p className="text-xs leading-5 text-[var(--muted-foreground)]">
        {copy('本页的图片或图表可能未包含在文字中，请对照「原页画面」。',
          'Extracted text may omit images or charts on this page. Compare it with Original view.')}
      </p>}
      {children}
    </>}
  </div>
}

function PdfCanvas({ page, zoom, getDocument, retry }: {
  page: number
  zoom: number
  getDocument: () => Promise<PdfDocument>
  retry: () => void
}) {
  const { copy } = useSpaceCopy()
  const canvas = useRef<HTMLCanvasElement>(null)
  const [width, setWidth] = useState(0)
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  const measure = useCallback((element: HTMLDivElement | null) => {
    if (!element) return
    const update = () => setWidth(element.clientWidth)
    update()
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    if (!width) return
    const target = canvas.current!
    let active = true
    let render: { cancel(): void } | undefined
    async function draw() {
      const pdf = await getDocument()
      if (!active) return
      const sheet = await pdf.getPage(page)
      if (!active) return
      const cssWidth = width * zoom / 100
      const base = sheet.getViewport({ scale: 1 })
      const viewport = sheet.getViewport({ scale: cssWidth * outputScale() / base.width })
      target.width = Math.round(viewport.width)
      target.height = Math.round(viewport.height)
      target.style.width = `${cssWidth}px`
      const paint = sheet.render({ canvas: target, viewport })
      render = paint
      await paint.promise
      if (active) setStatus('ready')
    }
    void draw().catch(() => { if (active) setStatus('failed') })
    return () => {
      active = false
      render?.cancel()
    }
  }, [getDocument, page, width, zoom])

  // The container is the PDF viewport: it scrolls internally once the zoomed
  // page outgrows it, so the zoom controls and the rest of the dialog stay
  // put. The floor keeps a page turn or a small window from collapsing the
  // reading surface to a sliver (the dialog body can still scroll when even
  // 220px does not fit), and the ceiling keeps a 200% page from pushing the
  // dialog itself out of the window. The stable gutter reserves the vertical
  // scrollbar's width up front: fit-width derives from clientWidth, so a
  // scrollbar appearing at the exact height boundary would otherwise shrink
  // the canvas, make the scrollbar unnecessary again and redraw in a loop.
  return <div ref={measure} tabIndex={zoom > 100 ? 0 : undefined}
    className="max-h-[calc(100dvh-12rem)] min-h-[220px] overflow-auto rounded-lg [scrollbar-gutter:stable]">
    {status === 'loading' && <p role="status" className="py-3 text-sm">{copy('正在渲染 PDF 原页…', 'Rendering PDF page…')}</p>}
    {status === 'failed' && <div className="flex flex-wrap items-center gap-2 text-sm">
      <p role="alert">{copy('无法显示 PDF 原页，可切换到提取文本或下载原件。', 'Cannot display this PDF page. Try Extracted text or download the original.')}</p>
      <button type="button" className={control} onClick={retry}>{copy('重试', 'Try again')}</button>
    </div>}
    <canvas ref={canvas} hidden={status !== 'ready'} role="img" className="mx-auto h-auto max-w-none"
      aria-label={copy(`PDF 原件第 ${page} 页`, `Original PDF page ${page}`)} />
  </div>
}
