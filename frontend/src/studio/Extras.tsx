import { useEffect, useState, type ComponentType } from 'react'
import '../ui/ui.css'
import { api } from '../api'
import { AppHeader, StudioNav } from '../ui/AppHeader'
import { Page, Panel, Shell } from '../ui/Shell'

// Extras: funções opcionais, cada uma numa pasta de src/extras/<id>/ (index.tsx) e de extras/<id>/ no backend.
// Apagar a pasta tira a função do menu e da tela; nada da biblioteca depende dela.
type ExtraPage = { default: ComponentType }
const pages = import.meta.glob<ExtraPage>('../extras/*/index.tsx', { eager: true })
const pageOf = (id: string): ComponentType | null => {
  const m = pages[`../extras/${id}/index.tsx`]
  return m ? m.default : null
}

export function ExtrasList() {
  const [list, setList] = useState<{ id: string; title: string; menu: string }[] | null>(null)
  useEffect(() => { api.extras().then(setList).catch(() => setList([])) }, [])
  return (
    <Shell>
      <AppHeader icon="tune" badge="STUDIO" subtitle="Gerenciador de Efeitos VFX">
        <StudioNav active="extras" extras />
      </AppHeader>
      <Page>
        <Panel className="flex flex-col gap-4">
          <div>
            <h3 className="text-headline-sm font-bold text-white">Extras</h3>
            <p className="text-xs text-on-surface-container-low mt-0.5">Funções opcionais. Nenhuma delas é necessária para criar e publicar efeitos.</p>
          </div>
          {list === null ? <p className="text-xs font-code text-on-surface-container-low">Carregando…</p>
            : list.length === 0 ? <p className="text-xs font-code text-on-surface-container-low">Nenhum extra instalado.</p>
            : <ul className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-0 m-0 list-none">
                {list.map(x => (
                  <li key={x.id}>
                    <a href={`#/extras/${x.id}`} className="block p-4 rounded-lg border border-outline bg-surface-container-low hover:bg-surface-container-high transition-colors">
                      <div className="flex items-center gap-2 text-white font-semibold">
                        <span className="material-symbols-outlined text-secondary">extension</span>{x.title}
                      </div>
                      <p className="text-[11px] font-code text-on-surface-container-low mt-1">{x.menu}</p>
                    </a>
                  </li>))}
              </ul>}
        </Panel>
      </Page>
    </Shell>
  )
}

export function ExtraPageView({ id }: { id: string }) {
  const Page_ = pageOf(id)
  return (
    <Shell>
      <AppHeader icon="tune" badge="STUDIO" subtitle="Gerenciador de Efeitos VFX">
        <StudioNav active="extras" extras />
      </AppHeader>
      <Page>
        {Page_ ? <Page_ /> : <Panel><p className="text-xs font-code text-on-surface-container-low">Este extra não está instalado nesta cópia do Studio.</p></Panel>}
      </Page>
    </Shell>
  )
}
