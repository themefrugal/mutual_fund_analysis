'use client'

import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  BarChart,
  Bar,
  ReferenceLine,
  ComposedChart,
  Area,
} from 'recharts'
import { useFund } from '@/lib/FundContext'
import { apiCAGR, apiCAGRStats, apiCAGRDistributions, type CAGRDistributionPoint, type CAGRPoint, type CAGRStatPoint } from '@/lib/api'
import { formatPct, gainLossClass } from '@/lib/utils'

const YEAR_COLORS: Record<number, string> = {
  1: '#f59e0b',
  2: '#fbbf24',
  3: '#34d399',
  4: '#4ade80',
  5: '#60a5fa',
  6: '#818cf8',
  7: '#a78bfa',
  8: '#e879f9',
  9: '#fb923c',
  10: '#f87171',
}

function sample<T>(arr: T[], max: number): T[] {
  if (arr.length <= max) return arr
  const step = Math.ceil(arr.length / max)
  return arr.filter((_, i) => i % step === 0 || i === arr.length - 1)
}

export default function CAGRPage() {
  const { selectedCode } = useFund()
  return <CAGRAnalysis key={selectedCode} />
}

function CAGRAnalysis() {
  const { selectedCode, selectedName } = useFund()
  const [data, setData] = useState<CAGRPoint[]>([])
  const [stats, setStats] = useState<CAGRStatPoint[]>([])
  const [loading, setLoading] = useState(Boolean(selectedCode))
  const [error, setError] = useState<string | null>(null)
  const [selectedYears, setSelectedYears] = useState<number[]>([1, 3, 5, 10])
  const [histYear, setHistYear] = useState(1)
  const [distributions, setDistributions] = useState<CAGRDistributionPoint[]>([])
  const [distributionError, setDistributionError] = useState('')
  const [tablePage, setTablePage] = useState(0)

  useEffect(() => {
    if (!selectedCode) return
    let active = true
    Promise.all([apiCAGR(selectedCode), apiCAGRStats(selectedCode)])
      .then(([d, s]) => {
        if (active) { setData(d); setStats(s) }
      })
      .catch((e: Error) => { if (active) setError(e.message) })
      .finally(() => { if (active) setLoading(false) })
    apiCAGRDistributions(selectedCode)
      .then((curves) => { if (active) setDistributions(curves) })
      .catch((e: Error) => { if (active) setDistributionError(e.message) })
    return () => { active = false }
  }, [selectedCode])

  // Pivot data for multi-line chart
  const pivoted = useMemo(() => {
    if (data.length === 0) return []
    const byDate = new Map<string, Record<string, unknown>>()
    for (const p of data) {
      if (!byDate.has(p.date)) byDate.set(p.date, { date: p.date })
      byDate.get(p.date)![`y${p.years}`] = p.cagr
    }
    const arr = Array.from(byDate.values()).sort((a, b) =>
      (a.date as string).localeCompare(b.date as string)
    )
    return sample(arr, 1000)
  }, [data])

  // Histogram data for selected year
  const histData = useMemo(() => {
    const vals = data
      .filter((p) => p.years === histYear && p.cagr != null)
      .map((p) => p.cagr as number)
    if (vals.length === 0) return []
    const min = Math.min(...vals)
    const max = Math.max(...vals)
    const buckets = 40
    const width = (max - min) / buckets || 1
    const counts = new Array(buckets).fill(0)
    for (const v of vals) {
      const i = Math.min(Math.floor((v - min) / width), buckets - 1)
      counts[i]++
    }
    return counts.map((count, i) => ({
      bucket: +(min + i * width).toFixed(1),
      count,
    }))
  }, [data, histYear])

  const rawRows = useMemo(() => data.filter((point) => point.years === histYear && point.cagr != null), [data, histYear])
  const density = useMemo(() => {
    const byReturn = new Map<number, Record<string, number>>()
    const periods = new Set<number>()
    for (const point of distributions) {
      periods.add(point.years)
      const row = byReturn.get(point.cagr) ?? { cagr: point.cagr }
      row[`y${point.years}`] = point.density
      byReturn.set(point.cagr, row)
    }
    return { data: Array.from(byReturn.values()), periods: Array.from(periods) }
  }, [distributions])
  const histStats = stats.find((s) => s.years === histYear)
  const allYears = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]

  const toggleYear = (y: number) => {
    setSelectedYears((prev) =>
      prev.includes(y) ? prev.filter((x) => x !== y) : [...prev, y]
    )
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-text">CAGR Analysis</h1>
        <p className="mt-1 text-sm text-muted line-clamp-1">{selectedName}</p>
      </div>

      {loading && (
        <div className="flex h-64 items-center justify-center text-muted text-sm animate-pulse">
          Computing rolling CAGR…
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-loss/30 bg-loss/10 p-4 text-loss text-sm">
          {error}
        </div>
      )}

      {!loading && !error && data.length > 0 && (
        <>
          {/* Rolling CAGR lines */}
          <div className="rounded-xl border border-border bg-card p-5">
            <div className="mb-4 flex items-center justify-between flex-wrap gap-2">
              <h2 className="text-sm font-semibold text-text">Rolling CAGR Over Time</h2>
              <div className="flex flex-wrap gap-1.5">
                {allYears.map((y) => (
                  <button
                    key={y}
                    onClick={() => toggleYear(y)}
                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold border transition-colors ${
                      selectedYears.includes(y)
                        ? 'border-accent bg-accent/20 text-accent'
                        : 'border-border text-muted hover:border-muted'
                    }`}
                  >
                    {y}Y
                  </button>
                ))}
              </div>
            </div>
            <ResponsiveContainer width="100%" height={300}>
              <LineChart data={pivoted}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                <XAxis
                  dataKey="date"
                  tick={{ fill: '#6b7280', fontSize: 10 }}
                  tickLine={false}
                  axisLine={{ stroke: '#1e2232' }}
                  tickFormatter={(v: string) => v.slice(0, 7)}
                  interval="preserveStartEnd"
                />
                <YAxis
                  tick={{ fill: '#6b7280', fontSize: 10 }}
                  tickLine={false}
                  axisLine={{ stroke: '#1e2232' }}
                  tickFormatter={(v: number) => `${v.toFixed(0)}%`}
                  width={48}
                />
                <Tooltip
                  contentStyle={{
                    background: '#0f1117',
                    border: '1px solid #1e2232',
                    borderRadius: 8,
                    fontSize: 11,
                    color: '#e2e8f0',
                  }}
                  formatter={(v: number | undefined, name: string | undefined) => [`${v?.toFixed(2)}%`, name]}
                />
                <Legend wrapperStyle={{ fontSize: 11, color: '#6b7280' }} />
                <ReferenceLine y={0} stroke="#1e2232" strokeDasharray="4 4" />
                {selectedYears.map((y) => (
                  <Line
                    key={y}
                    type="monotone"
                    dataKey={`y${y}`}
                    name={`${y}Y CAGR`}
                    stroke={YEAR_COLORS[y] ?? '#94a3b8'}
                    strokeWidth={1.5}
                    dot={false}
                    connectNulls
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>

          {/* CAGR Histogram */}
          <div className="rounded-xl border border-border bg-card p-5">
            <div className="mb-4 flex items-center justify-between flex-wrap gap-2">
              <h2 className="text-sm font-semibold text-text">CAGR Distribution</h2>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted">Period:</span>
                <select
                  value={histYear}
                  onChange={(e) => { setHistYear(+e.target.value); setTablePage(0) }}
                  className="rounded-lg border border-border bg-bg text-xs text-text px-2 py-1 outline-none focus:border-accent"
                >
                  {allYears.map((y) => (
                    <option key={y} value={y}>
                      {y} Year
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {histStats && (
              <div className="mb-4 flex flex-wrap gap-5 text-xs">
                {[
                  { label: 'Min', val: histStats.min },
                  { label: 'P25', val: histStats.p25 },
                  { label: 'Median', val: histStats.median },
                  { label: 'Mean', val: histStats.mean },
                  { label: 'P75', val: histStats.p75 },
                  { label: 'Max', val: histStats.max },
                ].map(({ label, val }) => (
                  <div key={label} className="flex flex-col gap-0.5">
                    <span className="text-muted uppercase tracking-wider">{label}</span>
                    <span className={`font-semibold font-mono ${gainLossClass(val)}`}>
                      {formatPct(val)}
                    </span>
                  </div>
                ))}
              </div>
            )}

            <ResponsiveContainer width="100%" height={200}>
              <BarChart data={histData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                <XAxis
                  dataKey="bucket"
                  tick={{ fill: '#6b7280', fontSize: 10 }}
                  tickLine={false}
                  axisLine={{ stroke: '#1e2232' }}
                  tickFormatter={(v: number) => `${v}%`}
                />
                <YAxis
                  tick={{ fill: '#6b7280', fontSize: 10 }}
                  tickLine={false}
                  axisLine={{ stroke: '#1e2232' }}
                  width={40}
                />
                <Tooltip
                  contentStyle={{
                    background: '#0f1117',
                    border: '1px solid #1e2232',
                    borderRadius: 8,
                    fontSize: 11,
                    color: '#e2e8f0',
                  }}
                  formatter={(v: number | undefined) => [v, 'Occurrences']}
                  labelFormatter={(l) => `CAGR ~${l}%`}
                />
                {histStats?.mean != null && (
                  <ReferenceLine
                    x={+histStats.mean.toFixed(1)}
                    stroke="#f59e0b"
                    strokeDasharray="4 4"
                    label={{ value: 'Mean', fill: '#f59e0b', fontSize: 10 }}
                  />
                )}
                {histStats?.median != null && (
                  <ReferenceLine
                    x={+histStats.median.toFixed(1)}
                    stroke="#34d399"
                    strokeDasharray="4 4"
                    label={{ value: 'Median', fill: '#34d399', fontSize: 10 }}
                  />
                )}
                <Bar dataKey="count" fill="#f59e0b" fillOpacity={0.7} radius={[2, 2, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          {distributionError && <p className="text-sm text-loss">{distributionError}</p>}
          {density.data.length > 0 && (
            <div className="rounded-xl border border-border bg-card p-5">
              <h2 className="mb-3 text-sm font-semibold text-text">Return distributions by holding period</h2>
              <ResponsiveContainer width="100%" height={280}>
                <LineChart data={density.data}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                  <XAxis dataKey="cagr" type="number" domain={['dataMin', 'dataMax']} tickFormatter={(value: number) => `${value.toFixed(0)}%`} />
                  <YAxis />
                  <Tooltip labelFormatter={(value) => formatPct(Number(value))} formatter={(value, name) => [Number(value).toFixed(4), name]} />
                  <Legend />
                  {density.periods.map((year) => <Line key={year} name={`${year}Y`} dataKey={`y${year}`} stroke={YEAR_COLORS[year]} dot={false} />)}
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}

          <details className="rounded-xl border border-border bg-card p-5 text-sm">
            <summary className="cursor-pointer font-semibold text-text">Explore rolling CAGR data</summary>
            <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-muted">
              <label>Holding period <select value={histYear} onChange={(event) => { setHistYear(+event.target.value); setTablePage(0) }}
                className="ml-1 rounded border border-border bg-bg p-1 text-text">
                {allYears.map((year) => <option key={year} value={year}>{year}Y</option>)}
              </select></label>
              <span>{rawRows.length.toLocaleString()} observations</span>
              {rawRows.length > 100 && <>
                <button type="button" disabled={tablePage === 0} onClick={() => setTablePage(tablePage - 1)}
                  className="rounded border border-border px-2 py-1 disabled:opacity-50">Previous</button>
                <span>Page {tablePage + 1} of {Math.ceil(rawRows.length / 100)}</span>
                <button type="button" disabled={(tablePage + 1) * 100 >= rawRows.length} onClick={() => setTablePage(tablePage + 1)}
                  className="rounded border border-border px-2 py-1 disabled:opacity-50">Next</button>
              </>}
            </div>
            {rawRows.length > 0 && <div className="mt-3 max-h-80 overflow-auto">
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-card text-muted"><tr><th className="p-2 text-left">Date</th><th className="p-2 text-right">CAGR</th></tr></thead>
                <tbody>{rawRows.slice(tablePage * 100, (tablePage + 1) * 100).map((point) => <tr key={point.date} className="border-t border-border">
                  <td className="p-2">{point.date}</td><td className="p-2 text-right font-mono">{formatPct(point.cagr)}</td>
                </tr>)}</tbody>
              </table>
            </div>}
          </details>
          <Link href="/past-forward" className="inline-block text-sm text-accent underline">Explore Past vs Forward returns</Link>

          {/* Equity Yield Curve */}
          {stats.length > 0 && (
            <div className="rounded-xl border border-border bg-card p-5">
              <h2 className="text-sm font-semibold text-text mb-1">Equity Yield Curve</h2>
              <p className="text-xs text-muted mb-4">
                Min and max CAGR achieved across all windows, by holding period
              </p>
              <ResponsiveContainer width="100%" height={240}>
                <ComposedChart data={stats.map((s) => ({ period: `${s.years}Y`, min: s.min, max: s.max, median: s.median }))}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                  <XAxis dataKey="period" tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#1e2232' }} />
                  <YAxis tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#1e2232' }}
                    tickFormatter={(v: number) => `${v.toFixed(0)}%`} width={48} />
                  <Tooltip contentStyle={{ background: '#0f1117', border: '1px solid #1e2232', borderRadius: 8, fontSize: 11, color: '#e2e8f0' }}
                    formatter={(v, name) => [`${(v as number)?.toFixed(2)}%`, name]} />
                  <Legend wrapperStyle={{ fontSize: 11, color: '#6b7280' }} />
                  <ReferenceLine y={0} stroke="#1e2232" strokeDasharray="4 4" />
                  <Area type="monotone" dataKey="max" name="Max CAGR" stroke="#34d399" fill="#34d399" fillOpacity={0.15} strokeWidth={2} dot={{ r: 4 }} />
                  <Line type="monotone" dataKey="median" name="Median CAGR" stroke="#f59e0b" strokeWidth={2} dot={{ r: 4 }} strokeDasharray="5 3" />
                  <Area type="monotone" dataKey="min" name="Min CAGR" stroke="#f87171" fill="#f87171" fillOpacity={0.15} strokeWidth={2} dot={{ r: 4 }} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          )}

          {/* Stats Table */}
          {stats.length > 0 && (
            <div className="rounded-xl border border-border bg-card overflow-hidden">
              <div className="border-b border-border px-5 py-3">
                <h2 className="text-sm font-semibold text-text">CAGR Statistics Summary</h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border bg-bg">
                      {['Period', 'Min', 'P25', 'Median', 'Mean', 'P75', 'Max'].map((h) => (
                        <th
                          key={h}
                          className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-muted text-right first:text-left"
                        >
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {stats.map((row, i) => (
                      <tr key={row.years} className={i % 2 === 0 ? 'bg-card' : 'bg-bg'}>
                        <td className="px-4 py-2.5 font-medium text-text">{row.years}Y</td>
                        {[row.min, row.p25, row.median, row.mean, row.p75, row.max].map(
                          (v, j) => (
                            <td
                              key={j}
                              className={`px-4 py-2.5 text-right font-mono text-xs ${gainLossClass(v)} ${j === 2 ? 'font-semibold' : ''}`}
                            >
                              {formatPct(v)}
                            </td>
                          )
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
