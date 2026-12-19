import { useFeature } from '../auth'
import { Panel } from '../ui/Shell'

export function StudioHero({ workspace }: { workspace: string }) {
  const ai = useFeature('ai')
  return (
    <Panel className="flex flex-col justify-center">
      <div>
        <h3 className="text-headline-sm font-bold text-white flex items-center gap-2">
          <span className="material-symbols-outlined text-2xl text-secondary">auto_awesome</span>
          Sua central de efeitos para pedais
        </h3>
        <p className="text-sm text-on-surface-container-low mt-1.5 leading-relaxed">
          Crie seus efeitos, teste com guitarra e publique no marketplace, tudo num lugar só.
          Seus timbres, do jeito que você toca.</p>
        <ol className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-4 p-0 m-0 list-none">
          {([['edit_note', 'Crie ou descreva', ai ? 'Escreva em C ou conte o som para a IA.' : 'Escreva em C a partir de um modelo.'],
             ['graphic_eq', 'Teste com guitarra', 'Ouça o efeito sobre trechos de guitarra, com os knobs.'],
             ['storefront', 'Publique', 'Envie ao marketplace quando estiver pronto.']] as const).map(([icon, t, d], i) => (
            <li key={t} className="relative overflow-hidden rounded-xl border border-outline bg-gradient-to-br from-surface-container-high/60 to-surface-container-low p-3.5">
              <span aria-hidden className="absolute -right-1 -top-3 text-6xl font-headline font-extrabold text-white/[0.04] select-none">{i + 1}</span>
              <div className="flex items-center gap-2.5">
                <span className="w-8 h-8 shrink-0 rounded-lg bg-primary/15 border border-primary/30 text-secondary flex items-center justify-center">
                  <span className="material-symbols-outlined text-lg">{icon}</span></span>
                <span className="text-sm font-semibold text-white leading-tight">{t}</span>
              </div>
              <p className="mt-2 text-xs text-on-surface-container-low leading-relaxed">{d}</p>
            </li>))}
        </ol>
        {workspace && <p className="mt-3 text-[11px] font-code text-on-surface-container-low truncate">pasta: {workspace}</p>}
      </div>
    </Panel>
  )
}
