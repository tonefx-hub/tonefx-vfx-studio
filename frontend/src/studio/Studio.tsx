import { useCallback, useEffect, useState } from 'react'
import '../ui/ui.css'
import { api, type ProjectSummary } from '../api'
import { AppHeader, StudioNav } from '../ui/AppHeader'
import { Page, Panel, Shell } from '../ui/Shell'
import { LibraryTable } from './LibraryTable'
import { NewEffectModal } from './NewEffectModal'
import { QuickActions } from './QuickActions'
import { StudioHero } from './StudioHero'

// A tela inicial (#/studio): a biblioteca de efeitos. O que é de um dispositivo (firmware, slots) fica nas Extras.
export function Studio({ hasExtras, open }: { hasExtras: boolean; open: (id: string) => void }) {
  const [list, setList] = useState<ProjectSummary[] | null>(null)
  const [creating, setCreating] = useState(false)
  const [workspace, setWorkspace] = useState('')
  const [err, setErr] = useState('')

  const reload = useCallback(() => api.projects().then(setList).catch(e => setErr(e.message)), [])
  useEffect(() => { reload() }, [reload])
  useEffect(() => { api.health().then(h => setWorkspace(h.workspace)).catch(() => undefined) }, [])

  const remove = async (p: ProjectSummary) => {
    if (!confirm(`Apagar o efeito "${p.title}"? Não dá para desfazer.`)) return
    try { await api.remove(p.id); reload() } catch (e) { setErr((e as Error).message) }
  }

  return (
    <Shell>
      <AppHeader icon="tune" badge="STUDIO" subtitle="Gerenciador de Efeitos VFX">
        <StudioNav active="studio" extras={hasExtras} />
      </AppHeader>

      <Page>
        {err && <p className="text-xs font-code text-error">{err}</p>}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2"><StudioHero /></div>
          <QuickActions workspace={workspace} onAi={() => setCreating(true)} />
        </div>

        <Panel className="flex flex-col gap-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-outline pb-4">
            <div>
              <h3 className="text-headline-sm font-bold text-white flex items-center gap-2">
                Biblioteca de Efeitos
                <span className="text-xs font-code font-normal px-2 py-0.5 rounded bg-surface-container-high text-secondary border border-outline">
                  {list?.length ?? '…'} {list?.length === 1 ? 'efeito' : 'efeitos'}
                </span>
              </h3>
              <p className="text-xs text-on-surface-container-low mt-0.5">Clique num efeito para abrir o editor: código, knobs, teste e publicação.</p>
              {workspace && <p className="mt-3 text-[11px] font-code text-on-surface-container-low break-all">pasta: {workspace}</p>}
            </div>
          </div>
          {list
            ? <LibraryTable list={list} open={open} remove={remove} />
            : <p className="text-xs font-code text-on-surface-container-low">Carregando…</p>}
        </Panel>
      </Page>

      {creating && <NewEffectModal initialTemplate="ai"
        onCreated={open} onClose={() => setCreating(false)} />}
    </Shell>
  )
}
