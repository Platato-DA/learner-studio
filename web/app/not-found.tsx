'use client'

import Link from 'next/link'
import { useTranslation } from 'react-i18next'

const primary =
  'inline-flex min-h-11 items-center justify-center rounded-full bg-[var(--primary)] px-5 text-sm font-semibold text-[var(--primary-foreground)] transition-opacity hover:opacity-90'
const secondary =
  'inline-flex min-h-11 items-center justify-center rounded-full border border-[var(--border)] px-5 text-sm font-medium transition-colors hover:bg-[var(--muted)]'

export default function NotFound() {
  const { t } = useTranslation()

  return (
    <main className="grid min-h-dvh place-items-center bg-[var(--background)] px-5 py-10 text-[var(--foreground)]">
      <section className="w-full max-w-xl rounded-3xl border border-[var(--border)] bg-[var(--card)] p-7 shadow-sm sm:p-9">
        <p className="text-xs font-medium uppercase tracking-[0.18em] text-[var(--muted-foreground)]">
          {t('404 · Page not found')}
        </p>
        <h1 className="mt-3 font-serif text-3xl font-semibold tracking-tight">
          {t('We could not find this page')}
        </h1>
        <p className="mt-3 text-sm leading-6 text-[var(--muted-foreground)]">
          {t('The link may have moved, or the address may be mistyped. You can return to today’s learning or browse your courses instead.')}
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link href="/studio" className={primary}>
            {t('Back to today’s learning')}
          </Link>
          <Link href="/courses" className={secondary}>
            {t('Browse courses')}
          </Link>
        </div>
      </section>
    </main>
  )
}
