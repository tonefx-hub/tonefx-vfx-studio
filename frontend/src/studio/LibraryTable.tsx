import { ago, type ProjectSummary } from '../api'

// bolinha de estado: azul = build ok, vermelho = falhou, cinza = sem build
const dot = (p: ProjectSummary) => !p.build ? 'bg-gray-500' : p.build.ok ? 'bg-secondary' : 'bg-error'

function BuildState({ p }: { p: ProjectSummary }) {
  if (!p.build) return <span className="text-on-surface-container-low">sem build</span>
  if (!p.build.ok) return <span className="text-error flex items-center gap-1">
    <span className="material-symbols-outlined text-xs">error</span>falhou ({p.build.stage})</span>
  return <span className="text-success flex items-center gap-1">
    <span className="material-symbols-outlined text-xs">check_circle</span>ok · {p.build.stage}</span>
}

export function LibraryTable({ list, open, remove }: {
  list: ProjectSummary[]; open: (id: string) => void; remove: (p: ProjectSummary) => void
}) {
  if (!list.length) return (
    <div className="border border-outline rounded-lg bg-surface-container-low p-8 text-center text-xs font-code text-on-surface-container-low">
      Nenhum efeito ainda. Crie o primeiro com “Crie usando Inteligência Artificial”, importe um .zip ou conecte seu agente via MCP.
    </div>
  )
  return (
    <div className="overflow-x-auto border border-outline rounded-lg bg-surface-container-low">
      <table className="w-full text-left text-xs font-code">
        <thead className="bg-surface-container-high text-on-surface-container-low uppercase tracking-wider text-[11px] border-b border-outline">
          <tr>
            <th className="p-3">Efeito</th>
            <th className="p-3">Id</th>
            <th className="p-3">Pedais</th>
            <th className="p-3">Estado do build</th>
            <th className="p-3">Atualizado</th>
            <th className="p-3 text-right">Ações</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-outline/50">
          {list.map(p => (
            <tr key={p.id} onClick={() => open(p.id)}
              className="hover:bg-surface-container/50 transition-colors group cursor-pointer">
              <td className="p-3 font-semibold text-white">
                <div className="flex items-center gap-2">
                  <span className={`w-2 h-2 rounded-full ${dot(p)}`}></span>
                  <span className="font-bold">{p.title}</span>
                  {p.template && <span className="text-[10px] text-on-surface-container-low font-normal">{p.template}</span>}
                  {p.market && <span title={p.market.changed ? 'O código daqui é diferente do publicado' : 'Igual ao publicado'}
                    className="px-1.5 py-0.5 rounded text-[10px] font-normal bg-success/10 text-success border border-success/30 whitespace-nowrap">
                    {p.market.channel === 'community' ? 'Community' : 'Verified'} v{p.market.version}{p.market.changed && ' · alterado aqui'}</span>}
                </div>
              </td>
              <td className="p-3 text-on-surface-container-low">{p.id}</td>
              <td className="p-3">
                <div className="flex flex-wrap gap-1">
                  {(p.pedals ?? []).map(t => <span key={t} className="px-2 py-0.5 rounded bg-surface-container-high text-secondary border border-outline">{t}</span>)}
                </div>
              </td>
              <td className="p-3"><BuildState p={p} /></td>
              <td className="p-3 text-on-surface-container-low">{ago(p.updated)}</td>
              <td className="p-3 text-right" onClick={e => e.stopPropagation()}>
                <div className="inline-flex items-center gap-1.5">
                  <button type="button" onClick={() => open(p.id)} aria-label={`editar ${p.title}`}
                    className="px-2.5 py-1 rounded bg-surface-container-high hover:bg-primary hover:text-white text-secondary transition-colors inline-flex items-center gap-1 text-[11px]">
                    <span className="material-symbols-outlined text-xs">edit</span> Editar
                  </button>
                  <button type="button" onClick={() => remove(p)} title="Excluir" aria-label={`apagar ${p.title}`}
                    className="p-1 text-on-surface-container-low hover:text-error">
                    <span className="material-symbols-outlined text-sm">delete</span>
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
