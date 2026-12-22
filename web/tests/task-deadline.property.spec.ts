import fc from 'fast-check'
import { expect, it } from 'vitest'
import { deadlineToIso, localDeadlineIssue, localDeadlineValue, validLocalDeadline } from '@/lib/learner-studio'

it('P6 accepts exactly representable in-range local calendar fields', () => {
  const decimal = (n: number) => String(n).padStart(2, '0')
  const fields = fc.tuple(fc.integer({ min: 1950, max: 2150 }), fc.integer({ min: 0, max: 15 }),
    fc.integer({ min: 0, max: 34 }), fc.integer({ min: 0, max: 25 }), fc.integer({ min: 0, max: 65 }))
  fc.assert(fc.property(fields, ([year, month, day, hour, minute]) => {
    const value = `${year}-${decimal(month)}-${decimal(day)}T${decimal(hour)}:${decimal(minute)}`
    const date = new Date(year, month - 1, day, hour, minute)
    const exact = year >= 2000 && year <= 2100 && date.getMonth() + 1 === month && date.getDate() === day
      && date.getHours() === hour && date.getMinutes() === minute
    expect(validLocalDeadline(value)).toBe(exact)
    if (exact) expect(localDeadlineValue(deadlineToIso(value))).toBe(value)
    else expect(() => deadlineToIso(value)).toThrow()
  }), { numRuns: 300 })
  fc.assert(fc.property(fc.string(), value => {
    if (value === '') expect(deadlineToIso(value)).toBeNull()
    else if (!validLocalDeadline(value)) expect(() => deadlineToIso(value)).toThrow()
  }))
})

it('names a missing calendar day separately from an out-of-range year', () => {
  expect(localDeadlineIssue('')).toBe('')
  expect(localDeadlineIssue('', true)).toBe('invalid_day')
  expect(localDeadlineIssue('2026-02-30')).toBe('invalid_day')
  expect(localDeadlineIssue('2026-02-28')).toBe('')
  expect(localDeadlineIssue('1999-12-31')).toBe('year_range')
  expect(localDeadlineIssue('2101-01-01')).toBe('year_range')
  expect(localDeadlineIssue('2100-12-31')).toBe('')
})
