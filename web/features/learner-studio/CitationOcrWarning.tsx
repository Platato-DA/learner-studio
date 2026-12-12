import { AlertTriangle } from 'lucide-react'

export function CitationOcrWarning({ text, className = '' }: { text: string; className?: string }) {
  return <p role="note" className={`flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-2.5 py-2 text-xs leading-5 text-amber-900 dark:text-amber-200 ${className}`}>
    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
    <span>{text}</span>
  </p>
}
