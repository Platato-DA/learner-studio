import type {
  LocalLanguage,
  MistakeReason,
  SubjectFamily,
  TeachingStyle,
} from '@/lib/study-reflection-api'

export const reflectionFamilies: SubjectFamily[] = ['general', 'stem', 'humanities']
export const teachingStyles: TeachingStyle[] = [
  'explain',
  'hint',
  'independent',
  'socratic',
  'exam',
  'feynman',
]
export const mistakeReasons: MistakeReason[] = [
  'concept',
  'condition',
  'calculation',
  'unit',
  'interpretation',
]

export function reflectionCopy(language: LocalLanguage) {
  const zh = language === 'zh'
  const t = (chinese: string, english: string) => (zh ? chinese : english)
  const family: Record<SubjectFamily, string> = {
    general: t('通用', 'General'),
    stem: t('理工数理', 'STEM'),
    humanities: t('文社法商', 'Humanities & social sciences'),
  }
  const style: Record<TeachingStyle, string> = {
    explain: t('直接讲清楚', 'Explain it clearly'),
    hint: t('给我提示', 'Give me a hint'),
    independent: t('让我独立试', 'Let me try'),
    socratic: t('追问到底', 'Ask Socratic questions'),
    exam: t('考前速记', 'Fast exam review'),
    feynman: t('费曼复述', 'Explain it back'),
  }
  const reason: Record<MistakeReason, string> = {
    concept: t('概念理解', 'Concept'),
    condition: t('条件遗漏或混淆', 'Conditions'),
    calculation: t('计算过程', 'Calculation'),
    unit: t('单位或量纲', 'Units'),
    interpretation: t('审题', 'Interpreting the question'),
  }
  return { t, family, style, reason }
}
