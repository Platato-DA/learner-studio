import { apiFetch } from '@/shared/api/client'
import { randomUuid } from './random-uuid'
import type { components } from '@/contracts/generated/api'
import { packs, type Pack, type PackId } from './reasoning-packs'
import type { StudyTarget } from './workbench-entry'

export type PageOrigin = {
  kind: 'page'; course_id: string; material_id: string; version: string
  page: number; start: number; end: number; quote_digest: string
}
export type LabChange = Pack['changes'][number] | 'cloze'
export type LabRule = Pack['rules'][number]
export type LabInput = {
  origin: Extract<StudyTarget, { kind: 'pack' }> | PageOrigin
  change: LabChange
  rule: LabRule | null
}
type Request = LabInput & {
  request_id: string; run_id: string; rev: number; locale: 'zh-CN' | 'en'
} & ({ op: 'prepare' } | { op: 'reveal'; binding_ref: string })

type Pair<T> = [T, T]
type Comparison<T, D> = {
  before: Pair<T>; after: Pair<T>; derived: D; first_diff: string | null; oracle: string
}
type LogicRow = { badge: boolean; entered: boolean; converse: boolean; necessary: boolean; iff: boolean }
type Schemas = components['schemas']
type ExpandedKind = Exclude<Pack['kind'], 'trip' | 'grid' | 'logic'>
type NewProjections = {
  [K in ExpandedKind]: {
    view: Schemas[`Lab${Capitalize<K>}View`]
    comparison?: Comparison<K extends 'causation' ? boolean : string, Schemas[`Lab${Capitalize<K>}Details`]> &
      Pick<Schemas['LabPackComparison'], 'labels' | 'explanation' | 'rule_labels' | 'traces'>
  }
}
type Projections = NewProjections & {
  trip: {
    view: { kind: 'trip'; outKmh: number; backKmh: number; outHours: number }
    comparison?: Comparison<string, { hours: Pair<string>; km: Pair<string>; total_km: string; total_h: string }>
  }
  grid: {
    view: { kind: 'grid'; total: number; starred: number; both: number; blueBefore: number; blueAfter: number }
    comparison?: Comparison<string, { cells_before: number[]; cells_after: number[]; numerator: number; denominator: number }>
  }
  logic: {
    view: { kind: 'logic'; event: string; required: string; entered: boolean; badge: boolean }
    comparison?: Comparison<boolean, { rows: LogicRow[] }>
  }
  cloze: {
    view: { kind: 'cloze'; page: number; page_kind: 'page' | 'slide' | 'block'; left: string; right: string }
    comparison?: { original: string; source_verified: true }
  }
}
export type LabArtifact = {
  [K in keyof Projections]: Projections[K] & {
    kind: K; prompt: string; binding_ref: string; rule_ref: LabRule | null; change: LabChange
    state: 'await_prediction' | 'await_acceptance'; allowed: string[]
  }
}[keyof Projections]

export type Counterexample = Extract<LabArtifact, { kind: ExpandedKind }>

export type LabFailure = 'gone' | 'conflict' | 'invalid' | 'offline' | 'unsupported' |
  'needs_binding' | 'source_only' | 'no_witness'
export class LabError extends Error {
  constructor(readonly reason: LabFailure) { super(reason) }
}

function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}
function exact(value: unknown, fields: string): value is Record<string, unknown> {
  if (!object(value)) return false
  const keys = fields.split(' ')
  return Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key))
}
const text = (value: unknown) => typeof value === 'string' && !!value.trim()
const bool = (value: unknown) => typeof value === 'boolean'
const count = (value: unknown) => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const rational = (value: unknown) => typeof value === 'string' && /^\d+(\/[1-9]\d*)?$/.test(value)
const array = (v: unknown, size: number, check: (item: unknown) => boolean) =>
  Array.isArray(v) && v.length === size && v.every(check)
const knownActions = (v: unknown, names: string[]) =>
  Array.isArray(v) && v.length > 0 && v.every(action => names.includes(action))

function validView(a: Record<string, unknown>, request: Request) {
  const { view: v, response: r, profile } = a
  if (!object(v) || !object(r)) return false
  const origin = request.origin
  if (origin.kind === 'page') {
    return profile === null && v.kind === 'cloze' && exact(v, 'kind left right page_kind page') &&
      v.page === origin.page && ['page', 'slide', 'block'].some(k => k === v.page_kind) &&
      typeof v.left === 'string' && typeof v.right === 'string' &&
      exact(r, 'kind') && r.kind === 'self_check'
  }
  if (!Object.hasOwn(packs, origin.id)) return false
  const pack = packs[origin.id as PackId]
  if (v.kind !== pack.kind || !pack.changes.some(change => change === request.change) ||
    (request.rule !== null && !pack.rules.some(rule => rule === request.rule))) return false
  function numbers(name: string, keys: string, unit?: string) {
    return profile === name && exact(v, 'kind ' + keys) && keys.split(' ').every(key => count(v[key])) &&
      exact(r, unit ? 'kind unit' : 'kind') && r.kind === 'rational' && r.unit === unit
  }
  switch (origin.id) {
    case 'ride.home':
      return profile === 'trip.home.v1' && v.kind === 'trip' && exact(v, 'kind outKmh backKmh outHours') &&
        [v.outKmh, v.backKmh, v.outHours].every(count) && exact(r, 'kind unit') && r.kind === 'rational' && r.unit === 'km/h'
    case 'books.blue':
      return profile === 'cond_prob.grid.v1' && v.kind === 'grid' && exact(v, 'kind total starred both blueBefore blueAfter') &&
        v.total === 100 && [v.starred, v.both, v.blueBefore, v.blueAfter].every(count) && exact(r, 'kind') && r.kind === 'rational'
    case 'logic.badge':
      return profile === 'logic.necessity.v1' && v.kind === 'logic' && exact(v, 'kind event required entered badge') &&
        text(v.event) && text(v.required) && bool(v.entered) && bool(v.badge) && exact(r, 'kind') && r.kind === 'boolean'
    case 'bayes.screening': return numbers('bayes.base_rate.v1', 'population sensitivity specificity prevalence')
    case 'simpson.clinic': return numbers('simpson.reversals.v1', 'patientsPerClinic mildA severeA mildB severeB severeShareA')
    case 'berkson.filter': return numbers('causal.collider.v1', 'both aOnly bOnly neither')
    case 'ergodic.gamble': return numbers('decision.ergodicity.v1', 'gainPct lossPct betPct')
    case 'highdim.shell': return numbers('geometry.shell_volume.v1', 'innerNum innerDen dimAfter')
    case 'series.rearrangement': return numbers('calculus.series_rearrangement.v1', 'groups posPerNeg')
    case 'hash.birthday': return numbers('cs.birthday_collision.v1', 'buckets itemsAfter')
    case 'float.cancel': return numbers('cs.precision_cancel.v1', 'bigBefore bigAfter small precisionDigits')
    case 'braess.shortcut': return numbers('game.braess_paradox.v1', 'commuters ratePerMin fixedMinutes', 'min')
    case 'law.overdetermination':
      return profile === 'logic.but_for_causation.v1' && exact(v, 'kind actorA actorB outcome') &&
        [v.actorA, v.actorB, v.outcome].every(text) && exact(r, 'kind') && r.kind === 'boolean'
    default: return false
  }
}

const numericPair = (v: unknown) => array(v, 2, rational)
const screening = (v: unknown) => exact(v, 'tp fp fn tn') && Object.values(v).every(count)
const clinic = (v: unknown) => exact(v, 'mild severe cured_mild cured_severe rate') &&
  [v.mild, v.severe, v.cured_mild, v.cured_severe].every(count) && rational(v.rate)
const clinics = (v: unknown) => exact(v, 'A B') && clinic(v.A) && clinic(v.B)
const routes = (v: unknown, keys: string) => exact(v, keys) && Object.values(v).every(rational)
const trace = (v: unknown) => exact(v, 'before after') && text(v.before) && text(v.after)
const sets = (v: unknown) => Array.isArray(v) && v.length > 0 &&
  v.every(set => Array.isArray(set) && set.length > 0 && set.every(id => id === 'A' || id === 'B'))

function validComparison(c: unknown, view: Record<string, unknown>) {
  const { kind } = view
  if (kind === 'cloze') return exact(c, 'original source_verified') && text(c.original) && c.source_verified === true
  const extra = kind === 'simpson' || kind === 'bayes' ? ' labels explanation'
    : kind === 'collider' || kind === 'ergodicity' || kind === 'causation' ? ' explanation'
    : kind === 'birthday' ? ' rule_labels explanation'
    : kind === 'precision' ? ' rule_labels traces explanation' : ''
  if (!exact(c, 'before after derived first_diff oracle' + extra) || (extra && !text(c.explanation)) || !text(c.oracle) || !(c.first_diff === null || text(c.first_diff))) return false
  const check = kind === 'logic' || kind === 'causation' ? bool : rational
  if (!array(c.before, 2, check) || !array(c.after, 2, check)) return false
  const d = c.derived
  if (kind === 'trip') return exact(d, 'hours km total_km total_h') && array(d.hours, 2, rational) &&
    array(d.km, 2, rational) && rational(d.total_km) && rational(d.total_h)
  if (kind === 'grid') return exact(d, 'cells_before cells_after numerator denominator') &&
    array(d.cells_before, 4, count) && array(d.cells_after, 4, count) && count(d.numerator) && count(d.denominator)
  if (kind === 'bayes' || kind === 'simpson') {
    const stage = kind === 'bayes' ? screening : clinics
    return array(c.labels, 2, text) && exact(d, 'before after') && stage(d.before) && stage(d.after)
  }
  if (kind === 'collider') return exact(d, 'cells_before cells_after total admitted a_passed b_passed') &&
    array(d.cells_before, 4, count) && array(d.cells_after, 4, count) && [d.total, d.admitted, d.a_passed, d.b_passed].every(count)
  if (kind === 'ergodicity') return exact(d, 'heads tails round_mean variance paths kelly_fraction break_even_fraction kelly_pair half_stake_pair half_kelly_pair') &&
    array(d.paths, 4, rational) && Object.entries(d).every(([key, value]) => key === 'paths' || rational(value))
  if (kind === 'shell') return exact(d, 'core_by_dimension') && array(d.core_by_dimension, Number(view.dimAfter), rational)
  if (kind === 'series') return exact(d, 'terms_before terms_after sums_before sums_after') && count(d.terms_before) && count(d.terms_after) &&
    array(d.sums_before, Number(view.groups), rational) && array(d.sums_after, Number(view.groups), rational)
  if (kind === 'birthday') return exact(d, 'pair_counts linear single_target') && Object.values(d).every(numericPair) &&
    exact(c.rule_labels, 'linear single_target any_pair') && Object.values(c.rule_labels).every(text)
  if (kind === 'precision') return exact(d, 'precision_digits exact_sums rounded_sums residuals differences') &&
    rational(d.precision_digits) && [d.exact_sums, d.rounded_sums, d.residuals, d.differences].every(numericPair) &&
    exact(c.rule_labels, 'add_first cancel_first') && Object.values(c.rule_labels).every(text) &&
    exact(c.traces, 'add_first cancel_first') && Object.values(c.traces).every(trace)
  if (kind === 'braess') return exact(d, 'flows_before flows_after minutes_after delay_minutes') &&
    routes(d.flows_before, 'SAT SBT') && routes(d.flows_after, 'SAT SBT SABT') &&
    routes(d.minutes_after, 'SAT SBT SABT') && rational(d.delay_minutes)
  if (kind === 'causation') return exact(d, 'without_a_before without_a_after minimal_sets_before minimal_sets_after') &&
    bool(d.without_a_before) && bool(d.without_a_after) && sets(d.minimal_sets_before) && sets(d.minimal_sets_after)
  return kind === 'logic' && exact(d, 'rows') && array(d.rows, 4, row =>
    exact(row, 'entered badge necessary converse iff') && Object.values(row).every(bool))
}

function decode(a: unknown, request: Request): LabArtifact {
  const invalid = new LabError('unsupported')
  if (!object(a) || a.schema !== 'lab-artifact.v1' || a.mode !== 'teaching' ||
      a.request_id !== request.request_id || a.run_id !== request.run_id || a.rev !== request.rev ||
      a.change !== request.change || !object(a.origin)) throw invalid
  const origin = a.origin
  if (Object.keys(origin).length !== Object.keys(request.origin).length ||
      Object.entries(request.origin).some(([k, value]) => origin[k] !== value)) throw invalid
  const fields = 'schema mode request_id run_id rev origin change state allowed'
  if (a.state === 'needs_binding' || a.state === 'no_witness' || a.state === 'source_only') {
    if (!text(a.reason_code) || !knownActions(a.allowed, ['reselect', 'source', 'dismiss', 'revise']) ||
        !('checked_count' in a ? count(a.checked_count) && exact(a, fields + ' reason_code checked_count') : exact(a, fields + ' reason_code'))) throw invalid
    throw new LabError(a.state)
  }
  const reveal = request.op === 'reveal'
  if (!exact(a, fields + ' profile binding_ref rule_ref view prompt response' + (reveal ? ' comparison' : '')) ||
      a.rule_ref !== request.rule || !text(a.prompt) || typeof a.binding_ref !== 'string' || !/^[a-f0-9]{64}$/.test(a.binding_ref) ||
      !validView(a, request) || !object(a.view)) throw invalid
  if (reveal) {
    if (a.state !== 'await_acceptance' || a.binding_ref !== request.binding_ref ||
        !knownActions(a.allowed, ['revise', 'undo', 'dismiss']) || !validComparison(a.comparison, a.view)) throw invalid
  } else if (a.state !== 'await_prediction' || !knownActions(a.allowed, ['predict', 'reveal', 'dismiss'])) throw invalid
  // A local discriminant keeps each widget's view and comparison paired.
  return { ...a, kind: a.view.kind } as LabArtifact
}

export async function previewLab(request: Request, signal: AbortSignal) {
  const response = await apiFetch('/api/reasoning-labs/preview', {
    method: 'POST', mode: 'same-origin', credentials: 'same-origin', cache: 'no-store', signal,
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(request),
  })
  if (!response.ok) throw new LabError(labFailure(response))
  return decode(await response.json().catch(() => null), request)
}

export type LabStep = { input: LabInput; binding?: string; rerun?: boolean }

/** A changed rule needs a fresh binding before either workbench can reveal its result. */
export async function runLabStep(step: LabStep, runId: string, language: 'zh' | 'en',
    nextRevision: () => number, signal: AbortSignal, current: () => boolean) {
  const request = (binding?: string) => previewLab({
    ...step.input, request_id: randomUuid(), run_id: runId, rev: nextRevision(),
    locale: language === 'zh' ? 'zh-CN' : 'en',
    ...(binding ? { op: 'reveal', binding_ref: binding } : { op: 'prepare' }),
  }, signal)
  const artifact = await request(step.binding)
  if (step.rerun && current() && artifact.allowed.includes('reveal')) return request(artifact.binding_ref)
  return artifact
}

export function labFailure(error: unknown): LabFailure {
  if (error instanceof LabError) return error.reason
  switch (object(error) && error.status) {
    case 401: case 403: case 404: return 'gone'
    case 409: return 'conflict'
    case 422: return 'invalid'
    default: return 'offline'
  }
}

/** DOM selections are UTF-16. Never round a split surrogate into the next word. */
export function codePointRange(value: string, start: number, end: number) {
  const points = Array.from(value)
  const offsets = [0]
  for (const point of points) offsets.push(offsets[offsets.length - 1] + point.length)
  const left = offsets.indexOf(start)
  const right = offsets.indexOf(end)
  if (left < 0 || right <= left) throw new LabError('invalid')
  return { start: left, end: right }
}

export function utf16Range(value: string, start: number, end: number) {
  const points = Array.from(value)
  if (!count(start) || !count(end) || start >= end || end > points.length) throw new LabError('invalid')
  return { start: points.slice(0, start).join('').length, end: points.slice(0, end).join('').length }
}

export async function quoteDigest(quote: string) {
  const bytes = new TextEncoder().encode(quote)
  const digest = globalThis.crypto?.subtle
    ? new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
    : sha256(bytes)
  return Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('')
}

// FIPS 180-4, for short UTF-8 selections on plain HTTP where SubtleCrypto is absent.
function sha256(bytes: Uint8Array) {
  const k = [
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2,
  ]
  const hash = new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19])
  const block = new Uint8Array(Math.ceil((bytes.length + 9) / 64) * 64)
  block.set(bytes)
  block[bytes.length] = 128
  const data = new DataView(block.buffer)
  data.setUint32(block.length - 4, bytes.length * 8)
  const w = new Uint32Array(64)
  const rotate = (x: number, n: number) => x >>> n | x << (32 - n)
  for (let offset = 0; offset < block.length; offset += 64) {
    let [a,b,c,d,e,f,g,h] = hash
    for (let i = 0; i < 64; i++) {
      const x = w[i - 15], y = w[i - 2]
      w[i] = i < 16 ? data.getUint32(offset + 4 * i) :
        w[i - 16] + (rotate(x, 7) ^ rotate(x, 18) ^ x >>> 3) +
        w[i - 7] + (rotate(y, 17) ^ rotate(y, 19) ^ y >>> 10)
      const t1 = h + (rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25)) + ((e & f) ^ (~e & g)) + k[i] + w[i]
      const t2 = (rotate(a, 2) ^ rotate(a, 13) ^ rotate(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))
      h = g; g = f; f = e; e = d + t1 | 0; d = c; c = b; b = a; a = t1 + t2 | 0
    }
    ;[a,b,c,d,e,f,g,h].forEach((value, i) => { hash[i] += value })
  }
  const output = new DataView(new ArrayBuffer(32))
  hash.forEach((word, i) => output.setUint32(i * 4, word))
  return new Uint8Array(output.buffer)
}
