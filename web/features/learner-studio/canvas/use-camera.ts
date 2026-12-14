'use client'

import { useCallback, useEffect, useRef, type RefObject } from 'react'
import { parallaxOffset } from './scatter-layout'

export interface CamTarget { x: number; y: number; s: number }
interface Cam extends CamTarget {
  vx: number; vy: number; vs: number
  tx: number; ty: number; ts: number
  raf: number
  stiffness?: number
  damping?: number
}

export const ZOOM_MIN = 0.3
export const ZOOM_MAX = 2.2
export function clampScale(value: number): number {
  return Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, value))
}

export function reducedMotion(): boolean {
  return typeof window !== 'undefined'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

interface FlyOptions {
  instant?: boolean
  stiffness?: number
  damping?: number
}

/** Spring camera for the canvas: spring k=90 / d=17 with an instant mode. */
export function useCamera(
  stageRef: RefObject<HTMLElement | null>,
  worldRef: RefObject<HTMLElement | null>,
  homeRef: RefObject<CamTarget | null>,
) {
  const cam = useRef<Cam>({ x: 0, y: 0, s: 1, vx: 0, vy: 0, vs: 0, tx: 0, ty: 0, ts: 1, raf: 0 })

  const apply = useCallback(() => {
    const c = cam.current
    const world = worldRef.current
    const stage = stageRef.current
    if (!world || !stage) return
    world.style.transform = `translate3d(${c.x}px, ${c.y}px, 0) scale(${c.s})`
    const offset = parallaxOffset(c, homeRef.current ?? c)
    world.style.setProperty('--px', `${offset.x}px`)
    world.style.setProperty('--py', `${offset.y}px`)
    stage.style.setProperty('--grid-x', `${c.x}px`)
    stage.style.setProperty('--grid-y', `${c.y}px`)
    stage.style.setProperty('--grid-size', `${28 * c.s}px`)
  }, [homeRef, stageRef, worldRef])

  // Named function expression: the inner `tick` binds inside its own body,
  // so the self-rescheduling rAF below never touches the outer binding.
  const tick = useCallback(function tick() {
    const c = cam.current
    const k = c.stiffness ?? 90
    const d = c.damping ?? 17
    const dt = 1 / 60
    c.vx += (k * (c.tx - c.x) - d * c.vx) * dt
    c.vy += (k * (c.ty - c.y) - d * c.vy) * dt
    c.vs += (k * (c.ts - c.s) - d * c.vs) * dt
    c.x += c.vx * dt
    c.y += c.vy * dt
    c.s += c.vs * dt
    apply()
    const idle = Math.abs(c.tx - c.x) < 0.2 && Math.abs(c.ty - c.y) < 0.2
      && Math.abs(c.ts - c.s) < 0.0005 && Math.abs(c.vx) + Math.abs(c.vy) < 0.5
    if (idle) {
      Object.assign(c, { x: c.tx, y: c.ty, s: c.ts, vx: 0, vy: 0, vs: 0, raf: 0 })
      apply()
      return
    }
    c.raf = requestAnimationFrame(tick)
  }, [apply])

  const flyTo = useCallback((target: CamTarget, options: FlyOptions = {}) => {
    const c = cam.current
    Object.assign(c, {
      tx: target.x, ty: target.y, ts: clampScale(target.s),
      stiffness: options.stiffness ?? 90, damping: options.damping ?? 17,
    })
    if (options.instant || reducedMotion()) {
      cancelAnimationFrame(c.raf)
      Object.assign(c, { x: c.tx, y: c.ty, s: c.ts, vx: 0, vy: 0, vs: 0, raf: 0 })
      apply()
      return
    }
    if (!c.raf) c.raf = requestAnimationFrame(tick)
  }, [apply, tick])

  const halt = useCallback(() => {
    const c = cam.current
    cancelAnimationFrame(c.raf)
    Object.assign(c, { raf: 0, vx: 0, vy: 0, vs: 0, tx: c.x, ty: c.y, ts: c.s })
  }, [])

  useEffect(() => () => cancelAnimationFrame(cam.current.raf), [])

  return { cam, flyTo, halt }
}
