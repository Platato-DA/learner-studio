'use client'

import type { MouseEvent, MutableRefObject, ReactNode, Ref } from 'react'
import {
  ChartScatter,
  Crosshair,
  LayoutGrid,
  MessageCircleQuestion,
  Plus,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import Tooltip from '@/shared/ui/Tooltip'
import { useStudioCopy } from '../copy'
import type { CanvasEntity } from './canvas-store'
import type { IdeaCanvasApi } from './IdeaCanvas'
import styles from './canvas.module.css'

export type CanvasMode = 'scatter' | 'feed'
export type CanvasFilter = 'all' | 'mistake' | CanvasEntity

export function CanvasDock({
  dockRef,
  mode,
  onMode,
  filter,
  onFilter,
  onCapture,
  onOpenDoubts,
  obscured,
  cam,
  filterRef,
  doubtsRef,
  status,
}: {
  dockRef?: Ref<HTMLDivElement>
  mode: CanvasMode
  onMode?: (mode: CanvasMode) => void
  filter: CanvasFilter
  onFilter: (filter: CanvasFilter) => void
  /** Focuses the hero capture input. */
  onCapture: () => void
  /** Opens the question wall sheet. Keeps doubts reachable with zero open cards. */
  onOpenDoubts?: (event: MouseEvent<HTMLButtonElement>) => void
  obscured?: boolean
  cam: MutableRefObject<IdeaCanvasApi | null>
  filterRef?: Ref<HTMLSelectElement>
  doubtsRef?: Ref<HTMLButtonElement>
  status?: ReactNode
}) {
  const { copy, locale } = useStudioCopy()
  const kinds: { value: CanvasFilter; label: string }[] = [
    { value: 'all', label: copy.canvas.chips.all },
    { value: 'idea', label: copy.canvas.chips.idea },
    { value: 'task', label: copy.canvas.chips.task },
    { value: 'mistake', label: locale.startsWith('zh') ? '错题' : 'Missed questions' },
    { value: 'review', label: copy.canvas.chips.review },
    { value: 'doubt', label: copy.canvas.chips.doubt },
  ]
  const zoom = (factor: number) => {
    const api = cam.current
    if (!api) return
    const [cx, cy] = api.stageCenter()
    api.zoomAt(factor, cx, cy)
  }
  const modeButton = (value: CanvasMode, label: string, icon: React.ReactNode) => (
    <button
      type="button"
      aria-pressed={mode === value}
      className={`${mode === value ? styles.on : ''} motion-press inline-flex items-center gap-1.5`.trim()}
      onClick={() => onMode?.(value)}
    >
      {icon}
      {label}
    </button>
  )
  return (
    <div ref={dockRef} className={styles.dockControls} inert={obscured}>
      <div className={styles.dockbar} role="toolbar" aria-label={copy.canvas.dockLabel}>
        {onMode && <>
          <div className={styles.chips} role="group" aria-label={copy.canvas.viewLabel}>
            {modeButton('scatter', copy.canvas.scatter, <ChartScatter size={14} aria-hidden />)}
            {modeButton('feed', copy.canvas.feed, <LayoutGrid size={14} aria-hidden />)}
          </div>
          <span className={styles.dockbarSep} aria-hidden />
        </>}
        <select ref={filterRef} aria-label={copy.canvas.filterLabel} title={copy.canvas.filterLabel}
          className={styles.filterSelect} value={filter} onChange={event => onFilter(event.target.value as CanvasFilter)}>
          {kinds.map(chip => <option key={chip.value} value={chip.value}>{chip.label}</option>)}
        </select>
        <span className={styles.dockbarSep} aria-hidden />
        <Tooltip label={copy.canvas.addIdea} side="top">
          <button
            type="button"
            className={`${styles.round} ${styles.primary} motion-press`}
            aria-label={copy.canvas.addIdea}
            onClick={onCapture}
          >
            <Plus size={18} aria-hidden />
          </button>
        </Tooltip>
        {onOpenDoubts ? (
          <Tooltip label={copy.canvas.doubts} side="top">
            <button
              ref={doubtsRef}
              type="button"
              className={`${styles.toolBtn} motion-press`}
              aria-label={copy.canvas.doubts}
              onClick={onOpenDoubts}
            >
              <MessageCircleQuestion size={16} aria-hidden />
            </button>
          </Tooltip>
        ) : null}
      </div>
      {mode === 'scatter' ? (
        <div className={styles.toolrow} role="toolbar" aria-label={copy.canvas.zoomLabel}>
          <Tooltip label={copy.canvas.zoomOut} side="top">
            <button type="button" className={`${styles.toolBtn} motion-press`} aria-label={copy.canvas.zoomOut} onClick={() => zoom(0.8)}>
              <ZoomOut size={16} aria-hidden />
            </button>
          </Tooltip>
          <Tooltip label={copy.canvas.zoomHome} side="top">
            <button type="button" className={`${styles.toolBtn} motion-press`} aria-label={copy.canvas.zoomHome} onClick={() => cam.current?.home()}>
              <Crosshair size={16} aria-hidden />
            </button>
          </Tooltip>
          <Tooltip label={copy.canvas.zoomIn} side="top">
            <button type="button" className={`${styles.toolBtn} motion-press`} aria-label={copy.canvas.zoomIn} onClick={() => zoom(1.2)}>
              <ZoomIn size={16} aria-hidden />
            </button>
          </Tooltip>
        </div>
      ) : null}
      <div className={styles.dockStatus}><div className={styles.statusStack}>{status}</div></div>
    </div>
  )
}
