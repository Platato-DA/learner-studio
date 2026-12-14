export interface CanvasPos { x: number; y: number; r: number }
export const HERO = { w: 540, h: 372 } as const
export const CANVAS_DOCK_CLEARANCE = 84
const SLOT_GAP = 12
const MEASUREMENT_PADDING = 2

interface Size { w: number; h: number }
interface Viewport extends Size { heroW: number; heroH: number; dockClearance?: number; camera?: Camera }
interface Camera { x: number; y: number; s: number }
interface ScatterItem { id: string; createdAt: string; kind: string; height?: number; pos?: CanvasPos | null; builtIn?: boolean }
interface Rect { left: number; top: number; right: number; bottom: number }
export interface ScatterPosition extends CanvasPos { d: number; overflow?: boolean }

export function homeCamera({ w, h }: { w: number; h: number }) {
  const scale = w < 760 ? 0.66 : w < 1040 ? 0.8 : w < 1400 ? 0.92 : 1
  return { x: w / 2, y: h / 2 + 8, s: h < 700 ? Math.min(scale, 0.6) : scale }
}

export function hash(input: string): number {
  let h = 5381
  for (let i = 0; i < input.length; i += 1) h = ((h << 5) + h + input.charCodeAt(i)) | 0
  return Math.abs(h)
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
  stage: Size & { dockClearance?: number },
  camera: { x: number; y: number; s: number },
): { x: number; y: number } {
  const width = size.w * camera.s
  const height = size.h * camera.s
  const minX = 24 + width / 2
  const maxX = stage.w - 24 - width / 2
  const minY = 62 + height / 2
  const maxY = stage.h - (stage.dockClearance ?? CANVAS_DOCK_CLEARANCE) - height / 2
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

/** Axis-aligned footprint of the rotated article, in world units. */
export function rotatedSize({ w, h }: Size, degrees: number): Size {
  const angle = degrees * Math.PI / 180
  const cos = Math.abs(Math.cos(angle))
  const sin = Math.abs(Math.sin(angle))
  return { w: w * cos + h * sin, h: h * cos + w * sin }
}

function box(x: number, y: number, size: Size): Rect {
  return { left: x - size.w / 2, right: x + size.w / 2, top: y - size.h / 2, bottom: y + size.h / 2 }
}

/** Limit the relative drift during a pan/zoom to less than the gap:
 * two cards at opposite depth extremes move at most 32 * 0.12 world px. */
export function parallaxOffset(camera: Camera, home: Camera) {
  const limit = (value: number, origin: number) => Math.max(origin - 32, Math.min(value, origin + 32))
  return {
    x: limit(camera.x / camera.s, home.x / home.s),
    y: limit(camera.y / camera.s, home.y / home.s),
  }
}

function usableBounds(stage: Size & { dockClearance?: number }): Rect {
  return { left: 24, right: stage.w - 24, top: 62, bottom: stage.h - (stage.dockClearance ?? CANVAS_DOCK_CLEARANCE) }
}

function footprint(item: ScatterItem, rotation: number) {
  const card = cardSize(item.kind)
  const height = item.height || card.h
  const rotated = rotatedSize({ w: card.w, h: height }, rotation)
  // The hover state straightens, raises and enlarges the article.
  return {
    w: Math.max(rotated.w, card.w * 1.025),
    h: Math.max(rotated.h, height * 1.025 + 8),
  }
}

/** At least one complete card must fit beside, above or below the hero.
 * Account for the same rounded screen boxes and gap as vacantCenter. */
export function maximumVisibleScale(items: ScatterItem[], stage: Viewport) {
  if (!items.length) return Infinity
  const bounds = usableBounds(stage)
  const hero = box(stage.w / 2, stage.h / 2, { w: stage.heroW, h: stage.heroH })
  const usable = (span: number) => Math.floor(span - MEASUREMENT_PADDING) - 0.001
  const width = usable(bounds.right - bounds.left)
  const height = usable(bounds.bottom - bounds.top)
  const side = usable(Math.max(hero.left - bounds.left, bounds.right - hero.right) - SLOT_GAP)
  const end = usable(Math.max(hero.top - bounds.top, bounds.bottom - hero.bottom) - SLOT_GAP)
  let limit = 0
  for (const item of items) {
    const size = footprint(item, item.pos?.r ?? (hash(item.id) % 61 - 30) / 10)
    limit = Math.max(limit, Math.min(side / size.w, height / size.h), Math.min(width / size.w, end / size.h))
  }
  return limit
}

function clear(rect: Rect, other: Rect, gap: number) {
  // World-to-screen round trips can differ by a fraction of a CSS pixel.
  gap -= 0.001
  return rect.left >= other.right + gap || rect.right <= other.left - gap
    || rect.top >= other.bottom + gap || rect.bottom <= other.top - gap
}

/** A free rectangle can slide until it touches an occupied edge or a
 * stage boundary. Try those exact coordinates instead of nudging neighbours
 * or rounding the last position back into another rectangle. */
function vacantCenter(
  bounds: Rect, size: Size, occupied: Rect[], preferred: { x: number; y: number }, gap: number,
) {
  const minX = bounds.left + size.w / 2
  const maxX = bounds.right - size.w / 2
  const minY = bounds.top + size.h / 2
  const maxY = bounds.bottom - size.h / 2
  if (maxX < minX || maxY < minY) return null
  const x = Math.max(minX, Math.min(maxX, preferred.x))
  const y = Math.max(minY, Math.min(maxY, preferred.y))
  const fits = (cx: number, cy: number) => {
    const rect = box(cx, cy, size)
    return occupied.every(other => clear(rect, other, gap))
  }
  if (fits(x, y)) return { x, y }
  const xs = new Set([x, minX, maxX])
  const ys = new Set([y, minY, maxY])
  for (const rect of occupied) {
    xs.add(rect.left - gap - size.w / 2)
    xs.add(rect.right + gap + size.w / 2)
    ys.add(rect.top - gap - size.h / 2)
    ys.add(rect.bottom + gap + size.h / 2)
  }
  let best: { x: number; y: number } | null = null
  let distance = Infinity
  for (const cx of xs) {
    if (cx < minX || cx > maxX) continue
    for (const cy of ys) {
      if (cy < minY || cy > maxY) continue
      const next = (cx - x) ** 2 + (cy - y) ** 2
      if (next < distance && fits(cx, cy)) {
        best = { x: cx, y: cy }
        distance = next
      }
    }
  }
  return best
}

export function scatterLayout(items: ScatterItem[], viewport?: Viewport) {
  return stableScatterLayout(items, {}, viewport)
}

/** Fixed coordinates are an explicit contract. Previous display positions
 * are preferences: keep each valid one exactly, fitting only stale positions
 * into the new stage. Place newcomers after all existing footprints. */
export function stableScatterLayout(
  items: ScatterItem[],
  previous: Record<string, CanvasPos & { d?: number; overflow?: boolean }>,
  viewport?: Viewport,
): Record<string, ScatterPosition> {
  const stage = viewport ?? { w: 2000, h: 1500, heroW: HERO.w, heroH: HERO.h }
  const home = viewport ? homeCamera(stage) : { x: stage.w / 2, y: stage.h / 2, s: 1 }
  const gap = viewport ? SLOT_GAP : 20
  const bounds = usableBounds(stage)
  const hero = box(stage.w / 2, stage.h / 2, { w: stage.heroW, h: stage.heroH })
  const occupied = [hero]
  // The hero and dock stay fixed in pixels. Project every footprint with
  // the same transform and bounded depth offset as the rendered world.
  const camera = stage.camera ?? home
  const offset = parallaxOffset(camera, home)
  const result: Record<string, ScatterPosition> = {}
  let overflowLeft = stage.w + gap
  const priority = (item: ScatterItem) => {
    if (item.pos) return 0
    const prior = previous[item.id]
    if (!prior) return 3
    return prior.overflow ? 2 : 1
  }
  const ordered = [...items].sort((a, b) => {
    const rank = priority(a)
    const order = rank - priority(b)
    if (order || rank < 2) return order
    if (rank === 2) return previous[a.id].x - previous[b.id].x
    // Reconstruct the same insertion order after reload, independent of
    // API result order. Samples and review cards predate user captures.
    return Number(Boolean(b.builtIn)) - Number(Boolean(a.builtIn))
      || Date.parse(a.createdAt) - Date.parse(b.createdAt) || a.id.localeCompare(b.id)
  })
  for (const [index, item] of ordered.entries()) {
    const prior = previous[item.id]
    const idHash = hash(item.id)
    const r = item.pos?.r ?? prior?.r ?? (idHash % 61 - 30) / 10
    const d = item.pos || !viewport ? 0 : prior?.d ?? (idHash % 13 - 6) / 100
    const shape = footprint(item, r)
    const size = {
      w: Math.ceil(shape.w * camera.s) + MEASUREMENT_PADDING,
      h: Math.ceil(shape.h * camera.s) + MEASUREMENT_PADDING,
    }
    const originX = camera.x + offset.x * d * camera.s
    const originY = camera.y + offset.y * d * camera.s
    const anchor = item.pos ?? prior
    const preferred = anchor ? {
      x: originX + anchor.x * camera.s,
      y: originY + anchor.y * camera.s,
    } : {
      x: index % 2 === 0 ? stage.w : 0,
      y: index % 4 < 2 ? 0 : stage.h,
    }
    const center = item.pos ? preferred : vacantCenter(bounds, size, occupied, preferred, gap)
    if (!center) {
      // A separate horizontal strip is reachable by panning, tabbing or
      // switching to the feed. It never reserves a partly visible slot.
      const x = overflowLeft + size.w / 2
      const y = bounds.top + size.h / 2
      overflowLeft = x + size.w / 2 + gap
      result[item.id] = { x: (x - camera.x) / camera.s, y: (y - camera.y) / camera.s, r, d: 0, overflow: true }
      continue
    }
    occupied.push(box(center.x, center.y, size))
    result[item.id] = anchor && Math.abs(center.x - preferred.x) < 0.001 && Math.abs(center.y - preferred.y) < 0.001
      ? { x: anchor.x, y: anchor.y, r, d }
      : { x: (center.x - originX) / camera.s, y: (center.y - originY) / camera.s, r, d }
  }
  return result
}

/** Temporary group previews use the same screen-space collision rules. */
export function groupPositions(
  cards: { id: string; kind: string; height?: number }[],
  stage: Size,
  hero: Size,
  camera: Camera,
): Record<string, CanvasPos> {
  const positions: Record<string, CanvasPos> = {}
  const bounds = usableBounds(stage)
  const occupied = [box(stage.w / 2, stage.h / 2, hero)]
  for (const { id, kind, height } of cards) {
    const card = cardSize(kind)
    const size = { w: card.w * camera.s, h: Math.max(card.h, height ?? 0) * camera.s }
    const center = vacantCenter(bounds, size, occupied, camera, 12)
    if (!center) continue
    occupied.push(box(center.x, center.y, size))
    positions[id] = { x: (center.x - camera.x) / camera.s, y: (center.y - camera.y) / camera.s, r: 0 }
  }
  return positions
}
