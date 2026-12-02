'use client'

import { useEffect, useState } from 'react'
import { apiNAVReturns, type NAVReturnTables } from '@/lib/api'

const views = [
  ['calendar_year', 'Calendar year'],
  ['financial_year', 'Financial year'],
] as const

function returnCellStyle(value: number | null) {
  if (value == null) return 'bg-slate-500/15'
  if (value > 0) return 'bg-emerald-900/60 text-emerald-100'
  if (value < 0) return 'bg-red-900/60 text-red-100'
  return 'text-text'
}

export default function NAVReturns({ code }: { code: string }) {
  const [view, setView] = useState<keyof NAVReturnTables>('calendar_year')
  const [tables, setTables] = useState<NAVReturnTables>()
  const [error, setError] = useState<string>()

  useEffect(() => {
    let active = true
    apiNAVReturns(code)
      .then((data) => { if (active) setTables(data) })
      .catch((error: Error) => { if (active) setError(error.message) })
    return () => { active = false }
  }, [code])

  const table = tables?.[view]
  const yearLabel = view === 'calendar_year' ? 'Calendar year' : 'Financial year'

  return (
    <section className="rounded-xl border border-border bg-card p-5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-text">Monthly NAV returns</h2>
        <div className="inline-flex rounded-lg border border-border bg-bg p-0.5" role="group" aria-label="Year format">
          {views.map(([key, label]) => (
            <button key={key} type="button" aria-pressed={view === key} onClick={() => setView(key)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ${view === key ? 'bg-card text-accent' : 'text-text hover:bg-card'}`}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <p className="text-xs text-muted">
        Returns use the last published NAV of each completed month. The Year column compounds the available months.
        Blank cells indicate unavailable returns.
      </p>
      {error ? (
        <p className="text-sm text-loss" role="alert">{error}</p>
      ) : !table ? (
        <p className="text-sm text-muted" role="status">Loading monthly returns.</p>
      ) : table.rows.length === 0 ? (
        <p className="text-sm text-muted">No completed months of NAV history are available.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border" tabIndex={0} role="region" aria-label={yearLabel}>
          <table className="w-full whitespace-nowrap text-xs">
            <caption className="sr-only">{yearLabel} monthly NAV returns</caption>
            <thead className="bg-bg text-text">
              <tr>
                <th scope="col" className="sticky left-0 bg-bg px-3 py-2.5 text-left">Period</th>
                {table.months.map((month) => <th key={month} scope="col" className="px-2 py-2.5 text-right">{month}</th>)}
                <th scope="col" className="border-l border-border px-3 py-2.5 text-right">Year</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {table.rows.map((row) => (
                <tr key={row.year} className="border-t border-border">
                  <th scope="row" className="sticky left-0 bg-card px-3 py-2.5 text-left text-text">{row.year}</th>
                  {row.monthly_returns.map((value, i) => (
                    <td key={table.months[i]} className={`border-l border-border px-2 py-2.5 text-right ${returnCellStyle(value)}`}>
                      {value == null ? <span className="sr-only">Unavailable</span> : `${value.toFixed(2)}%`}
                    </td>
                  ))}
                  <td className={`border-l border-border px-3 py-2.5 text-right font-bold ${returnCellStyle(row.year_return)}`}>
                    {row.year_return == null ? <span className="sr-only">Unavailable</span> : `${row.year_return.toFixed(2)}%`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
