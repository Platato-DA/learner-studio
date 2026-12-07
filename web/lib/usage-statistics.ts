// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import type { components } from '@/contracts/generated/api'
import { requestJson } from '@/shared/api/client'

export type UsageStatistics = components['schemas']['UsageStatistics']
export type DailyUsage = components['schemas']['DailyUsage'] & {
  prompt_tokens?: number
  completion_tokens?: number
}

export interface ModelUsageRates {
  currency: 'CNY' | 'USD' | 'EUR'
  input_rate: number
  output_rate: number
}

export async function fetchModelUsageRates(signal?: AbortSignal): Promise<ModelUsageRates | undefined> {
  const response = await requestJson<{ ui: { model_usage_rates?: ModelUsageRates | null } }>(
    '/api/settings', { signal, scope: 'settings' }
  )
  return response.ui?.model_usage_rates ?? undefined
}

export function saveModelUsageRates(rates: ModelUsageRates) {
  return requestJson('/api/settings/ui', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model_usage_rates: rates }),
    scope: 'settings',
  })
}

export function modelUsageCost(inputTokens: number, outputTokens: number, inputRate: number, outputRate: number) {
  const cost = inputTokens / 1_000_000 * inputRate + outputTokens / 1_000_000 * outputRate
  return Number.isFinite(cost) ? cost : null
}

export async function fetchUsageStatistics(
  year: number,
  signal?: AbortSignal
): Promise<UsageStatistics> {
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  const query = new URLSearchParams({ year: String(year), timezone })
  return requestJson<UsageStatistics>(`/api/settings/usage?${query}`, { signal, scope: 'settings' })
}

export function usageYear(value: string | null, current: number): number {
  const year = Number(value)
  return Number.isInteger(year) && year >= 1970 && year <= current ? year : current
}

/** UTC calendar arithmetic avoids DST gaps; the API already bins in local time. */
export function activityCalendar(days: readonly DailyUsage[], year: number) {
  const byDate = new Map(days.map(day => [day.date, day]))
  const start = new Date(Date.UTC(year, 0, 1))
  const offset = (start.getUTCDay() + 6) % 7
  const dates: DailyUsage[] = []
  for (
    let day = new Date(start);
    day.getUTCFullYear() === year;
    day.setUTCDate(day.getUTCDate() + 1)
  ) {
    const date = day.toISOString().slice(0, 10)
    dates.push(
      byDate.get(date) ?? {
        date, prompt_tokens: 0, completion_tokens: 0, total_tokens: 0,
        total_calls: 0, turns: 0, tracked_turns: 0,
      }
    )
  }
  const weeks: (DailyUsage | null)[][] = []
  for (let week = 0; week < Math.ceil((offset + dates.length) / 7); week++) {
    weeks.push(
      Array.from({ length: 7 }, (_, weekday) => dates[week * 7 + weekday - offset] ?? null)
    )
  }
  return { weeks, dates, offset }
}
