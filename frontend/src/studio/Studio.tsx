import { useCallback, useEffect, useRef, useState } from 'react'
import '../ui/ui.css'
import { api, type ProjectSummary, type SyncResult } from '../api'
import { ACCOUNT_CHANGED } from '../ui/Account'
import { AppHeader, StudioNav } from '../ui/AppHeader'
import { Page, Panel, Shell } from '../ui/Shell'
import { LibraryTable } from './LibraryTable'
import { NewEffectModal } from './NewEffectModal'
import { QuickActions } from './QuickActions'
import { StudioHero } from './StudioHero'

// o que a sincronização fez, para a pessoa; vazio quando não há nada a dizer
const syncNote = (r: SyncResult) => [
  r.added?.length && `Baixados do marketplace: ${r.added.join(', ')}.`,
  r.updated?.length && `Atualizados para a versão publicada: ${r.updated.join(', ')}.`,
  r.kept?.length && `Diferentes do publicado, mantive o código daqui: ${r.kept.join(', ')}.`,
  ...(r.failed ?? []).map(f => `${f.name} não foi sincronizado: ${f.reason}.`),
].filter(Boolean).join(' ')

// A tela inicial (#/studio): a biblioteca de efeitos. O que é de um dispositivo (firmware, slots) fica nas Extras.
export function Studio({ hasExtras, open }: { hasExtras: boolean; open: (id: string) => void }) {
  const [list, setList] = useState<ProjectSummary[] | null>(null)
  const [creating, setCreating] = useState(false)
  const [workspace, setWorkspace] = useState('')
  const [err, setErr] = useState('')
  const [importing, setImporting] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [note, setNote] = useState('')
  const importRef = useRef<HTMLInputElement>(null)

  const reload = useCallback(() => api.projects().then(setList).catch(e => setErr(e.message)), [])
  useEffect(() => { reload() }, [reload])
  // ao abrir (asked = false) é silenciosa: sem conta ou sem internet, a biblioteca local continua normal
  const sync = useCallback(async (asked: boolean) => {
    setSyncing(true)
    if (asked) { setErr(''); setNote('') }
    try {
      const r = await api.sync(asked)
      if (r.signed_in) { setNote(syncNote(r) || (asked ? 'Tudo sincronizado com o marketplace.' : '')); await reload() }
      else if (asked) setNote('Entre no marketplace, no topo da página, para sincronizar os seus efeitos.')
    } catch (e) { if (asked) setErr(`Não foi possível sincronizar: ${(e as Error).message}`) }
    setSyncing(false)
  }, [reload])
  useEffect(() => {
    const quiet = () => { sync(false) }
    quiet()
    addEventListener(ACCOUNT_CHANGED, quiet)                  // quem acabou de entrar já vê os seus efeitos
    return () => removeEventListener(ACCOUNT_CHANGED, quiet)
  }, [sync])
  useEffect(() => { api.health().then(h => setWorkspace(h.workspace)).catch(() => undefined) }, [])

  const remove = async (p: ProjectSummary) => {
    if (!confirm(`Apagar o efeito "${p.title}"? Não dá para desfazer.${p.market ? ' Ele continua no marketplace.' : ''}`)) return
    try { await api.remove(p.id); reload() } catch (e) { setErr((e as Error).message) }
  }

  const importZip = async (f?: File) => {
    if (!f) return
    setErr(''); setImporting(true)
    try { open((await api.importProject(f)).id) }
    catch (e) { setErr(`Não foi possível importar ${f.name}: ${(e as Error).message}`) }
    finally {
      setImporting(false)
      if (importRef.current) importRef.current.value = ''      // o mesmo arquivo pode ser escolhido de novo
    }
  }

  return (
    <Shell>
      <AppHeader icon="tune" badge="STUDIO" subtitle="Gerenciador de Efeitos VFX">
        <StudioNav active="studio" extras={hasExtras} />
      </AppHeader>

      <Page>
        {err && <p role="alert" className="text-xs font-code text-error">{err}</p>}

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
            <div className="shrink-0 self-start sm:self-center flex flex-wrap gap-2">
            <button type="button" onClick={() => sync(true)} disabled={syncing} aria-busy={syncing}
              title="Traz os efeitos que você publicou, inclusive os que apagou aqui. Não altera código editado."
              className="py-2 px-3 bg-surface-container-high hover:bg-outline disabled:opacity-60 text-on-surface border border-outline rounded-lg inline-flex items-center gap-1.5 font-label text-xs font-semibold transition-colors">
              <span className={`material-symbols-outlined text-base ${syncing ? 'animate-spin' : ''}`}>sync</span>
              <span>{syncing ? 'Sincronizando…' : 'Sincronizar'}</span>
            </button>
            <button type="button" onClick={() => importRef.current?.click()} disabled={importing} aria-busy={importing}
              title="Um .zip com effect.c e manifest.json, como o exportado pelo fx-studio"
              className="py-2 px-3 bg-secondary/15 hover:bg-secondary/25 disabled:opacity-60 text-secondary border border-secondary/40 rounded-lg inline-flex items-center gap-1.5 font-label text-xs font-semibold transition-colors">
              <span className="material-symbols-outlined text-base">upload</span>
              <span>{importing ? 'Importando…' : 'Importar efeito (.zip)'}</span>
            </button>
            </div>
            <input ref={importRef} type="file" accept=".zip,application/zip" hidden aria-label="Arquivo .zip do efeito"
              onChange={e => importZip(e.target.files?.[0])} />
          </div>
          {note && <p role="status" className="text-xs font-code text-on-surface-container-low">{note}</p>}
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
