import { act, fireEvent, render, screen } from '@testing-library/react'
import fc from 'fast-check'
import { expect, it, vi } from 'vitest'
import { MediaReadingStage } from '@/components/reading/workspace/MediaReadingStage'
import type { YouTubeNamespace } from '@/lib/youtube-iframe-api'
import type { ReadingLibraryMaterial } from '@/lib/reading-workspace-api'

const stub = vi.hoisted(() => ({
  loadYouTube: vi.fn(), position: vi.fn(), save: vi.fn(async () => undefined), select: vi.fn(),
  t: (key: string, options?: { provider?: string }) => key.replace('{{provider}}', options?.provider ?? ''),
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: stub.t }) }))
vi.mock('@/lib/reading-api', () => ({
  getReadingPosition: stub.position, saveReadingPosition: stub.save, rawMaterialUrl: (id: string) => '/originals/' + id,
}))
vi.mock('@/context/ReadingContext', () => ({ useReading: () => ({ annotations: [] }) }))
vi.mock('@/lib/youtube-iframe-api', () => ({ loadYouTubeApi: stub.loadYouTube }))

const initial: ReadingLibraryMaterial = {
  material_id: 'old-material', content_id: 'edition-a', title: 'Archived lesson', filename: 'lesson',
  source_kind: 'youtube', source_url: '', mime: 'video/youtube', render_mode: 'video', cover_url: 'https://thumbnail.invalid/synthetic.jpg',
  status: 'ready', progress: 1, duration_seconds: 600, error_code: '', error_detail: '', created_at: 1, updated_at: 1, last_opened_at: 1,
}
const kinds = ['youtube', 'bilibili'] as const
const addresses = {
  youtube: ['https://www.youtube.com/watch?v=abc123xyz00', 'https://youtu.be/def456xyz11'],
  bilibili: ['https://www.bilibili.com/video/BV1ab411c7Ye/', 'https://www.bilibili.com/video/BV1cd411c7Yf/'],
}
function remoteResources() {
  return Array.from(document.querySelectorAll<HTMLImageElement|HTMLIFrameElement|HTMLScriptElement|HTMLVideoElement>('img[src], iframe[src], script[src], video[poster], video[src], source[src]'))
    .flatMap(node => [node.getAttribute('src'), node.getAttribute('poster')])
    .filter((url): url is string => Boolean(url && new URL(url, window.location.href).origin !== window.location.origin))
}

it.each(kinds)('P11 reads archived %s captions without external media and requires fresh activation for each source', async kind => {
  await fc.assert(fc.asyncProperty(fc.integer({ min: 1, max: 420 }), fc.constantFrom('material_id', 'content_id', 'source_url'), async (seconds, changed) => {
    const provider = kind === 'youtube' ? 'YouTube' : 'Bilibili'
    const first = { ...initial, source_kind: kind, source_url: addresses[kind][0] }
    const second = { ...first, [changed]: changed === 'source_url' ? addresses[kind][1] : 'a-different-identifier' }
    const rows = [0, seconds].map((time, index) => ({ locator: index + 1, title: 'Passage ' + index, source_href: '#t=' + time }))
    const transcript = rows.map(row => ({ ...row, text: 'Stored local cue ' + row.locator, sourceHref: row.source_href }))
    const stage = (material: ReadingLibraryMaterial) => <MediaReadingStage material={material} title={material.title} activeLocator={1}
      refs={rows} transcript={transcript} transcriptUnavailable={false} chaptersOnly={false} onLocatorChange={stub.select} />
    const load = () => screen.getByRole('button', { name: 'Load ' + provider + ' player' })
    const position = Promise.withResolvers<{ locator: number; source_anchor: string }>()
    stub.position.mockReset().mockReturnValue(position.promise)
    const player = { getCurrentTime: () => seconds, getDuration: () => 600, seekTo: vi.fn(), playVideo: vi.fn(), pauseVideo: vi.fn(), destroy: vi.fn() }
    stub.loadYouTube.mockReset().mockResolvedValue({ Player: class {
      constructor(_element: HTMLElement, options: ConstructorParameters<YouTubeNamespace['Player']>[1]) {
        options.events.onReady({ target: player })
      }
    } })
    const view = render(stage(first))
    try {
      expect(stub.loadYouTube).not.toHaveBeenCalled()
      expect(remoteResources()).toEqual([])
      expect(screen.getByTestId('media-caption-current')).toHaveTextContent('Stored local cue 1')
      fireEvent.click(screen.getByTestId('media-caption-next'))
      await act(async () => position.resolve({ locator: 1, source_anchor: '#t=0' }))
      expect(stub.select).toHaveBeenCalledWith(2)
      expect(stub.loadYouTube).not.toHaveBeenCalled()
      expect(remoteResources()).toEqual([])
      expect(new URL(screen.getByRole('link', { name: 'Open official' }).getAttribute('href')!).searchParams.get('t')).toBe(String(seconds))
      await act(async () => { fireEvent.click(load()) })
      if (kind === 'youtube') {
        expect(stub.loadYouTube).toHaveBeenCalledTimes(1)
        expect(player.seekTo).toHaveBeenCalledWith(seconds, true)
      } else {
        expect(remoteResources()).toHaveLength(1)
        expect(new URL(remoteResources()[0]).searchParams.get('t')).toBe(String(seconds))
      }
      view.rerender(stage(second))
      if (kind === 'youtube') expect(player.destroy).toHaveBeenCalledTimes(1)
      expect(load()).toBeVisible()
      expect(remoteResources()).toEqual([])
      view.rerender(stage(first))
      expect(load()).toBeVisible()
      expect(remoteResources()).toEqual([])
      expect(stub.loadYouTube).toHaveBeenCalledTimes(kind === 'youtube' ? 1 : 0)
    } finally { view.unmount() }
  }), { numRuns: 6, examples: [[17, 'material_id'], [31, 'content_id'], [43, 'source_url']] })
})

it('keeps local audio and video playable without fetching a remote poster', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  stub.position.mockResolvedValue({ locator: 1, source_anchor: '#t=0' })
  for (const render_mode of ['video', 'audio'] as const) {
    const stage = (cover_url: string) => <MediaReadingStage material={{ ...initial, source_kind: 'file', render_mode, cover_url }} title="Local lecture" activeLocator={1}
      refs={[]} transcript={[]} transcriptUnavailable={true} chaptersOnly={false} onLocatorChange={stub.select} />
    const view = render(stage('https://thumbnail.invalid/cover.jpg'))
    try {
      expect(view.container.querySelector(render_mode)).toHaveAttribute('src', '/originals/old-material')
      expect(remoteResources()).toEqual([])
      view.rerender(stage('/originals/cover.jpg'))
      if (render_mode === 'video') expect(view.container.querySelector('video')).toHaveAttribute('poster', '/originals/cover.jpg')
    } finally { view.unmount() }
  }
})
