type Translate = (key: string, values?: Record<string, unknown>) => string

export function checklistElementText(t: Translate, element: string): string {
  const key = `ww.checklistElements.${element}`
  const translated = t(key)
  if (translated !== key) return translated
  return element.replaceAll('_', ' ')
}

export function checklistElementFromItemId(itemId: string): string {
  return itemId.startsWith('check-') ? itemId.slice('check-'.length) : itemId
}
