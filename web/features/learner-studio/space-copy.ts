import { useTranslation } from 'react-i18next'

export function useSpaceCopy() {
  const { i18n } = useTranslation()
  const chinese = i18n?.language?.toLowerCase().startsWith('zh') ?? false
  const copy = (zh: string, en: string) => (chinese ? zh : en)
  return { copy, language: chinese ? ('zh' as const) : ('en' as const) }
}
