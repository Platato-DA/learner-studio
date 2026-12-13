export interface CanvasPos { x: number; y: number; r: number }
export const HERO = { w: 540, h: 372 } as const
export const CANVAS_DOCK_CLEARANCE = 84

interface ScatterItem { id: string; createdAt: string; kind: string; height?: number; pos?: CanvasPos | null }

export function homeCamera({ w, h }: { w: number; h: number }) {
  const scale = w < 760 ? 0.66 : w < 1040 ? 0.8 : w < 1400 ? 0.92 : 1
  return { x: w / 2, y: h / 2 + 8, s: h < 700 ? Math.min(scale, 0.6) : scale }
}

export function hash(input: string): number {
  let h = 5381
  for (let i = 0; i < input.length; i += 1) h = ((h << 5) + h + input.charCodeAt(i)) | 0
  return Math.abs(h)
}
function seeded(seed: number) {
  let s = seed >>> 0
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 0xffffffff }
}

export function cardSize(kind: string, media?: { w: number; h: number } | null, id = '') {
  const h = hash(id)
  if (media && ['image', 'video', 'web'].includes(kind)) {
    const width = 176 + (h % 5) * 20
    const ratio = media.h && media.w ? media.h / media.w : 0.75
    return { w: width, h: width * ratio + 66 }
  }
  if (kind === 'quote') return { w: 220 + (h % 3) * 20, h: 186 }
  if (kind === 'sample') return { w: 250, h: 208 }
  return { w: 232, h: 186 }
}

/** Clamp a card center inside the visible stage. Margins mirror
   groupPositions: 24px sides, 62px top, the floating dock at the bottom.
   pos is in the camera's world coordinates; an axis the card cannot fit
   is left alone rather than forcing a contradiction. */
export function clampToStage(
  pos: { x: number; y: number },
  size: { w: number; h: number },
  stage: { w: number; h: number },
  camera: { x: number; y: number; s: number },
): { x: number; y: number } {
  const width = size.w * camera.s
  const height = size.h * camera.s
  const minX = 24 + width / 2
  const maxX = stage.w - 24 - width / 2
  const minY = 62 + height / 2
  const maxY = stage.h - CANVAS_DOCK_CLEARANCE - height / 2
  const x = pos.x * camera.s + camera.x
  const y = pos.y * camera.s + camera.y
  return {
    x: ((minX <= maxX ? Math.min(Math.max(x, minX), maxX) : x) - camera.x) / camera.s,
    y: ((minY <= maxY ? Math.min(Math.max(y, minY), maxY) : y) - camera.y) / camera.s,
  }
}

/** Scatter/cardSize kind per canvas entity: doubts read as quotes, sample
   spaces get their own slightly wider card, everything else is a note. */
export function nodeKind(entity: string): string {
  if (entity === 'doubt') return 'quote'
  if (entity === 'sample') return 'sample'
  return 'note'
}

export function scatterLayout(items: ScatterItem[], viewport?: { w: number; h: number; heroW: number; heroH: number }) {
  const home = viewport && homeCamera(viewport)
  // The hero stays in viewport pixels. Reserve its full area in the home
  // camera's scaled world, including the camera's offset below stage center.
  const hero = viewport && home ? {
    w: Math.max(HERO.w, viewport.heroW / home.s),
    h: Math.max(HERO.h, (viewport.heroH + 2 * Math.abs(home.y - viewport.h / 2)) / home.s),
  } : HERO
  const ordered = [...items].sort(
    (a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt) || a.id.localeCompare(b.id),
  )
  const rand = seeded(7919)
  const nodes = ordered.map((item, index) => {
    const angle = index * 2.39996 + rand() * 0.5
    const radius = 210 + 112 * Math.sqrt(index + 1)
    const size = cardSize(item.kind)
    const jitter = (rand() - 0.5) * 7
    const angleRadians = Math.abs(jitter * Math.PI / 180)
    const height = Math.max(size.h, item.height ?? 0)
    const depth = item.pos ? 0 : (hash(item.id) % 13 - 6) / 100
    return {
      id: item.id,
      x: item.pos?.x ?? Math.cos(angle) * radius * 1.34,
      y: item.pos?.y ?? Math.sin(angle) * radius * 0.86,
      w: size.w, h: size.h, height, fixed: Boolean(item.pos), r: item.pos?.r ?? jitter, depth,
      outerW: size.w * Math.cos(angleRadians) + height * Math.sin(angleRadians),
      outerH: height * Math.cos(angleRadians) + size.w * Math.sin(angleRadians),
    }
  })
  const gap = 20
  function clearHero(node: typeof nodes[number]) {
    if (node.fixed) return false
    // The camera applies this extra movement to unpinned cards for parallax.
    const x = node.x + (home ? home.x / home.s * node.depth : 0)
    const y = node.y + (home ? home.y / home.s * node.depth : 0)
    const overlapX = (node.outerW + hero.w) / 2 + gap - Math.abs(x)
    const overlapY = (node.outerH + hero.h) / 2 + gap - Math.abs(y)
    if (overlapX <= 0 || overlapY <= 0) return false
    if (overlapX < overlapY) node.x += Math.sign(x || 1) * overlapX
    else node.y += Math.sign(y || 1) * overlapY
    return true
  }
  for (let step = 0; step < 240; step += 1) {
    let moved = false
    // Bias unpinned cards inside the visible stage before resolving overlaps,
    // so the hero and spacing resolution keeps the last word when they
    // conflict on a crowded canvas.
    if (home && viewport) {
      for (const node of nodes) {
        if (node.fixed) continue
        // The node transform adds its parallax offset on screen. Clamp the
        // visible position, not just the world anchor, or a card exactly at
        // the edge can still drift those last pixels under the dock.
        const visual = {
          x: node.x + home.x / home.s * node.depth,
          y: node.y + home.y / home.s * node.depth,
        }
        const clamped = clampToStage(visual, { w: node.w, h: node.height }, viewport, home)
        if (Math.abs(clamped.x - visual.x) > 0.01 || Math.abs(clamped.y - visual.y) > 0.01) {
          node.x += clamped.x - visual.x
          node.y += clamped.y - visual.y
          moved = true
        }
      }
    }
    for (let i = 0; i < nodes.length; i += 1) {
      const a = nodes[i]
      if (clearHero(a)) moved = true
      for (let j = i + 1; j < nodes.length; j += 1) {
        const b = nodes[j]
        if (a.fixed && b.fixed) continue
        const ox = (a.w + b.w) / 2 + gap - Math.abs(a.x - b.x)
        const oy = (a.h + b.h) / 2 + gap - Math.abs(a.y - b.y)
        if (ox <= 0 || oy <= 0) continue
        moved = true
        const horizontal = ox < oy
        const push = (horizontal ? ox : oy) / 2
        const dir = horizontal ? Math.sign(a.x - b.x || 1) : Math.sign(a.y - b.y || 1)
        const shareA = b.fixed ? 2 : a.fixed ? 0 : 1
        const shareB = a.fixed ? 2 : b.fixed ? 0 : 1
        if (horizontal) { a.x += dir * push * shareA; b.x -= dir * push * shareB }
        else { a.y += dir * push * shareA; b.y -= dir * push * shareB }
      }
    }
    if (!moved) break
  }
  // A neighbouring card can make the last move of a crowded layout.
  nodes.forEach(clearHero)
  return Object.fromEntries(nodes.map(n => [n.id, {
    x: Math.round(n.x), y: Math.round(n.y), r: n.r,
    d: n.depth,
  }]))
}

/** Scatter that never rearranges existing cards. Positions computed by an
   earlier pass are pinned inputs, so only genuinely new unpositioned cards
   receive a fresh position; everything already placed renders unchanged. */
export function stableScatterLayout(
  items: ScatterItem[],
  previous: Record<string, { x: number; y: number; r: number; d?: number }>,
  viewport?: { w: number; h: number; heroW: number; heroH: number },
) {
  const pinned = items.map(item => {
    if (item.pos) return item
    const prior = previous[item.id]
    return prior ? { ...item, pos: { x: prior.x, y: prior.y, r: prior.r } } : item
  })
  const laid = scatterLayout(pinned, viewport)
  for (const item of items) {
    // Pinning through `pos` reads as a manual placement and would zero the
    // parallax depth; restore the depth the card was first scattered with.
    const prior = previous[item.id]
    if (!item.pos && prior && laid[item.id]) laid[item.id].d = prior.d ?? 0
  }
  return laid
}

/** Positions are temporary and expressed in the home camera's world coordinates. */
export function groupPositions(
  cards: { id: string; kind: string; height?: number }[],
  stage: { w: number; h: number },
  hero: { w: number; h: number },
  camera: { x: number; y: number; s: number },
): Record<string, CanvasPos> {
  const positions: Record<string, CanvasPos> = {}
  const gap = 12
  const occupied = [{
    left: (stage.w - hero.w) / 2 - gap,
    right: (stage.w + hero.w) / 2 + gap,
    top: (stage.h - hero.h) / 2 - gap,
    bottom: (stage.h + hero.h) / 2 + gap,
  }]

  for (const { id, kind, height: measuredHeight } of cards) {
    const size = cardSize(kind)
    const width = size.w * camera.s
    const height = Math.max(size.h, measuredHeight ?? 0) * camera.s
    const candidates = []
    for (let x = 24 + width / 2; x + width / 2 <= stage.w - 24; x += 20) {
      for (let y = 62 + height / 2; y + height / 2 <= stage.h - CANVAS_DOCK_CLEARANCE; y += 20) {
        const rect = { left: x - width / 2, right: x + width / 2, top: y - height / 2, bottom: y + height / 2 }
        if (occupied.every(box => rect.right + gap <= box.left || rect.left - gap >= box.right
          || rect.bottom + gap <= box.top || rect.top - gap >= box.bottom)) {
          candidates.push({ x, y, rect, distance: Math.hypot(x - camera.x, y - camera.y) })
        }
      }
    }
    candidates.sort((a, b) => a.distance - b.distance)
    const closest = candidates[0]
    if (!closest) continue
    occupied.push(closest.rect)
    positions[id] = { x: (closest.x - camera.x) / camera.s, y: (closest.y - camera.y) / camera.s, r: 0 }
  }
  return positions
}
