import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type PublicationStatus } from '../api'

export function usePublicationStatus(pid: string, enabled: boolean, paused: boolean) {
  const [data, setData] = useState<PublicationStatus | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const sequence = useRef(0)
  const pending = useRef<Promise<void> | null>(null)
  const refresh = useCallback(async (force = false): Promise<void> => {
    if (!enabled) return
    if (pending.current) {
      await pending.current
      if (!force) return
    }
    const ticket = ++sequence.current
    setLoading(true)
    const work = (async () => {
      try {
        const next = await api.publicationStatus(pid)
        if (ticket === sequence.current) { setData(next); setError('') }
      } catch (e) { if (ticket === sequence.current) setError((e as Error).message) }
      finally { if (ticket === sequence.current) setLoading(false) }
    })()
    pending.current = work
    await work
    if (pending.current === work) pending.current = null
  }, [pid, enabled])

  useEffect(() => {
    setData(null); setError(''); setLoading(false)
    return () => { sequence.current++; pending.current = null }
  }, [pid, enabled])

  useEffect(() => {
    if (!enabled || paused) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      if (document.visibilityState !== 'hidden') await refresh()
      if (active) timer = setTimeout(poll, 15000)
    }
    const focus = () => { void refresh() }
    void poll()
    window.addEventListener('focus', focus)
    return () => { active = false; clearTimeout(timer); window.removeEventListener('focus', focus) }
  }, [enabled, paused, refresh])

  return { data, loading, error, refresh }
}
