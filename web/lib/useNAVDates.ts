import { useEffect, useState } from 'react'
import { apiNAVRange, type NAVRange } from './api'

export function useNAVDates(code: string, sourceCode?: string) {
  const key = `${code}:${sourceCode ?? ''}`
  const [loaded, setLoaded] = useState<{ key: string; range?: NAVRange; error?: string }>()
  const [start, setStart] = useState<{ key: string; value: string }>()
  const [end, setEnd] = useState<{ key: string; value: string }>()

  useEffect(() => {
    if (!code || sourceCode === '') return
    let active = true
    Promise.all([apiNAVRange(code), sourceCode ? apiNAVRange(sourceCode) : undefined])
      .then(([target, source]) => {
        if (!active) return
        const first = source && source.first_date > target.first_date ? source.first_date : target.first_date
        const last = source && source.last_date < target.last_date ? source.last_date : target.last_date
        setLoaded(first < last
          ? { key, range: { first_date: first, last_date: last } }
          : { key, error: 'There is no usable NAV date range for the selected funds.' })
      })
      .catch((error: Error) => {
        if (active) setLoaded({ key, error: error.message })
      })
    return () => { active = false }
  }, [code, sourceCode, key])

  const range = loaded?.key === key ? loaded.range : undefined
  const startDate = start?.key === key ? start.value : range?.first_date ?? ''
  const endDate = end?.key === key ? end.value : range?.last_date ?? ''
  const valid = Boolean(range && startDate >= range.first_date && endDate <= range.last_date && startDate < endDate)
  return {
    startDate,
    endDate,
    setStartDate: (value: string) => setStart({ key, value }),
    setEndDate: (value: string) => setEnd({ key, value }),
    range,
    valid,
    error: loaded?.key === key ? loaded.error : undefined,
  }
}
