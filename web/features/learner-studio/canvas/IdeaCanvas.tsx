'use client'

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
  type MutableRefObject,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react'
import { clampScale, useCamera, reducedMotion, type CamTarget } from './use-camera'
import {
  CANVAS_DOCK_CLEARANCE, cardSize, nodeKind, stableScatterLayout, clampToStage,
  homeCamera, maximumVisibleScale, parallaxOffset, rotatedSize, type ScatterPosition,
} from './scatter-layout'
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
  initialLoading?: boolean
  related?: string[]
  captured?: string
  hero?: RefObject<HTMLDivElement | null>
  dock?: RefObject<HTMLDivElement | null>
  renderOverflow?: (count: number) => ReactNode
  persistedCamera?: MutableRefObject<CamTarget | undefined>
  renderCard: (item: CanvasItem, onOpen?: (invoker: HTMLButtonElement) => void) => ReactNode
  onOpen: (item: CanvasItem, invoker: HTMLElement) => void
  onMove: (item: CanvasItem, pos: { x: number; y: number; r: number }) => Promise<boolean> | void
  cam?: MutableRefObject<IdeaCanvasApi | null>
}

type LaidPos = ScatterPosition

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
      data-overflow={pos.overflow || undefined}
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

export function IdeaCanvas({ items, initialLoading, related, captured, hero: heroRef, dock: dockRef, renderOverflow, persistedCamera, renderCard, onOpen, onMove, cam: apiRef }: IdeaCanvasProps) {
  const [{ layout, dockClearance }, setStage] = useState({
    layout: {} as Record<string, LaidPos>, dockClearance: CANVAS_DOCK_CLEARANCE, frame: '',
  })
  const stageRef = useRef<HTMLDivElement>(null)
  const worldRef = useRef<HTMLDivElement>(null)
  const appliedHome = useRef<CamTarget | null>(null)
  const zoomLimit = useRef(Infinity)
  const { cam: cameraRef, flyTo, halt } = useCamera(stageRef, worldRef, appliedHome)
  const dragPos = useRef<Record<string, LaidPos>>({})
  const pendingMoves = useRef(new Set<string>())
  const byRef = useRef(new Map<string, CanvasItem>())
  const [drops, setDrops] = useState<Record<string, LaidPos>>({})
  const suppressClick = useRef(false)
  const detachGesture = useRef<(() => void) | null>(null)
  useEffect(() => () => detachGesture.current?.(), [])

  useLayoutEffect(() => {
    byRef.current = new Map(items.map(item => [item.ref, item]))
  }, [items])

  const layoutKey = items
    .map(item => `${item.ref}:${item.pos ? `${item.pos.x},${item.pos.y},${item.pos.r}` : ''}:${item.createdAt}`)
    .join('|')
  const stageBox = useCallback(() => {
    const el = stageRef.current
    return el ? { w: el.clientWidth, h: el.clientHeight } : { w: 1000, h: 700 }
  }, [])

  const frameHome = useCallback((): CamTarget => {
    return homeCamera(stageBox())
  }, [stageBox])

  const posOf = useCallback((item: CanvasItem): LaidPos => {
    return dragPos.current[item.ref] ?? layout[item.ref] ?? { x: 0, y: 0, r: 0, d: 0 }
  }, [layout])

  const snapshot = useCallback((): CamTarget => {
    // A collapsed column may already have its phone width at unmount. Store
    // the offset from the center that was used to position this camera.
    const home = appliedHome.current ?? frameHome()
    const c = cameraRef.current
    return { x: c.tx - home.x, y: c.ty - home.y, s: c.ts }
  }, [cameraRef, frameHome])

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
      // The fitted position can differ from the stored position even
      // after a successful drop (for example after a resize).
      pruned = true
      delete dragPos.current[ref]
    }
    if (pruned) setDrops({ ...dragPos.current })
  }, [items])

  const measure = useCallback(() => {
    const el = stageRef.current
    if (!el) return
    const nodes = Array.from(el.querySelectorAll<HTMLElement>('[data-node]'))
    const box = stageBox()
    const home = homeCamera(box)
    const previousHome = appliedHome.current ?? home
    const dx = home.x - previousHome.x
    const dy = home.y - previousHome.y
    appliedHome.current = home
    if (!box.w || !box.h) return
    const cards = nodes.flatMap(node => {
      const item = byRef.current.get(node.dataset.node!)
      if (!item) return []
      return [{
        id: item.ref, createdAt: item.createdAt, kind: nodeKind(item.entity),
        height: node.offsetHeight, saved: item.pos,
        builtIn: item.entity === 'sample' || item.entity === 'review',
      }]
    }).sort((a, b) => Number(Boolean(b.saved)) - Number(Boolean(a.saved)))
    // Reserve the same receipt slot before and after capture, including
    // on reload when the last save announcement is no longer present.
    const hero = heroRef?.current
    const receipt = hero?.querySelector<HTMLElement>('[data-capture-status]')
    const reserve = hero?.querySelector('form') ? Math.max(0, 44 - (receipt?.offsetHeight ?? 0)) : 0
    const heroHeight = (hero?.offsetHeight ?? 0) + reserve
    const dockTop = dockRef?.current?.offsetTop
    const dockClearance = dockTop ? Math.max(CANVAS_DOCK_CLEARANCE, box.h - dockTop + 12) : CANVAS_DOCK_CLEARANCE
    const c = cameraRef.current
    if (dx || dy) {
      const atHome = Math.abs(c.tx - previousHome.x) < 1 && Math.abs(c.ty - previousHome.y) < 1 && c.ts === previousHome.s
      if (atHome) flyTo(home, { instant: true })
      else flyTo({ x: c.tx + dx, y: c.ty + dy, s: c.ts }, { instant: true })
    }
    const surface = {
      ...box, heroW: hero?.offsetWidth || 440,
      heroH: Math.max(320, heroHeight), dockClearance,
    }
    zoomLimit.current = clampScale(maximumVisibleScale(
      cards.map(card => ({ ...card, pos: card.saved })), surface,
    ))
    // A previously usable zoom can lose its last slot on resize or restore.
    if (c.ts > zoomLimit.current) {
      const ratio = zoomLimit.current / c.ts
      flyTo({
        x: box.w / 2 + (c.tx - box.w / 2) * ratio,
        y: box.h / 2 + (c.ty - box.h / 2) * ratio,
        s: zoomLimit.current,
      }, { instant: true })
    }
    const viewport = { ...surface, camera: { x: c.tx, y: c.ty, s: c.ts } }
    // Partial board and sample reads can arrive in either order. Establish
    // the stable slots once the full view is known, then keep them on insert.
    const frame = initialLoading || (heroRef && !hero) || (dockRef && !dockRef.current)
      ? ''
      : [box.w, box.h, c.ts].join(':')
    setStage(previous => {
      // Fit pins on screen without changing the board's stored coordinates.
      const prior = frame && previous.frame === frame ? { ...previous.layout } : {}
      for (const card of cards) {
        if (card.saved) prior[card.id] = { ...card.saved, d: 0 }
      }
      return { layout: stableScatterLayout(cards, prior, viewport), dockClearance, frame }
    })
  }, [cameraRef, dockRef, flyTo, heroRef, initialLoading, stageBox])

  useLayoutEffect(() => { measure() }, [layoutKey, measure])

  useEffect(() => {
    // Sibling refs (hero and dock) are attached after this child's layout effects.
    if (heroRef?.current || dockRef?.current) measure()
    const el = stageRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    if (heroRef?.current) observer.observe(heroRef.current)
    if (dockRef?.current) observer.observe(dockRef.current)
    el.querySelectorAll('[data-node]').forEach(node => observer.observe(node))
    return () => observer.disconnect()
  }, [dockRef, heroRef, layoutKey, measure])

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
    const c = cameraRef.current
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
        const offset = parallaxOffset(c, appliedHome.current ?? c)
        const dragged = clampToStage(
          { x: origin.x + offset.x * origin.d + dx, y: origin.y + offset.y * origin.d + dy },
          rotatedSize({ w: cardEl.offsetWidth + 2, h: cardEl.offsetHeight + 2 }, origin.r),
          { ...stageBox(), dockClearance },
          { x: c.x, y: c.y, s: c.s },
        )
        const next = { x: dragged.x, y: dragged.y, r: origin.r, d: 0 }
        latest = next
        dragPos.current[ref] = next
        cardEl.style.setProperty('--d', '0')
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
          cardEl.style.setProperty('--d', String(restored.d))
          cardEl.style.left = `${restored.x}px`
          cardEl.style.top = `${restored.y}px`
          suppressClick.current = false
          setDrops({ ...dragPos.current })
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
            if (ok === false) {
              // The write lost to the authoritative snapshot: drop the bridge
              // so the card falls back to the persisted position.
              delete dragPos.current[ref]
              setDrops({ ...dragPos.current })
            } else {
              const saved = byRef.current.get(ref)?.pos
              if (saved?.x === Math.round(next.x) && saved?.y === Math.round(next.y)) {
                delete dragPos.current[ref]
                setDrops({ ...dragPos.current })
              }
            }
          })
          .catch(() => pendingMoves.current.delete(ref))
        setDrops({ ...dragPos.current })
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
    const c = cameraRef.current
    const s = Math.min(zoomLimit.current, clampScale(c.ts * factor))
    if (s === c.ts) return
    const k = s / c.ts
    flyTo({ x: cx - (cx - c.tx) * k, y: cy - (cy - c.ty) * k, s }, { instant, stiffness: 160, damping: 24 })
    measure()
  }, [cameraRef, flyTo, measure])

  useEffect(() => {
    const el = stageRef.current
    if (!el) return undefined
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const rect = el.getBoundingClientRect()
      if (event.ctrlKey || event.metaKey) {
        zoomAt(Math.exp(-event.deltaY * 0.01), event.clientX - rect.left, event.clientY - rect.top)
      } else {
        const c = cameraRef.current
        flyTo({ x: c.tx - event.deltaX, y: c.ty - event.deltaY, s: c.ts }, { instant: true })
      }
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [cameraRef, flyTo, zoomAt])

  // Tabbing to an offscreen card follows it with the camera.
  const onFocusIn = (event: React.FocusEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement
    const node = target.closest?.('[data-node]')
    const stage = stageRef.current
    if (!node || !target.matches(':focus-visible') || !stage) return
    const stageRect = stage.getBoundingClientRect()
    const rect = node.getBoundingClientRect()
    const c = cameraRef.current
    const margin = 24
    let dx = 0
    let dy = 0
    if (rect.left < stageRect.left + margin) dx = stageRect.left + margin - rect.left
    else if (rect.right > stageRect.right - margin) dx = stageRect.right - margin - rect.right
    if (rect.top < stageRect.top + 62) dy = stageRect.top + 62 - rect.top
    else if (rect.bottom > stageRect.bottom - dockClearance) dy = stageRect.bottom - dockClearance - rect.bottom
    if (dx || dy) flyTo({ x: c.tx + dx, y: c.ty + dy, s: c.ts })
  }

  useLayoutEffect(() => {
    if (!apiRef) return undefined
    apiRef.current = {
      zoomAt,
      snapshot,
      restore: offset => { restore(offset); measure() },
      home: () => { flyTo(frameHome()); measure() },
      stageCenter: () => {
        const { w, h } = stageBox()
        return [w / 2, h / 2]
      },
    }
    return () => { apiRef.current = null }
  }, [apiRef, flyTo, frameHome, measure, restore, snapshot, stageBox, zoomAt])

  const overflowCount = Object.values(layout).filter(position => position.overflow).length
  return (
    <div
      className={styles.stage}
      ref={stageRef}
      onPointerDown={onPointerDown}
      onFocus={onFocusIn}
    >
      {overflowCount > 0 && renderOverflow?.(overflowCount)}
      <div className={styles.world} ref={worldRef}>
        {items.map(item => (
          <Node
            key={item.ref}
            item={item}
            pos={drops[item.ref] ?? layout[item.ref] ?? { x: 0, y: 0, r: 0, d: 0 }}
            captured={captured === item.ref}
            grouped={Boolean(related?.includes(item.ref))}
            onOpen={openCard}
            renderCard={renderCard}
          />
        ))}
      </div>
    </div>
  )
}
