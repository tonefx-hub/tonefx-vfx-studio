import { useEffect, useState } from 'react'
import { api, type PublicationDetails } from '../api'

type Draft = Omit<PublicationDetails, 'price' | 'promo_price'> & { price: string; promo_price: string }
const empty: Draft = { channel: 'community', price: '0', promo_price: '', description: '', license: null, video: '', cover: null, knob_defaults: true, tested_on_device: false }
const key = (pid: string) => `tonefx.publish.draft.${pid}`
function read(pid: string): Draft | null {
  try {
    const saved = JSON.parse(localStorage.getItem(key(pid)) ?? 'null')
    return saved && typeof saved === 'object' ? { ...empty, ...saved } : null
  } catch { return null }
}

export function usePublicationDraft(pid: string) {
  const [draft, setDraft] = useState<Draft>(() => read(pid) ?? empty)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    setReady(false); setError('')
    const local = read(pid)
    if (local) { setDraft(local); setReady(true); return }
    setDraft(empty)
    api.publication(pid).then(data => {
      if (active) setDraft({ ...empty, ...data, price: String(data.price).replace('.', ','),
        promo_price: data.promo_price == null ? '' : String(data.promo_price).replace('.', ',') })
    }).catch(e => { if (active) setError(e.message) })
      .finally(() => { if (active) setReady(true) })
    return () => { active = false }
  }, [pid])
  useEffect(() => {
    if (ready) try { localStorage.setItem(key(pid), JSON.stringify(draft)) } catch { /* browser storage unavailable */ }
  }, [pid, draft, ready])
  const edit = (patch: Partial<Draft>) => setDraft(previous => ({ ...previous, ...patch }))
  return { draft, edit, ready, error }
}
