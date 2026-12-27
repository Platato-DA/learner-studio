import type { ReactNode } from 'react'
import type { Counterexample } from '@/lib/reasoning-labs-api'
import { useSpaceCopy } from '../space-copy'
import { methodsFor, questionParts, type LabCopy } from './copy'
import styles from './workbench.module.css'

const en = {
  addFirst: '(A + B) − A', cancelFirst: 'B + (A − A)',
  population: 'People screened', prevalence: 'Prevalence', specificity: 'Specificity',
  present: 'Condition present', absent: 'Condition absent', positive: 'Positive', negative: 'Negative',
  mild: 'Mild recovery rate', severe: 'Severe recovery rate', share: 'Severe case share', recovered: 'Recovery rate', clinic: 'Clinic',
  speed: 'Speed', accuracy: 'Accuracy', admitted: 'Admitted',
  stake: 'Stake per round', heads: 'Heads', tails: 'Tails', path: 'Two flips', balance: 'Final ÷ initial',
  dimensions: 'Dimensions', center: 'Central length per axis', core: 'Core share',
  groups: 'Groups', positiveTerms: 'Positive terms per group', negativeTerms: 'Negative terms per group',
  series: 'Group', terms: 'terms', pairs: 'Pairs of keys', digits: 'Significant digits', order: 'Order',
  drivers: 'Drivers', flow: 'Flow', route: 'Route', time: 'Travel time',
  west: 'West fire', east: 'East fire', loss: 'Warehouse destroyed', fires: 'Fires',
  without: 'Loss without A', sets: 'Minimal sufficient sets',
}
const labels: Record<'en' | 'zh', typeof en> = {
  en,
  zh: {
    addFirst: '(A + B) − A', cancelFirst: 'B + (A − A)',
    population: '筛查人数', prevalence: '患病率', specificity: '特异度',
    present: '患病', absent: '未患病', positive: '阳性', negative: '阴性',
    mild: '轻症治愈率', severe: '重症治愈率', share: '重症占比', recovered: '治愈率', clinic: '诊所',
    speed: '速度', accuracy: '准确率', admitted: '入选人数',
    stake: '每轮押注比例', heads: '正面', tails: '反面', path: '两轮结果', balance: '最终积分 ÷ 初始积分',
    dimensions: '维数', center: '每个方向保留的长度占比', core: '内核占比',
    groups: '组数', positiveTerms: '每组正项数', negativeTerms: '每组负项数',
    series: '组次', terms: '项', pairs: '键对总数', digits: '有效数字位数', order: '运算顺序',
    drivers: '通勤人数', flow: '流量', route: '路线', time: '耗时',
    west: '西侧起火', east: '东侧起火', loss: '仓库被毁', fires: '火源',
    without: '去掉 A 仍有损害', sets: '最小充分集',
  },
}

function Facts({ items }: { items: [string, ReactNode][] }) {
  return <dl className={styles.facts}>{items.map(([key, value]) =>
    <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
}

function Table({ headings, rows }: { headings: string[]; rows: ReactNode[][] }) {
  return <table className={styles.evidence}>
    <thead><tr>{headings.map(h => <th scope="col" key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map(([heading, ...cells], i) => <tr key={i}><th scope="row">{heading}</th>
      {cells.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
  </table>
}

function percent(rate: string) {
  const [n, d = 1] = rate.split('/').map(Number)
  return Math.round(n * 10000 / d) / 100 + '%'
}

function steps(trace: string) {
  return trace.split(', ').map((step, i) =>
    <span className={styles.step} key={i}>{step.replace(/([=→]) /g, '$1\u00a0')}</span>)
}

function Structure({ a, t, l }: { a: Counterexample; t: LabCopy; l: typeof en }) {
  const pct = (n: number) => n + '%'
  const yes = (v: boolean) => v ? t.yes : t.no
  switch (a.kind) {
    case 'bayes': {
      const { population, sensitivity, specificity, prevalence } = a.view
      const cells = a.comparison?.derived.after
      return cells ? <Table headings={[l.population, l.positive, l.negative]}
        rows={[[l.present, cells.tp, cells.fn], [l.absent, cells.fp, cells.tn]]} /> :
        <Facts items={[[l.population, population], [l.prevalence, '50% → ' + pct(prevalence)],
          [t.sensitivity, pct(sensitivity)], [l.specificity, pct(specificity)]]} />
    }
    case 'simpson': {
      const v = a.view
      const clinics = a.comparison?.derived.after
      if (clinics) return <Table headings={[l.clinic, l.mild, l.severe, l.recovered]}
        rows={(['A', 'B'] as const).map(key => {
          const c = clinics[key]
          return [key, c.cured_mild + ' / ' + c.mild, c.cured_severe + ' / ' + c.severe,
            <b key={key} title={c.rate}>{percent(c.rate)}</b>]
        })} />
      return <Table headings={[l.clinic, l.mild, l.severe, l.share]} rows={[
        ['A', pct(v.mildA), pct(v.severeA), '50% → ' + pct(v.severeShareA)],
        ['B', pct(v.mildB), pct(v.severeB), '50% → ' + pct(100 - v.severeShareA)],
      ]} />
    }
    case 'collider': {
      const v = a.view
      const d = a.comparison?.derived
      const [both, speed, accuracy, neither] = d?.cells_after ?? [v.both, v.aOnly, v.bOnly, v.neither]
      return <Table headings={[d ? l.admitted + ' · ' + d.admitted : l.speed + ' / ' + l.accuracy,
        l.accuracy + ' ✓', l.accuracy + ' ×']} rows={[
        [l.speed + ' ✓', both, speed], [l.speed + ' ×', accuracy, d ? <><s>{v.neither}</s> → {neither}</> : neither],
      ]} />
    }
    case 'ergodicity': {
      const v = a.view
      const d = a.comparison?.derived
      return d ? <Table headings={[l.path, l.balance]} rows={[l.heads, l.tails].flatMap((first, i) =>
        [l.heads, l.tails].map((second, j) => [first + ' → ' + second, d.paths[2 * i + j]]))} /> :
        <Facts items={[[l.stake, pct(v.betPct)], [l.heads, '+' + pct(v.gainPct)], [l.tails, '−' + pct(v.lossPct)]]} />
    }
    case 'shell': {
      const v = a.view
      const core = a.comparison?.derived.core_by_dimension
      return <>
        <Facts items={[[l.dimensions, '1 → ' + v.dimAfter], [l.center, v.innerNum + '/' + v.innerDen]]} />
        {core && <figure className={styles.core}>
          <figcaption>{l.core}</figcaption>
          <div className={styles.bars}>{core.map((value, i) => {
            const [n, d = 1] = value.split('/').map(Number)
            return <div key={i} title={value}><span style={{ height: (n / d * 100) + '%' }} />{i + 1}</div>
          })}</div>
        </figure>}
      </>
    }
    case 'series': {
      const v = a.view
      const d = a.comparison?.derived
      return d ? <Table headings={[l.series, t.before + ' · ' + d.terms_before + ' ' + l.terms,
        t.after + ' · ' + d.terms_after + ' ' + l.terms]}
        rows={d.sums_before.map((sum, i) => [i + 1, sum, d.sums_after[i]])} /> :
        <><div className={styles.formula}>1 − 1/2 + 1/3 − 1/4 + …</div>
          <Facts items={[[l.groups, v.groups], [l.positiveTerms, v.posPerNeg], [l.negativeTerms, 1]]} /></>
    }
    case 'birthday': {
      const d = a.comparison?.derived
      return d ? <Table headings={[t.rule, t.before, t.after]} rows={[
        [l.pairs, ...d.pair_counts], [t.linear, ...d.linear], [t.single_target, ...d.single_target],
        [t.any_pair, a.comparison?.before[1], a.comparison?.after[1]],
      ]} /> : <Facts items={[[t.keys, '2 → ' + a.view.itemsAfter], [t.buckets, a.view.buckets]]} />
    }
    case 'precision': {
      const { bigBefore, bigAfter, small, precisionDigits } = a.view
      const paths = a.comparison?.traces
      return paths ? <Table headings={[l.order, t.before, t.after]} rows={[
        [t.add_first, steps(paths.add_first.before), steps(paths.add_first.after)],
        [t.cancel_first, steps(paths.cancel_first.before), steps(paths.cancel_first.after)],
      ]} /> : <>
        <div className={styles.formula}><span>{l.addFirst}</span><span>{l.cancelFirst}</span></div>
        <Facts items={[[ 'A', bigBefore + ' → ' + bigAfter], ['B', small], [l.digits, precisionDigits]]} />
      </>
    }
    case 'braess': {
      const { commuters, ratePerMin, fixedMinutes } = a.view
      const d = a.comparison?.derived
      if (d) return <Table headings={[l.route, l.flow, l.time + ' · ' + t.minutes]}
        rows={(['SAT', 'SBT', 'SABT'] as const).map(route =>
          [route.split('').join(' → '), d.flows_after[route], d.minutes_after[route]])} />
      return <>
        <svg className={styles.network} viewBox="0 0 500 230" aria-hidden>
          <path d="M46 115 250 33 454 115 250 197Z" fill="none" stroke="var(--blue)" strokeWidth="3" />
          <path d="M250 56V172m-7-10 7 10 7-10" fill="none" stroke="var(--accent)" strokeWidth="3"/>
          <text x="281" y="119">0</text>
          <text x="130" y="52">{l.flow} / {ratePerMin}</text><text x="365" y="52">{fixedMinutes} {t.minutes}</text>
          <text x="130" y="192">{fixedMinutes} {t.minutes}</text><text x="365" y="192">{l.flow} / {ratePerMin}</text>
          {[[46,115,'S'], [250,33,'A'], [250,197,'B'], [454,115,'T']].map(([x,y,id]) =>
            <g key={id} transform={`translate(${x} ${y})`}><circle r="21" fill="var(--ink)"/>
              <text y="6" fill="var(--paper)">{id}</text></g>)}
        </svg>
        <p>{l.drivers} · {commuters}</p>
      </>
    }
    case 'causation': {
      const d = a.comparison?.derived
      const sets = (values: readonly (readonly string[])[]) => values.map(set => '{' + set.join(', ') + '}').join(', ')
      return d ? <Table headings={[l.fires, l.without, l.sets]} rows={[
        ['A', yes(d.without_a_before), sets(d.minimal_sets_before)],
        ['A + B', yes(d.without_a_after), sets(d.minimal_sets_after)],
      ]} /> : <Table headings={[l.fires, 'A · ' + l.west, 'B · ' + l.east, l.loss]}
        rows={[[t.before, t.yes, t.no, t.yes], [t.after, t.yes, t.yes, t.yes]]} />
    }
  }
}

function Result({ value, t }: { value: string | boolean; t: LabCopy }) {
  if (typeof value === 'boolean') return <strong>{value ? t.yes : t.no}</strong>
  const [num, den] = value.split('/')
  return <>
    <strong>{den ? <span className={styles.fraction} aria-label={value}><span>{num}</span><span>{den}</span></span> : num}</strong>
    {den && <span>≈ {(Number(num) / Number(den)).toFixed(4)}</span>}
  </>
}

export default function CounterexampleStage({ artifact: a, copy: t }: { artifact: Counterexample; copy: LabCopy }) {
  const l = labels[useSpaceCopy().language]
  const c = a.comparison
  const [question, note] = questionParts(a)
  const rules = methodsFor(a)
  const methods = [a.rule_ref ?? rules[0], rules[rules.length - 1]]
  const extra = c?.explanation ?? note
  return <div className={styles.experiment}>
    <h2>{a.change === 'cloze' ? '' : t[a.change]}</h2>
    {c && <div className={styles.results}>
      {methods.map((method, i) => <section key={i}>
        <h3>{i === 0 ? t.candidate : t.reference}</h3>
        <p>{c.labels?.[i] ?? (c.rule_labels && Object.entries(c.rule_labels).find(([id]) => id === method)?.[1]) ?? t[method]}</p>
        <small>{t.before} · {typeof c.before[i] === 'boolean' ? (c.before[i] ? t.yes : t.no) : c.before[i]}</small>
        <div>{t.after} <Result value={c.after[i]} t={t} />{a.kind === 'braess' && ' ' + t.minutes}</div>
      </section>)}
    </div>}
    <Structure a={a} t={t} l={l} />
    {c && extra && <p className={styles.insight}>{extra}</p>}
    <p className={styles.prompt}>{question}</p>
  </div>
}
