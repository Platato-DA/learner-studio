import type { CanvasItem } from './canvas-store'

const commonWords = new Set(['this', 'that', 'with', 'about', 'from', '需要', '这个', '这里', '一下', '怎么', '学习'])

function terms(value: string): Set<string> {
  const words = value.normalize('NFKC').toLowerCase().match(/\p{Script=Han}+|[a-z\d]{3,}/gu) ?? []
  const tokens = new Set<string>()
  for (const word of words) {
    if (/\p{Script=Han}/u.test(word)) {
      for (let index = 0; index < word.length - 1; index++) {
        const pair = word.slice(index, index + 2)
        if (!commonWords.has(pair)) tokens.add(pair)
      }
    } else if (!commonWords.has(word)) {
      tokens.add(word)
    }
  }
  return tokens
}

export function relatedCards(text: string, items: CanvasItem[]): string[] {
  const query = terms(text)
  return items
    .filter(item => item.entity === 'idea' || item.entity === 'task' || item.entity === 'doubt')
    .map(item => ({
      ref: item.ref,
      score: [...terms(item.title)].filter(token => query.has(token)).length,
      date: item.createdAt,
    }))
    .filter(hit => hit.score > 0)
    .sort((a, b) => b.score - a.score || b.date.localeCompare(a.date) || a.ref.localeCompare(b.ref))
    .slice(0, 6)
    .map(hit => hit.ref)
}
