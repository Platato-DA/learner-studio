import type { SchemaLabPackOrigin } from '@/contracts/generated/api'

// The canvas, course turn and rule buttons share one closed vocabulary.
export const packs = {
  'ride.home': { kind: 'trip', changes: ['home', 'equal_time'], rules: ['simple_mean', 'fixed_time', 'total_rate'] },
  'books.blue': { kind: 'grid', changes: ['grow_blue', 'swap_given'], rules: ['reverse', 'given'] },
  'logic.badge': { kind: 'logic', changes: ['stay_out', 'enter_without_badge'], rules: ['converse', 'necessary', 'iff'] },
  'bayes.screening': { kind: 'bayes', changes: ['lower_prevalence'], rules: ['sensitivity', 'positive_predictive_value'] },
  'simpson.clinic': { kind: 'simpson', changes: ['shift_case_mix'], rules: ['pooled', 'equal_weights'] },
  'berkson.filter': { kind: 'collider', changes: ['admit_either'], rules: ['given_a', 'pool_rate'] },
  'ergodic.gamble': { kind: 'ergodicity', changes: ['add_volatility'], rules: ['ensemble_mean', 'time_compound'] },
  'highdim.shell': { kind: 'shell', changes: ['raise_dimension'], rules: ['linear_shell', 'volume_shell'] },
  'series.rearrangement': { kind: 'series', changes: ['rearrange'], rules: ['order_invariant', 'rearranged_sum'] },
  'hash.birthday': { kind: 'birthday', changes: ['add_keys'], rules: ['linear', 'single_target', 'any_pair'] },
  'float.cancel': { kind: 'precision', changes: ['increase_big'], rules: ['add_first', 'cancel_first'] },
  'braess.shortcut': { kind: 'braess', changes: ['open_shortcut'], rules: ['social_optimum', 'nash_equilibrium'] },
  'law.overdetermination': { kind: 'causation', changes: ['add_cause_b'], rules: ['but_for', 'ness'] },
} as const satisfies Record<SchemaLabPackOrigin['id'], {
  kind: string; changes: readonly string[]; rules: readonly string[]
}>

export type PackId = keyof typeof packs
export type Pack = typeof packs[PackId]

export const groups = {
  basics: ['ride.home', 'books.blue', 'logic.badge'],
  probability: ['bayes.screening', 'simpson.clinic'],
  decision: ['berkson.filter', 'ergodic.gamble'],
  math: ['highdim.shell', 'series.rearrangement'],
  computing: ['hash.birthday', 'float.cancel'],
  gameLaw: ['braess.shortcut', 'law.overdetermination'],
} as const satisfies Record<string, readonly PackId[]>
