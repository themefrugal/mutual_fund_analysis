import type { PastForwardObservation } from '@/lib/api'

const ZONES = ['Low', 'Middle', 'High'] as const

export function quantile(sorted: number[], fraction: number): number {
  const position = (sorted.length - 1) * fraction
  const index = Math.floor(position)
  return sorted[index] + (sorted[Math.ceil(position)] - sorted[index]) * (position - index)
}

export default function ReturnZonePlot({ points }: { points: PastForwardObservation[] }) {
  if (!points.length) return null
  const values = points.map((point) => point.forward_cagr)
  const low = Math.min(...values)
  const high = Math.max(...values)
  const x = (value: number) => high === low ? 350 : 100 + 500 * (value - low) / (high - low)

  return (
    <figure className="mt-4">
      <svg viewBox="0 0 630 165" className="w-full max-w-4xl" role="img" aria-label="Subsequent CAGR box plots by trailing return zone">
        {ZONES.map((zone, index) => {
          const sorted = points.filter((point) => point.zone === zone).map((point) => point.forward_cagr).sort((a, b) => a - b)
          if (!sorted.length) return null
          const lower = quantile(sorted, .25)
          const median = quantile(sorted, .5)
          const upper = quantile(sorted, .75)
          const iqr = upper - lower
          const inliers = sorted.filter((value) => value >= lower - 1.5 * iqr && value <= upper + 1.5 * iqr)
          const left = inliers[0] ?? lower
          const right = inliers.at(-1) ?? upper
          const outliers = [...new Set(sorted.filter((value) => value < left || value > right))]
          const y = 25 + index * 39
          return (
            <g key={zone}>
              <title>{`${zone}: P25 ${lower.toFixed(2)}%, median ${median.toFixed(2)}%, P75 ${upper.toFixed(2)}%`}</title>
              <text x="15" y={y + 4} fill="currentColor" fontSize="13">{zone}</text>
              <line x1={x(left)} x2={x(right)} y1={y} y2={y} stroke="#60a5fa" />
              {[left, right].map((value, cap) => <line key={cap} x1={x(value)} x2={x(value)} y1={y - 5} y2={y + 5} stroke="#60a5fa" />)}
              <rect x={x(lower)} y={y - 10} width={Math.max(1, x(upper) - x(lower))} height="20" fill="#1e3a8a" stroke="#60a5fa" />
              <line x1={x(median)} x2={x(median)} y1={y - 10} y2={y + 10} stroke="#fbbf24" strokeWidth="2" />
              {outliers.map((value) => <circle key={value} cx={x(value)} cy={y} r="2" fill="#60a5fa" />)}
            </g>
          )
        })}
        {(high === low ? [low] : [low, (low + high) / 2, high]).map((value) => (
          <text key={value} x={x(value)} y="135" textAnchor="middle" fill="currentColor" fontSize="12">{value.toFixed(1)}%</text>
        ))}
        <text x="350" y="157" textAnchor="middle" fill="currentColor" fontSize="12">Subsequent CAGR</text>
      </svg>
    </figure>
  )
}
