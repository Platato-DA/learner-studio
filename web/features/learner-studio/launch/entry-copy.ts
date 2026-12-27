export const cases = ['ride.home', 'books.blue', 'logic.badge'] as const
export type CaseId = typeof cases[number]

const en = {
  ask: 'Ask', note: 'Note', prepare: 'Prepare question', preparing: 'Preparing…',
  prompt: 'What would you like to ask?', mode: 'Input mode',
  failed: 'Your question is still here. Try opening chat again.',
  launch: 'Run your reasoning', 'ride.home': 'Still 20?', 'books.blue': 'Which books count?',
  'logic.badge': 'Did every badge holder enter?',
}
export const entryCopy: Record<'zh' | 'en', typeof en> = {
  en,
  zh: {
    ask: '问助手', note: '随手记', prepare: '准备提问', preparing: '正在准备…',
    prompt: '想问什么？', mode: '输入方式', failed: '问题仍在这里，请重试打开对话。',
    launch: '运行我的解法', 'ride.home': '骑到家还是 20？', 'books.blue': '该数哪一组？',
    'logic.badge': '有证就都进了？',
  },
}
