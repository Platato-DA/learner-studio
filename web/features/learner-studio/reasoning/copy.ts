import type { LabArtifact } from '@/lib/reasoning-labs-api'

const en = {
  back: 'Return', drawer: 'Your next step', stage: 'Experiment', decisions: 'Decisions and discussion',
  local: 'Rule calculation', reading: 'Reading the source…', preparing: 'Preparing…', checking: 'Checking…',
  ready: 'Ready for your prediction', checked: 'Recalculated', masked: 'One phrase hidden', verified: 'Source checked',
  gone: 'Access has changed or this item is no longer available.',
  conflict: 'The source changed. Reload before continuing.',
  invalid: 'Check the selection or try a different condition.',
  offline: 'Calculation service disconnected.', unsupported: 'This response could not be verified.',
  needs_binding: 'Select a unique phrase in one complete sentence.', source_only: 'No reliable short sentence here. Check the original.',
  no_witness: 'No verified comparison for this condition.', last: 'Previous receipt', retry: 'Retry', reload: 'Reload',
  predict: 'Your prediction', reveal: 'Reveal', explain: 'Explain now', unsure: 'Not sure',
  lower: 'Lower', same: 'The same', higher: 'Higher', guess: 'Compared with the first case',
  revise: 'Rerun with a rule', neither: 'None of these', undo: 'Undo', before: 'Before', after: 'After',
  ask: 'Ask about this step', draft: 'Preparing draft…', draftError: 'Could not open chat. Your work is here.',
  draftPrompt: 'Help me understand this step.', rule: 'Selected rule', reference: 'Reference', candidate: 'Rule to test',
  simple_mean: 'Mean of speeds', fixed_time: 'Use the old total time', total_rate: 'Total distance ÷ total time',
  home: 'Ride home', equal_time: 'One hour each way', house: 'Home', stop: 'Old stop', turn: 'Turnaround',
  outbound: 'Out', inbound: 'Back', route: 'Return endpoint', pending: 'Recalculation pending',
  duration: 'The return leg takes longer. Use the time actually spent on each leg.',
  equal: 'Compare the distances covered in the same amount of time.',
  books: 'Books by cover and star', grow_blue: 'Give 30 unstarred books blue covers', swap_given: 'Switch the given group',
  blue: 'Blue', star: 'Starred', other: 'Neither', both: 'Blue and starred', blueOnly: 'Only blue', starOnly: 'Only starred',
  reverse: 'Count the other group', given: 'Count the given group', fraction: 'The given group sets the denominator.',
  original: 'Original', rewrite: 'Rewrite', badge: 'Badge', entered: 'Entered', matches: 'Consistent', contradicts: 'Contradiction',
  stay_out: 'Badge, stayed out', enter_without_badge: 'Entered without a badge', bothTrue: 'Badge and entered',
  converse: 'Badge implies entry', necessary: 'Entry requires a badge', iff: 'Both directions',
  sentence: 'Only students with badges entered.', matrix: 'All four cases', logicHint: 'The sentence restricts who entered. A badge alone does not guarantee entry.',
  source: 'Check against the source', page: 'Page {n}', slide: 'Slide {n} text', block: 'Text block {n}',
  recall: 'Recall the phrase', optional: 'Type it or say it aloud', compare: 'Compare with original', choose: 'Select a phrase',
  next: 'Another sentence', hide: 'Hide selection', show: 'View original', self: 'Self-check only · No score',
  yours: 'Your wording', differing: 'Highlighted characters differ from your wording.',
  selectHint: 'Select words in the sentence, then hide them.', blank: 'Missing phrase',
}
export type LabCopy = typeof en
export const labCopy: Record<'zh' | 'en', LabCopy> = {
  en,
  zh: {
    back: '回原处', drawer: '下一步', stage: '实验画面', decisions: '选择与对话',
    local: '规则计算', reading: '正在读取原页…', preparing: '正在准备…', checking: '正在核对…',
    ready: '等你预测', checked: '已复算', masked: '已遮住一处', verified: '已核对原文',
    gone: '访问权限已改变，或内容已移除。', conflict: '资料版本已变化，请重载后继续。',
    invalid: '请检查选词或换个条件。', offline: '计算服务未连接。', unsupported: '无法核实本次回执。',
    needs_binding: '请在完整短句中选一处不重复的词。', source_only: '没有可可靠辨认的短句，请查看原页。',
    no_witness: '这个条件下没有可核实的对照。', last: '上次回执', retry: '重试', reload: '重载',
    predict: '你的预测', reveal: '揭晓', explain: '直接讲', unsure: '不确定',
    lower: '更低', same: '一样', higher: '更高', guess: '和原来相比',
    revise: '改规则重跑', neither: '都不是', undo: '撤销', before: '原来', after: '现在',
    ask: '带这一步去问助手', draft: '正在准备草稿…', draftError: '未能打开对话，你的内容仍在这里。',
    draftPrompt: '请帮我理解这一步。', rule: '选定的规则', reference: '对照', candidate: '待检验规则',
    simple_mean: '直接平均', fixed_time: '仍用原来的总时间', total_rate: '总路程 ÷ 总时间',
    home: '骑回家', equal_time: '各骑一小时', house: '家', stop: '旧终点', turn: '折返点',
    outbound: '去程', inbound: '回程', route: '回程终点', pending: '待重算',
    duration: '回程用时更长。把两段实际用时都算进总时间。', equal: '用时相同，比较两段各骑了多远。',
    books: '按封面和星标分组', grow_blue: '30 本无星书换蓝封面', swap_given: '切换已知条件',
    blue: '蓝封', star: '带星', other: '两者皆无', both: '蓝封且带星', blueOnly: '仅蓝封', starOnly: '仅带星',
    reverse: '统计另一组', given: '统计已知组', fraction: '题目给定哪一组，分母就数哪一组。',
    original: '原句', rewrite: '你的改写', badge: '佩证', entered: '入场', matches: '相容', contradicts: '矛盾',
    stay_out: '佩证但未进场', enter_without_badge: '未佩证却进场', bothTrue: '佩证且进场',
    converse: '佩证就进场', necessary: '进场必须佩证', iff: '两个方向都成立',
    sentence: 'Only students with badges entered.', matrix: '四种情况', logicHint: '原句限制的是谁能进场。佩证的人也可以不进场。',
    source: '原页遮词自测', page: '第 {n} 页', slide: '第 {n} 张幻灯片文字', block: '第 {n} 段',
    recall: '补回原词', optional: '可以输入，也可以口答', compare: '对照原句', choose: '手动选词',
    next: '换一句', hide: '遮住选词', show: '查看原页', self: '仅供自测 · 不记分',
    yours: '你的写法', differing: '标出的字与你的写法不同。',
    selectHint: '在原句里选中一段文字，再遮住它。', blank: '已遮住的词',
  },
}

export function labDraft(a: LabArtifact, t: LabCopy, title: string, answer: string) {
  const lines = [title]
  if (a.change !== 'cloze') lines.push(t[a.change])
  lines.push(a.prompt)
  if (a.kind === 'cloze') {
    lines.push(t[a.view.page_kind].replace('{n}', String(a.view.page)))
    lines.push(a.view.left + (a.comparison?.original ?? '____') + a.view.right)
  } else {
    if (a.kind === 'trip') lines.push([a.view.outKmh, a.view.backKmh].join(' / ') + ' km/h · ' + a.view.outHours + ' h')
    if (a.kind === 'grid') lines.push([t.star, a.view.starred, t.blue, a.view.blueAfter, t.both, a.view.both].join(' '))
    if (a.kind === 'logic') lines.push(t.sentence)
    if (a.rule_ref) lines.push(t.rule + ' · ' + t[a.rule_ref])
    if (a.comparison) lines.push(t.candidate + ' · ' + a.comparison.after[0], t.reference + ' · ' + a.comparison.after[1])
  }
  if (answer) lines.push(t.predict + ' · ' + answer)
  return [...lines, t.draftPrompt].join('\n')
}
