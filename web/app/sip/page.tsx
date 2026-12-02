'use client'

import { useState } from 'react'
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  LineChart,
  Line,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ReferenceLine,
} from 'recharts'
import { useFund } from '@/lib/FundContext'
import { useNAVDates } from '@/lib/useNAVDates'
import { apiSIP, apiRollingComparison, type SIPResult, type RollingComparison, type RollingXIRRPoint } from '@/lib/api'
import { formatCurrency, formatPct, matchesFundSearch } from '@/lib/utils'
import MetricCard from '@/components/MetricCard'

function sample<T>(arr: T[], max: number): T[] {
  if (arr.length <= max) return arr
  const step = Math.ceil(arr.length / max)
  return arr.filter((_, i) => i % step === 0 || i === arr.length - 1)
}

function buildHistogram(points: RollingXIRRPoint[], bins = 40) {
  const vals = points.map((p) => p.xirr).filter((v): v is number => v != null)
  if (vals.length === 0) return { data: [], mean: null, median: null }
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const width = (max - min) / bins || 1
  const counts = new Array(bins).fill(0)
  for (const v of vals) counts[Math.min(Math.floor((v - min) / width), bins - 1)]++
  const sorted = [...vals].sort((a, b) => a - b)
  const mean = vals.reduce((s, v) => s + v, 0) / vals.length
  const mid = Math.floor(sorted.length / 2)
  const median = sorted.length % 2 === 0 ? (sorted[mid - 1] + sorted[mid]) / 2 : sorted[mid]
  return {
    data: counts.map((count, i) => ({ bucket: +(min + i * width).toFixed(1), count })),
    mean: +mean.toFixed(2),
    median: +median.toFixed(2),
  }
}

export default function SIPPage() {
  const { selectedCode } = useFund()
  return <SIPCalculator key={selectedCode} />
}

const ROLLING_COLORS = ['#f59e0b', '#60a5fa', '#34d399', '#a78bfa', '#f472b6', '#fb923c']

function SIPCalculator() {
  const { selectedCode, selectedName, funds } = useFund()

  const { startDate, endDate, setStartDate, setEndDate, range, valid: validDates, error: dateError } = useNAVDates(selectedCode)
  const [monthlyAmount, setMonthlyAmount] = useState(1000)
  const [stepUp, setStepUp] = useState(5)
  const [result, setResult] = useState<SIPResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [rollWindowYears, setRollWindowYears] = useState(7)
  const [rollAmount, setRollAmount] = useState(1000)
  const [rollStepUp, setRollStepUp] = useState(0)
  const [rollFrequency, setRollFrequency] = useState<'Monthly' | 'Weekly' | 'Daily'>('Monthly')
  const [rollResult, setRollResult] = useState<RollingComparison | null>(null)
  const [comparisonCodes, setComparisonCodes] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [rollLoading, setRollLoading] = useState(false)
  const [rollError, setRollError] = useState<string | null>(null)

  const run = async () => {
    if (!validDates || monthlyAmount < 100 || stepUp < 0) return
    setResult(null)
    setLoading(true)
    setError(null)
    try {
      const r = await apiSIP({
        scheme_code: selectedCode,
        start_date: startDate,
        end_date: endDate,
        monthly_amount: monthlyAmount,
        step_up_pct: stepUp,
      })
      setResult(r)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }

  const runRolling = async () => {
    if (!selectedCode || !validRolling) return
    setRollResult(null)
    setRollLoading(true)
    setRollError(null)
    try {
      const r = await apiRollingComparison({
        comparison_codes: comparisonCodes,
        scheme_code: selectedCode,
        window_years: rollWindowYears,
        monthly_amount: rollAmount,
        step_up_pct: rollStepUp,
        frequency: rollFrequency,
      })
      setRollResult(r)
    } catch (e: unknown) {
      setRollError(e instanceof Error ? e.message : String(e))
    } finally {
      setRollLoading(false)
    }
  }

  const chartData = result ? sample(result.series, 500) : []
  const lastPt = result?.series[result.series.length - 1]

  // Normalise unit accumulation: express each series as % of its final value
  const unitAccData = (() => {
    if (!result) return []
    const pts = sample(result.series.filter((p) => p.invested_amount != null && p.cum_units != null), 400)
    const maxInv = Math.max(...pts.map((p) => p.invested_amount!))
    const maxUnits = Math.max(...pts.map((p) => p.cum_units!))
    if (maxInv === 0 || maxUnits === 0) return []
    return pts.map((p) => ({
      date: p.date,
      invested_pct: +((p.invested_amount! / maxInv) * 100).toFixed(2),
      units_pct: +((p.cum_units! / maxUnits) * 100).toFixed(2),
    }))
  })()

  const validRolling = Number.isInteger(rollWindowYears) && rollWindowYears >= 1 && rollWindowYears <= 20 && rollAmount >= 100 && rollStepUp >= 0
  const fundName = (code: string) => funds.find((fund) => fund.schemeCode === code)?.schemeName ?? code
  const rollPoints = rollResult?.base ?? []
  const aligned = rollResult?.comparison ?? []
  const alignedCodes = aligned.length > 0 ? [selectedCode, ...(rollResult?.comparison_codes ?? [])] : []
  const searchMatches = search.trim() ? funds.filter((fund) => fund.schemeCode !== selectedCode && !comparisonCodes.includes(fund.schemeCode) && matchesFundSearch(search, fund)).slice(0, 15) : []
  const hist = buildHistogram(rollPoints)

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-text">SIP Calculator</h1>
        <p className="mt-1 text-sm text-muted">
          Systematic Investment Plan — {selectedName || 'Select a fund from sidebar'}
        </p>
      </div>

      {/* Inputs */}
      <div className="rounded-xl border border-border bg-card p-5">
        <h2 className="text-sm font-semibold text-text mb-4">Parameters</h2>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">Monthly Amount (₹)</label>
            <input type="number" value={monthlyAmount} onChange={(e) => setMonthlyAmount(+e.target.value)} min={100}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">Annual Step-Up (%)</label>
            <input type="number" value={stepUp} onChange={(e) => setStepUp(+e.target.value)} min={0} step={1}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">Start Date</label>
            <input type="date" min={range?.first_date} max={range?.last_date} value={startDate} onChange={(e) => setStartDate(e.target.value)}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">End Date</label>
            <input type="date" min={range?.first_date} max={range?.last_date} value={endDate} onChange={(e) => setEndDate(e.target.value)}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent" />
          </div>
        </div>
        <div className="mt-4">
          <button onClick={run} disabled={!validDates || monthlyAmount < 100 || stepUp < 0 || loading}
            className="rounded-lg bg-accent px-5 py-2 text-sm font-semibold text-bg hover:bg-accent-hover disabled:opacity-50 transition-colors">
            {loading ? 'Calculating…' : 'Run SIP Analysis'}
          </button>
          {!selectedCode && <span className="ml-3 text-xs text-muted">Select a fund from the sidebar first</span>}
        </div>
      </div>

      {error && <div className="rounded-xl border border-loss/30 bg-loss/10 p-4 text-loss text-sm">{error}</div>}

      {dateError && <p className="text-sm text-loss">{dateError}</p>}
      {result && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <MetricCard label="XIRR" value={formatPct(result.xirr)}
              highlight={result.xirr != null ? (result.xirr >= 0 ? 'gain' : 'loss') : 'neutral'} />
            <MetricCard label="Total Invested" value={formatCurrency(lastPt?.invested_amount)} />
            <MetricCard label="Current Value" value={formatCurrency(lastPt?.current_value)} highlight="accent" />
            <MetricCard label="Gain / Loss"
              value={lastPt?.current_value != null && lastPt?.invested_amount != null
                ? formatCurrency(lastPt.current_value - lastPt.invested_amount) : '—'}
              highlight={lastPt?.current_value != null && lastPt?.invested_amount != null
                ? lastPt.current_value >= lastPt.invested_amount ? 'gain' : 'loss' : 'neutral'} />
          </div>

          {/* Portfolio value chart */}
          <div className="rounded-xl border border-border bg-card p-5">
            <h2 className="text-sm font-semibold text-text mb-4">Portfolio Value Over Time</h2>
            <ResponsiveContainer width="100%" height={300}>
              <AreaChart data={chartData}>
                <defs>
                  <linearGradient id="gradInvested" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#6b7280" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="#6b7280" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gradValue" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#f59e0b" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="#f59e0b" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                <XAxis dataKey="date" tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false}
                  axisLine={{ stroke: '#1e2232' }} tickFormatter={(v: string) => v.slice(0, 7)} interval="preserveStartEnd" />
                <YAxis tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#1e2232' }}
                  tickFormatter={(v: number) => v >= 1_00_000 ? `₹${(v / 1_00_000).toFixed(1)}L` : `₹${(v / 1000).toFixed(0)}K`} width={65} />
                <Tooltip contentStyle={{ background: '#0f1117', border: '1px solid #1e2232', borderRadius: 8, fontSize: 11, color: '#e2e8f0' }}
                  formatter={(v) => [`₹${(v as number)?.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`, undefined]} />
                <Legend wrapperStyle={{ fontSize: 11, color: '#6b7280' }} />
                <Area type="monotone" dataKey="invested_amount" name="Amount Invested" stroke="#6b7280"
                  fill="url(#gradInvested)" strokeWidth={1.5} dot={false} />
                <Area type="monotone" dataKey="current_value" name="Current Value" stroke="#f59e0b"
                  fill="url(#gradValue)" strokeWidth={2} dot={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>

          {/* Unit accumulation chart */}
          {unitAccData.length > 0 && (
            <div className="rounded-xl border border-border bg-card p-5">
              <h2 className="text-sm font-semibold text-text mb-1">Unit Accumulation — Normalised</h2>
              <p className="text-xs text-muted mb-4">Both series rescaled to 0–100% of their final value</p>
              <ResponsiveContainer width="100%" height={250}>
                <LineChart data={unitAccData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                  <XAxis dataKey="date" tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false}
                    axisLine={{ stroke: '#1e2232' }} tickFormatter={(v: string) => v.slice(0, 7)} interval="preserveStartEnd" />
                  <YAxis tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#1e2232' }}
                    tickFormatter={(v: number) => `${v.toFixed(0)}%`} width={48} />
                  <Tooltip contentStyle={{ background: '#0f1117', border: '1px solid #1e2232', borderRadius: 8, fontSize: 11, color: '#e2e8f0' }}
                    formatter={(v, name) => [`${(v as number)?.toFixed(1)}%`, name as string]} />
                  <Legend wrapperStyle={{ fontSize: 11, color: '#6b7280' }} />
                  <Line type="monotone" dataKey="invested_pct" name="Amount Invested %" stroke="#6b7280" strokeWidth={1.5} dot={false} />
                  <Line type="monotone" dataKey="units_pct" name="Units Accumulated %" stroke="#f59e0b" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </>
      )}

      {/* Rolling SIP XIRR */}
      <div className="rounded-xl border border-border bg-card p-5">
        <h2 className="text-sm font-semibold text-text mb-1">Rolling SIP XIRR Distribution</h2>
        <p className="text-xs text-muted mb-4">
          Each SIP invests monthly and redeems after the full selected duration. Daily checks every calendar-day start; weekly checks Mondays. Weekend and holiday NAVs use the latest published value.
        </p>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">SIP Duration (years)</label>
            <input type="number" value={rollWindowYears} onChange={(e) => setRollWindowYears(+e.target.value)} min={1} max={20} step={1}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">Monthly Amount (₹)</label>
            <input type="number" value={rollAmount} onChange={(e) => setRollAmount(+e.target.value)} min={100} step={100}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">Annual Step-Up (%)</label>
            <input type="number" value={rollStepUp} onChange={(e) => setRollStepUp(+e.target.value)} min={0} step={1}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted uppercase tracking-wider">Rolling Start Frequency</label>
            <select value={rollFrequency} onChange={(e) => setRollFrequency(e.target.value as 'Monthly' | 'Weekly' | 'Daily')}
              className="w-full rounded-lg border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent">
              <option>Monthly</option><option>Weekly</option><option>Daily</option>
            </select>
          </div>
        </div>
        <button onClick={runRolling} disabled={!selectedCode || !validRolling || rollLoading}
          className="rounded-lg bg-accent px-5 py-2 text-sm font-semibold text-bg hover:bg-accent-hover disabled:opacity-50 transition-colors">
          {rollLoading ? 'Computing…' : 'Compute Rolling XIRR'}
        </button>

        <div className="mt-4 space-y-2">
          <label className="block text-xs text-muted">
            Compare up to five additional funds
            <input type="search" value={search} onChange={(event) => setSearch(event.target.value)}
              disabled={comparisonCodes.length >= 5 || rollLoading}
              placeholder="Search funds by name or code"
              className="mt-1 block w-full rounded-lg border border-border bg-bg p-2 text-sm text-text" />
          </label>
          {search.trim() && <ul className="max-h-44 overflow-auto rounded-lg border border-border p-1 text-sm">
            {searchMatches.map((fund) => <li key={fund.schemeCode}><button type="button"
              className="w-full rounded px-2 py-1.5 text-left hover:bg-bg"
              onClick={() => { setComparisonCodes([...comparisonCodes, fund.schemeCode]); setSearch(''); setRollResult(null) }}>
              {fund.schemeName}
            </button></li>)}
            {searchMatches.length === 0 && <li className="p-2 text-muted">No matching funds.</li>}
          </ul>}
          <div className="flex flex-wrap gap-2">
            {comparisonCodes.map((code) => <button key={code} type="button" disabled={rollLoading}
              className="rounded-full border border-border px-3 py-1 text-xs"
              aria-label={`Remove ${fundName(code)}`}
              onClick={() => { setComparisonCodes(comparisonCodes.filter((chosen) => chosen !== code)); setRollResult(null) }}>
              {fundName(code)} ×
            </button>)}
          </div>
        </div>
        {rollResult?.unavailable_codes.map((code) => <p key={code} className="mt-2 text-sm text-loss">NAV history unavailable for {fundName(code)}.</p>)}
        {rollResult && rollResult.comparison_codes.length > 0 && rollPoints.length > 0 && (
          <p className="mt-2 text-sm text-muted">
            {aligned.length > 0 ? `Comparison uses ${aligned.length.toLocaleString()} SIP start dates shared by all displayed funds.` : 'The selected funds have no common rolling SIP start dates for these settings.'}
          </p>
        )}
        {rollError && <div className="mt-3 text-loss text-sm">{rollError}</div>}

        {rollResult && rollPoints.length === 0 && (
          <p className="mt-3 text-sm text-muted">No valid windows found — try a shorter duration.</p>
        )}

        {rollPoints.length > 0 && (
          <div className="mt-6 space-y-6">
            {/* Stats row */}
            <div className="flex flex-wrap gap-5 text-xs">
              {hist.mean != null && (
                <div className="flex flex-col gap-0.5">
                  <span className="text-muted uppercase tracking-wider">Mean</span>
                  <span className="font-semibold font-mono text-accent">{hist.mean.toFixed(2)}%</span>
                </div>
              )}
              {hist.median != null && (
                <div className="flex flex-col gap-0.5">
                  <span className="text-muted uppercase tracking-wider">Median</span>
                  <span className="font-semibold font-mono text-gain">{hist.median.toFixed(2)}%</span>
                </div>
              )}
              <div className="flex flex-col gap-0.5">
                <span className="text-muted uppercase tracking-wider">Min</span>
                <span className="font-semibold font-mono text-loss">
                  {Math.min(...rollPoints.map((p) => p.xirr!)).toFixed(2)}%
                </span>
              </div>
              <div className="flex flex-col gap-0.5">
                <span className="text-muted uppercase tracking-wider">Max</span>
                <span className="font-semibold font-mono text-gain">
                  {Math.max(...rollPoints.map((p) => p.xirr!)).toFixed(2)}%
                </span>
              </div>
              <div className="flex flex-col gap-0.5">
                <span className="text-muted uppercase tracking-wider">Windows</span>
                <span className="font-semibold font-mono text-text">{rollPoints.length}</span>
              </div>
            </div>

            {/* Histogram */}
            <div>
              <h3 className="text-xs font-semibold text-muted uppercase tracking-wider mb-3">
                XIRR Distribution
              </h3>
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={hist.data}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                  <XAxis dataKey="bucket" tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false}
                    axisLine={{ stroke: '#1e2232' }} tickFormatter={(v: number) => `${v}%`} />
                  <YAxis tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false}
                    axisLine={{ stroke: '#1e2232' }} width={36} />
                  <Tooltip contentStyle={{ background: '#0f1117', border: '1px solid #1e2232', borderRadius: 8, fontSize: 11, color: '#e2e8f0' }}
                    formatter={(v) => [v as number, 'Windows']} labelFormatter={(l) => `XIRR ~${l}%`} />
                  {hist.mean != null && (
                    <ReferenceLine x={hist.mean} stroke="#f59e0b" strokeDasharray="4 4"
                      label={{ value: 'Mean', fill: '#f59e0b', fontSize: 9 }} />
                  )}
                  {hist.median != null && (
                    <ReferenceLine x={hist.median} stroke="#34d399" strokeDasharray="4 4"
                      label={{ value: 'Median', fill: '#34d399', fontSize: 9 }} />
                  )}
                  <Bar dataKey="count" fill="#f59e0b" fillOpacity={0.7} radius={[2, 2, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>

            {/* XIRR by end date */}
            <div>
              <h3 className="text-xs font-semibold text-muted uppercase tracking-wider mb-3">
                XIRR by SIP End Date
              </h3>
              <ResponsiveContainer width="100%" height={220}>
                <LineChart data={aligned.length ? sample(aligned, 500) : sample(rollPoints, 500)}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e2232" />
                  <XAxis dataKey="end_date" tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false}
                    axisLine={{ stroke: '#1e2232' }} tickFormatter={(v: string) => v.slice(0, 7)} interval="preserveStartEnd" />
                  <YAxis tick={{ fill: '#6b7280', fontSize: 10 }} tickLine={false}
                    axisLine={{ stroke: '#1e2232' }} tickFormatter={(v: number) => `${v.toFixed(0)}%`} width={48} />
                  <Tooltip contentStyle={{ background: '#0f1117', border: '1px solid #1e2232', borderRadius: 8, fontSize: 11, color: '#e2e8f0' }}
                    formatter={(value, name) => [formatPct(value as number), name]}
                    labelFormatter={(label, items) => `End ${label} · Start ${items?.[0]?.payload?.start_date ?? '—'}`} />
                  <ReferenceLine y={0} stroke="#1e2232" strokeDasharray="4 4" />
                  {alignedCodes.length > 0 ? (
                    <>
                      <Legend />
                      {alignedCodes.map((code, index) => <Line key={code} type="monotone" dataKey={code}
                        name={fundName(code)} stroke={ROLLING_COLORS[index]} strokeWidth={1.5} dot={false} />)}
                    </>
                  ) : <Line type="monotone" dataKey="xirr" name={selectedName} stroke="#f59e0b" strokeWidth={1.5} dot={false} />}
                </LineChart>
              </ResponsiveContainer>
            </div>
            <details className="text-sm">
              <summary className="cursor-pointer text-text">Rolling SIP descriptive statistics</summary>
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-right text-xs">
                  <thead className="text-muted"><tr>
                    <th className="p-2 text-left">Fund</th>
                    {['Windows', 'Mean', 'Std. dev.', 'Min', 'P25', 'Median', 'P75', 'Max'].map((label) => <th key={label} className="p-2">{label}</th>)}
                  </tr></thead>
                  <tbody>{rollResult?.statistics.map((row) => <tr key={row.scheme_code} className="border-t border-border">
                    <th className="p-2 text-left font-normal">{fundName(row.scheme_code)}</th>
                    <td className="p-2">{row.count}</td>
                    {['mean', 'std', 'min', '25%', '50%', '75%', 'max'].map((stat) => <td key={stat} className="p-2 font-mono">{formatPct(row[stat] as number | null)}</td>)}
                  </tr>)}</tbody>
                </table>
              </div>
            </details>
          </div>
        )}
      </div>
    </div>
  )
}
