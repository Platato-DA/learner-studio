import { vi } from 'vitest'
import * as loader from '@/lib/pdfjs-loader'
import * as client from '@/shared/api/client'

export function mockMaterialPdf() {
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(640)
  const fetch = vi.spyOn(client, 'apiFetch').mockImplementation(async () => new Response('%PDF-1.7'))
  const render = vi.fn(() => ({ cancel: vi.fn(), promise: Promise.resolve() }))
  const getPage = vi.fn(async (_page: number) => ({
    getViewport: ({ scale }: { scale: number }) => ({ width: 800 * scale, height: 500 * scale }),
    render,
  }))
  const destroy = vi.fn(async () => {})
  const getDocument = vi.fn(() => ({ promise: Promise.resolve({ getPage }), destroy }))
  vi.spyOn(loader, 'loadPdfjs').mockResolvedValue({ getDocument } as unknown as loader.Pdfjs)
  return { fetch, getDocument, getPage, render, destroy }
}
