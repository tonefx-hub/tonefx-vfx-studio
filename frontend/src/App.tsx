import { lazy, Suspense, useEffect, useState } from 'react'
import { Studio } from './studio/Studio'
import { ExtrasList, ExtraPageView } from './studio/Extras'
import { Shell } from './ui/Shell'
import { api } from './api'
const Editor = lazy(() => import('./editor/Editor').then(m => ({ default: m.Editor })))

// #/ e #/studio = a biblioteca; #/p/<id> = o editor (abas: ?tab=); #/extras = as funções opcionais; #/extras/<id> = uma delas
const route = () => {
  const h = location.hash
  const p = h.match(/^#\/p\/([a-z0-9-]{1,40})(?:\?.*)?$/)
  if (p) return { page: 'effect' as const, id: p[1] }
  const x = h.match(/^#\/extras\/([a-z0-9-]+)$/)
  if (x) return { page: 'extra' as const, id: x[1] }
  if (h === '#/extras') return { page: 'extras' as const, id: '' }
  return { page: 'studio' as const, id: '' }
}

export default function App() {
  const [r, setR] = useState(route)
  const [extras, setExtras] = useState<number | null>(null)
  useEffect(() => {
    const on = () => setR(route())
    addEventListener('hashchange', on)
    return () => removeEventListener('hashchange', on)
  }, [])
  useEffect(() => { api.extras().then(x => setExtras(x.length)).catch(() => setExtras(0)) }, [])
  const open = (id: string) => { location.hash = `#/p/${id}` }
  if (r.page === 'effect') return (
    <Suspense fallback={<Shell fill><p className="p-6 text-xs font-code text-on-surface-container-low">Carregando…</p></Shell>}>
      <Editor key={r.id} id={r.id} back={() => { location.hash = '#/studio' }} />
    </Suspense>
  )
  if (r.page === 'extras') return <ExtrasList />
  if (r.page === 'extra') return <ExtraPageView id={r.id} />
  return <Studio hasExtras={!!extras} open={open} />
}
