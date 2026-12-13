'use client'

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type RefObject,
  type MutableRefObject,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react'
import { clampScale, useCamera, reducedMotion, type CamTarget } from './use-camera'
import { cardSize, nodeKind, stableScatterLayout, clampToStage, groupPositions, homeCamera } from './scatter-layout'
import { releasedDrags, type CanvasItem } from './canvas-store'
import styles from './canvas.module.css'

export interface IdeaCanvasApi {
  zoomAt: (factor: number, cx: number, cy: number, instant?: boolean) => void
  home: () => void
  stageCenter: () => [number, number]
  snapshot: () => CamTarget
  restore: (position: CamTarget) => void
}

interface IdeaCanvasProps {
  items: CanvasItem[]
  related?: string[]
  captured?: string
  hero?: RefObject<HTMLDivElement | null>
  persistedCamera?: MutableRefObject<CamTarget | undefined>
  renderCard: (item: CanvasItem, onOpen?: (invoker: HTMLButtonElement) => void) => ReactNode
  onOpen: (item: CanvasItem, invoker: HTMLElement) => void
  onMove: (item: CanvasItem, pos: { x: number; y: number; r: number }) => Promise<boolean> | void
  cam?: MutableRefObject<IdeaCanvasApi | null>
}

interface LaidPos { x: number; y: number; r: number; d?: number }

function Node({
  item,
  pos,
  captured,
  grouped,
  onOpen,
  renderCard,
}: {
  item: CanvasItem
  pos: LaidPos
  captured: boolean
  grouped: boolean
  onOpen: IdeaCanvasProps['onOpen']
  renderCard: IdeaCanvasProps['renderCard']
}) {
  const size = cardSize(nodeKind(item.entity))
  return (
    <div
      className={styles.node}
      data-node={item.ref}
      data-captured={captured || undefined}
      data-grouped={grouped || undefined}
      style={{
        left: pos.x, top: pos.y, width: size.w,
        ['--r' as string]: `${pos.r ?? 0}deg`,
        ['--d' as string]: pos.d ?? 0,
      }}
    >
      <div className={styles.pop}>{renderCard(item, invoker => onOpen(item, invoker))}</div>
    </div>
  )
}

export function IdeaCanvas({ items, related, captured, hero, persistedCamera, renderCard, onOpen, onMove, cam: apiRef }: IdeaCanvasProps) {
  const [dimensions, setDimensions] = useState({ w: 0, h: 0, heroW: 440, heroH: 220, cardHeights: {} as Record<string, number> })
  const stageRef = useRef<HTMLDivElement>(null)
  const worldRef = useRef<HTMLDivElement>(null)
  const { cam, flyTo, halt } = useCamera(stageRef, worldRef)
  const appliedHome = useRef<CamTarget | null>(null)
  const dragPos = useRef<Record<string, LaidPos>>({})
  const pendingMoves = useRef(new Set<string>())
  const byRef = useRef(new Map<string, CanvasItem>())
  const [, force] = useReducer(v => v + 1, 0)
  const suppressClick = useRef(false)
  const detachGesture = useRef<(() => void) | null>(null)
  const repositioned = useRef(new Set<string>())
  useEffect(() => { repositioned.current.clear() }, [related])
  useEffect(() => () => detachGesture.current?.(), [])

  byRef.current = new Map(items.map(item => [item.ref, item]))

  const layoutKey = items
    .map(item => `${item.ref}:${item.pos ? `${item.pos.x},${item.pos.y},${item.pos.r}` : ''}:${item.createdAt}`)
    .join('|')
  // Positions the scatter assigned to unpositioned cards, pinned across
  // renders so a new card can never rearrange the ones already on screen.
  // Only a stage resize reopens the layout; the hero's own content can grow
  // during capture without moving cards that were already placed.
  const assignedScatter = useRef<{ key: string; positions: Record<string, LaidPos> }>({ key: '', positions: {} })
  const layout = useMemo(() => {
    const viewportKey = `${dimensions.w}x${dimensions.h}`
    const prior = assignedScatter.current.key === viewportKey ? assignedScatter.current.positions : {}
    const laid = stableScatterLayout(items.map(item => ({
      id: item.ref,
      createdAt: item.createdAt,
      kind: nodeKind(item.entity),
      height: dimensions.cardHeights[item.ref],
      pos: item.pos,
    })), prior, dimensions)
    // Pin only a measured layout: the first pass falls back to a default
    // viewport that must not become permanent. Rebuilding from the current
    // items drops entries for removed cards; user-positioned cards are
    // fixed by their own pos and need no pin.
    if (dimensions.w) {
      const assigned: Record<string, LaidPos> = {}
      for (const item of items) {
        if (!item.pos && laid[item.ref]) assigned[item.ref] = laid[item.ref]
      }
      assignedScatter.current = { key: viewportKey, positions: assigned }
    }
    return laid
    // layoutKey already encodes every input the memo uses (ref:pos:createdAt);
    // depending on `items` would re-scatter on unrelated card edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layoutKey, dimensions])

  const stageBox = useCallback(() => {
    const el = stageRef.current
    return el ? { w: el.clientWidth, h: el.clientHeight } : { w: 1000, h: 700 }
  }, [])

  const frameHome = useCallback((): CamTarget => {
    return homeCamera(stageBox())
  }, [stageBox])

  const positions = useMemo(() => {
    if (!related?.length || !dimensions.w) return {}
    const cards = related.flatMap(ref => {
      const item = items.find(row => row.ref === ref)
      return item ? [{ id: ref, kind: nodeKind(item.entity), height: dimensions.cardHeights[ref] }] : []
    })
    return groupPositions(cards, dimensions, { w: dimensions.heroW, h: dimensions.heroH }, frameHome())
  }, [related, dimensions, frameHome, items])

  const posOf = useCallback((item: CanvasItem): LaidPos => {
    if (dragPos.current[item.ref]) return dragPos.current[item.ref]
    if (positions[item.ref] && !repositioned.current.has(item.ref)) return positions[item.ref]
    if (item.pos) return { d: 0, ...item.pos }
    return layout[item.ref] ?? { x: 0, y: 0, r: 0, d: 0 }
  }, [layout, positions])

  const snapshot = useCallback((): CamTarget => {
    // A collapsed column may already have its phone width at unmount. Store
    // the offset from the center that was used to position this camera.
    const home = appliedHome.current ?? frameHome()
    const c = cam.current
    return { x: c.tx - home.x, y: c.ty - home.y, s: c.ts }
  }, [cam, frameHome])

  const restore = useCallback((offset: CamTarget, instant = false) => {
    const home = frameHome()
    flyTo({ x: home.x + offset.x, y: home.y + offset.y, s: offset.s }, { instant })
  }, [flyTo, frameHome])

  useLayoutEffect(() => {
    appliedHome.current = frameHome()
    if (persistedCamera?.current) restore(persistedCamera.current, true)
    else flyTo(appliedHome.current, { instant: true })
    const record = () => { if (persistedCamera) persistedCamera.current = snapshot() }
    window.addEventListener('pagehide', record)
    return () => { record(); window.removeEventListener('pagehide', record) }
  }, [flyTo, frameHome, persistedCamera, restore, snapshot])

  useEffect(() => {
    // Release only completed drops so a sync push from another tab cannot
    // erase a drag between pointer movement and the mutation receipt.
    let pruned = false
    for (const ref of releasedDrags(dragPos.current, items, pendingMoves.current)) {
      const pos = byRef.current.get(ref)?.pos
      const transient = dragPos.current[ref]
      pruned ||= !!pos && (
        Math.round(pos.x) !== Math.round(transient.x) ||
        Math.round(pos.y) !== Math.round(transient.y)
      )
      delete dragPos.current[ref]
    }
    if (pruned) force()
  }, [items])

  useEffect(() => {
    const el = stageRef.current
    if (!el) return undefined
    const nodes = Array.from(el.querySelectorAll<HTMLElement>('[data-node]'))
    const resize = () => {
      const box = stageBox()
      const home = homeCamera(box)
      const previousHome = appliedHome.current ?? home
      const dx = home.x - previousHome.x
      const dy = home.y - previousHome.y
      appliedHome.current = home
      const cardHeights = Object.fromEntries(nodes.map(node => [node.dataset.node!, node.offsetHeight]))
      setDimensions({ ...box, heroW: hero?.current?.offsetWidth ?? 440, heroH: hero?.current?.offsetHeight ?? 220, cardHeights })
      if (dx || dy) {
        const c = cam.current
        const atHome = Math.abs(c.tx - previousHome.x) < 1 && Math.abs(c.ty - previousHome.y) < 1 && c.ts === previousHome.s
        if (related?.length || atHome) flyTo(home, { instant: true })
        else flyTo({ x: c.tx + dx, y: c.ty + dy, s: c.ts }, { stiffness: 140, damping: 24 })
      }
    }
    resize()
    if (typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(resize)
    observer.observe(el)
    if (hero?.current) observer.observe(hero.current)
    nodes.forEach(node => observer.observe(node))
    return () => observer.disconnect()
  }, [cam, flyTo, hero, layoutKey, related, stageBox])

  const openCard = useCallback((item: CanvasItem, invoker: HTMLElement) => {
    if (suppressClick.current) return
    onOpen(item, invoker)
  }, [onOpen])

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || detachGesture.current) return
    const target = event.target as HTMLElement
    if (target.closest('input,textarea,button:not([data-idea-open]),form')) return
    const cardEl = target.closest('[data-node]') as HTMLElement | null
    const startX = event.clientX
    const startY = event.clientY
    const c = cam.current
    const pointerId = event.pointerId
    let moved = false
    suppressClick.current = false
    halt()
    const listen = (move: (event: PointerEvent) => void, finish: (cancelled: boolean) => void) => {
      const handleMove = (event: PointerEvent) => {
        if (event.pointerId === pointerId) move(event)
      }
      const end = (cancelled: boolean) => {
        detach()
        finish(cancelled)
      }
      const handleUp = (event: PointerEvent) => {
        if (event.pointerId === pointerId) end(false)
      }
      const handleCancel = (event: PointerEvent) => {
        if (event.pointerId === pointerId) end(true)
      }
      const handleBlur = () => end(true)
      const detach = () => {
        window.removeEventListener('pointermove', handleMove)
        window.removeEventListener('pointerup', handleUp)
        window.removeEventListener('pointercancel', handleCancel)
        window.removeEventListener('blur', handleBlur)
        detachGesture.current = null
      }
      detachGesture.current = detach
      window.addEventListener('pointermove', handleMove)
      window.addEventListener('pointerup', handleUp)
      window.addEventListener('pointercancel', handleCancel)
      window.addEventListener('blur', handleBlur)
    }
    if (cardEl) {
      const ref = cardEl.dataset.node ?? ''
      const item = byRef.current.get(ref)
      if (!item) return
      const origin = posOf(item)
      const previousDrag = dragPos.current[ref]
      const previouslyPending = pendingMoves.current.has(ref)
      let latest: LaidPos | null = null
      const onMovePointer = (e: PointerEvent) => {
        const dx = (e.clientX - startX) / c.s
        const dy = (e.clientY - startY) / c.s
        if (!moved && Math.hypot(e.clientX - startX, e.clientY - startY) < 4) return
        if (!moved) {
          moved = true
          cardEl.classList.add(styles.dragging)
          suppressClick.current = true
          // In-flight from the first real move: an unrelated board refresh
          // must not release this drag's transient mid-gesture.
          pendingMoves.current.add(ref)
        }
        // The drop must stay inside the visible stage: a card released under
        // the floating dock or past the margins is unreachable. Clamping
        // here means the persisted position is already inside the bounds.
        const dragged = clampToStage(
          { x: origin.x + dx, y: origin.y + dy },
          { w: cardEl.offsetWidth, h: cardEl.offsetHeight },
          stageBox(),
          { x: c.x, y: c.y, s: c.s },
        )
        const next = { x: dragged.x, y: dragged.y, r: origin.r, d: 0 }
        latest = next
        dragPos.current[ref] = next
        cardEl.style.left = `${next.x}px`
        cardEl.style.top = `${next.y}px`
      }
      listen(onMovePointer, cancelled => {
        cardEl.classList.remove(styles.dragging)
        if (!moved) return
        if (cancelled) {
          if (!previouslyPending) pendingMoves.current.delete(ref)
          if (previousDrag) dragPos.current[ref] = previousDrag
          else delete dragPos.current[ref]
          const restored = posOf(byRef.current.get(ref) ?? item)
          // Movement writes directly to the node, so React's last style
          // snapshot may already match the position we are restoring.
          cardEl.style.left = `${restored.x}px`
          cardEl.style.top = `${restored.y}px`
          suppressClick.current = false
          force()
          return
        }
        setTimeout(() => { suppressClick.current = false }, 0)
        const next = latest ?? dragPos.current[ref]
        if (!next) {
          pendingMoves.current.delete(ref)
          return
        }
        // Keep the transient pos until the board publishes the drop: clearing
        // it here would snap the card back to its pickup point mid-flight.
        Promise.resolve(onMove(item, { x: Math.round(next.x), y: Math.round(next.y), r: next.r }))
          .then(ok => {
            pendingMoves.current.delete(ref)
            repositioned.current.add(ref)
            if (ok === false) {
              // The write lost to the authoritative snapshot: drop the bridge
              // so the card falls back to the persisted position.
              delete dragPos.current[ref]
              force()
            } else {
              const saved = byRef.current.get(ref)?.pos
              if (saved?.x === Math.round(next.x) && saved?.y === Math.round(next.y)) {
                delete dragPos.current[ref]
                force()
              }
            }
          })
          .catch(() => pendingMoves.current.delete(ref))
        force()
      })
      return
    }
    const baseX = c.x
    const baseY = c.y
    let lastX = startX
    let lastY = startY
    let lastT = performance.now()
    let vx = 0
    let vy = 0
    stageRef.current?.classList.add(styles.panning)
    const onMovePointer = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - startX, e.clientY - startY) > 4) moved = true
      const now = performance.now()
      const dt = Math.max(now - lastT, 1)
      vx = (e.clientX - lastX) / dt
      vy = (e.clientY - lastY) / dt
      lastX = e.clientX
      lastY = e.clientY
      lastT = now
      flyTo({ x: baseX + e.clientX - startX, y: baseY + e.clientY - startY, s: c.s }, { instant: true })
    }
    listen(onMovePointer, cancelled => {
      stageRef.current?.classList.remove(styles.panning)
      if (!cancelled && moved && !reducedMotion()) flyTo({ x: c.x + vx * 180, y: c.y + vy * 180, s: c.s }, { stiffness: 42, damping: 13 })
    })
  }

  const zoomAt = useCallback((factor: number, cx: number, cy: number, instant = true) => {
    const c = cam.current
    const s = clampScale(c.ts * factor)
    const k = s / c.ts
    flyTo({ x: cx - (cx - c.tx) * k, y: cy - (cy - c.ty) * k, s }, { instant, stiffness: 160, damping: 24 })
  }, [cam, flyTo])

  useEffect(() => {
    const el = stageRef.current
    if (!el) return undefined
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const rect = el.getBoundingClientRect()
      if (event.ctrlKey || event.metaKey) {
        zoomAt(Math.exp(-event.deltaY * 0.01), event.clientX - rect.left, event.clientY - rect.top)
      } else {
        const c = cam.current
        flyTo({ x: c.tx - event.deltaX, y: c.ty - event.deltaY, s: c.ts }, { instant: true })
      }
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [cam, flyTo, zoomAt])

  // Tabbing to an offscreen card follows it with the camera.
  const onFocusIn = (event: React.FocusEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement
    const node = target.closest?.('[data-node]')
    const stage = stageRef.current
    if (!node || !target.matches(':focus-visible') || !stage) return
    const stageRect = stage.getBoundingClientRect()
    const rect = node.getBoundingClientRect()
    const c = cam.current
    const margin = 72
    let dx = 0
    let dy = 0
    if (rect.left < stageRect.left + margin) dx = stageRect.left + margin - rect.left
    else if (rect.right > stageRect.right - margin) dx = stageRect.right - margin - rect.right
    if (rect.top < stageRect.top + margin) dy = stageRect.top + margin - rect.top
    else if (rect.bottom > stageRect.bottom - margin) dy = stageRect.bottom - margin - rect.bottom
    if (dx || dy) flyTo({ x: c.tx + dx, y: c.ty + dy, s: c.ts })
  }

  useLayoutEffect(() => {
    if (!apiRef) return undefined
    apiRef.current = {
      zoomAt,
      snapshot,
      restore,
      home: () => flyTo(frameHome()),
      stageCenter: () => {
        const { w, h } = stageBox()
        return [w / 2, h / 2]
      },
    }
    return () => { apiRef.current = null }
  }, [apiRef, flyTo, frameHome, restore, snapshot, stageBox, zoomAt])

  return (
    <div
      className={styles.stage}
      ref={stageRef}
      onPointerDown={onPointerDown}
      onFocus={onFocusIn}
    >
      <div className={styles.world} ref={worldRef}>
        {items.map(item => (
          <Node
            key={item.ref}
            item={item}
            pos={posOf(item)}
            captured={captured === item.ref}
            grouped={Boolean(positions[item.ref])}
            onOpen={openCard}
            renderCard={renderCard}
          />
        ))}
      </div>
    </div>
  )
}
