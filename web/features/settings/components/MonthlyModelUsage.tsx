'use client'

import { useLocalCalendarDay } from '@/hooks/useLocalCalendarDay'
import { useEffect, useRef, useState } from 'react'

import {
  fetchModelUsageRates,
  modelUsageCost,
  saveModelUsageRates,
  type DailyUsage,
  type ModelUsageRates,
} from '@/lib/usage-statistics'

const style =
  'mt-1.5 min-h-10 w-full rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-1.5 text-sm'
const currencies: ModelUsageRates['currency'][] = ['CNY', 'USD', 'EUR']

const copy = {
  en: {
    heading: 'This month’s model usage',
    tokens: (value: string) => `${value} tokens recorded`,
    estimate: (value: string) => `Estimated cost ${value}`,
    explain:
      'Enter one input rate and one output rate per million tokens. The estimate uses those rates for all models. Check your provider’s invoice for actual charges.',
    partial:
      'Some recorded tokens don’t have an input and output breakdown. The estimate covers the tokens that do.',
    currency: 'Currency',
    input: 'Input rate',
    output: 'Output rate',
    save: 'Save rates',
    saving: 'Saving…',
    saved: 'Rates saved.',
    error: 'Couldn’t save rates. Try again.',
  },
  zh: {
    heading: '本月模型用量',
    tokens: (value: string) => `已记录 ${value} 个 Token`,
    estimate: (value: string) => `估算费用 ${value}`,
    explain:
      '请填写每百万 Token 的输入和输出单价。所有模型按这组费率估算，实际费用以供应商账单为准。',
    partial: '部分历史用量缺少输入或输出明细。估算仅覆盖有明细的 Token。',
    currency: '货币',
    input: '输入单价',
    output: '输出单价',
    save: '保存单价',
    saving: '正在保存…',
    saved: '单价已保存。',
    error: '单价未保存，请重试。',
  },
}

export default function MonthlyModelUsage({
  days,
  locale,
}: {
  days: readonly DailyUsage[]
  locale: string
}) {
  const strings = copy[locale?.startsWith('zh') ? 'zh' : 'en']
  const day = useLocalCalendarDay()
  const month = day.slice(0, 7)
  const totals = days
    .filter(row => row.date.startsWith(month) && row.date <= day)
    .reduce(
      (sum, row) => ({
        input: sum.input + (row.prompt_tokens ?? 0),
        output: sum.output + (row.completion_tokens ?? 0),
        total: sum.total + row.total_tokens,
      }),
      { input: 0, output: 0, total: 0 }
    )

  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const [currency, setCurrency] = useState<ModelUsageRates['currency']>('CNY')
  const [status, setStatus] = useState<'saving' | 'saved' | 'error' | null>(null)
  const edited = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    void fetchModelUsageRates(controller.signal)
      .then(rates => {
        if (rates && !edited.current && !controller.signal.aborted) {
          setInput(String(rates.input_rate))
          setOutput(String(rates.output_rate))
          setCurrency(rates.currency)
        }
      })
      .catch(() => {})
    return () => controller.abort()
  }, [])

  const inputRate = Number(input)
  const outputRate = Number(output)
  const valid =
    Boolean(input.trim() && output.trim()) &&
    [inputRate, outputRate].every(rate => Number.isFinite(rate) && rate >= 0)
  const hasBreakdown = totals.input > 0 || totals.output > 0 || totals.total === 0
  const estimate =
    valid && hasBreakdown
      ? modelUsageCost(totals.input, totals.output, inputRate, outputRate)
      : null
  const format = new Intl.NumberFormat(locale, {
    currency,
    style: 'currency',
    maximumFractionDigits: 4,
  })

  async function save() {
    if (!valid || status === 'saving') return
    edited.current = true
    setStatus('saving')
    try {
      await saveModelUsageRates({ input_rate: inputRate, output_rate: outputRate, currency })
      setStatus('saved')
    } catch {
      setStatus('error')
    }
  }

  function edit() {
    edited.current = true
    setStatus(null)
  }

  return (
    <section
      aria-labelledby="month-model-usage"
      className="rounded-xl border border-[var(--border)] px-4 py-4 sm:px-5"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="month-model-usage" className="text-sm font-semibold">
          {strings.heading}
        </h2>
        <p className="text-sm tabular-nums">
          {strings.tokens(day ? totals.total.toLocaleString(locale) : '—')}
        </p>
      </div>
      <p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">{strings.explain}</p>
      <form
        className="mt-3"
        onSubmit={event => {
          event.preventDefault()
          void save()
        }}
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          <label className="col-span-2 text-xs font-medium sm:col-span-1">
            {strings.currency}
            <select
              className={style}
              disabled={status === 'saving'}
              value={currency}
              onChange={event => {
                edit()
                setCurrency(event.target.value as ModelUsageRates['currency'])
              }}
            >
              {currencies.map(choice => (
                <option key={choice}>{choice}</option>
              ))}
            </select>
          </label>
          <label className="text-xs font-medium">
            {strings.input}
            <input
              className={style}
              type="number"
              inputMode="decimal"
              min="0"
              step="any"
              disabled={status === 'saving'}
              value={input}
              onChange={event => {
                edit()
                setInput(event.target.value)
              }}
            />
          </label>
          <label className="text-xs font-medium">
            {strings.output}
            <input
              className={style}
              type="number"
              inputMode="decimal"
              min="0"
              step="any"
              disabled={status === 'saving'}
              value={output}
              onChange={event => {
                edit()
                setOutput(event.target.value)
              }}
            />
          </label>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <div role="status" className="text-sm">
            {estimate !== null ? <p>{strings.estimate(format.format(estimate))}</p> : null}
            {status === 'saved' ? (
              <p className="text-xs text-[var(--muted-foreground)]">{strings.saved}</p>
            ) : null}
          </div>
          <button
            type="submit"
            disabled={!valid || status === 'saving'}
            className="min-h-10 rounded-lg border border-[var(--border)] px-3 text-xs font-medium hover:bg-[var(--muted)] disabled:opacity-50"
          >
            {status === 'saving' ? strings.saving : strings.save}
          </button>
        </div>
      </form>
      {totals.input + totals.output < totals.total ? (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">{strings.partial}</p>
      ) : null}
      {status === 'error' ? (
        <p role="alert" className="mt-2 text-sm">
          {strings.error}
        </p>
      ) : null}
    </section>
  )
}
