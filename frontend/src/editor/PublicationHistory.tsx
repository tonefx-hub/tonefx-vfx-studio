import type { PublicationStatus } from '../api'

const STATUS: Record<string, [string, string]> = {
  pending: ['Em revisão', 'text-warning'], approved: ['Aprovado', 'text-success'],
  rejected: ['Recusado', 'text-error'], withdrawn: ['Retirado', 'text-on-surface-container-low'],
}
const date = (value?: string | null) => {
  if (!value) return '—'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? '—' : parsed.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
}
const price = (value: number) => value.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })

export function PublicationHistory({ data, loading, error, busy, onRefresh, onWithdraw, onUnlist }: {
  data: PublicationStatus | null; loading: boolean; error: string; busy: boolean
  onRefresh: () => void; onWithdraw: (id: string) => void; onUnlist: () => void
}) {
  return (
    <section className="flex flex-col gap-3 border-t border-outline pt-4">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-white">Publicação e versões</h3>
        <button type="button" onClick={onRefresh} disabled={loading || busy}
          className="text-xs text-secondary hover:underline disabled:opacity-50">{loading ? 'Atualizando…' : 'Atualizar'}</button>
      </div>
      <p className="text-[11px] text-on-surface-container-low">O acompanhamento é atualizado automaticamente enquanto esta aba está aberta.</p>
      {error && <p role="alert" className="text-xs text-error">{error}</p>}
      {data?.live ? <div className="rounded-md border border-outline bg-surface-container-low p-3 text-xs flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-semibold text-white">v{data.live.version} · {data.live.channel === 'community' ? 'Community' : 'Verified'} · <span className="text-success">No ar</span></span>
          <button type="button" onClick={onUnlist} disabled={busy || loading} className="text-error hover:underline disabled:opacity-50">Tirar do ar</button>
        </div>
        <span className="text-on-surface-container-low">{date(data.live.publishedAt)} · {price(data.live.price)}{data.live.promo_price != null ? ` · com desconto: ${price(data.live.promo_price)}` : ''}</span>
      </div> : data && <p className="text-xs text-on-surface-container-low">{data.id ? 'Nenhuma versão no ar.' : 'Este efeito ainda não foi publicado.'}</p>}

      {!!data?.submissions.length && <div className="flex flex-col gap-2">
        <h4 className="text-xs font-semibold text-white">Envios para revisão</h4>
        {data.submissions.map(submission => {
          const [label, color] = STATUS[submission.status] ?? [submission.status, 'text-on-surface-container-low']
          return <div key={submission.id} className="rounded-md border border-outline bg-surface-container-low p-3 text-xs flex flex-col gap-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-white">v{submission.version} · <span className={color}>{label}</span>{submission.port ? ` · Port para ${submission.port.target}` : ''}</span>
              {submission.status === 'pending' && <button type="button" onClick={() => onWithdraw(submission.id)} disabled={busy || loading}
                className="text-secondary hover:underline disabled:opacity-50">Retirar envio</button>}
            </div>
            <span className="text-on-surface-container-low">{date(submission.createdAt)}{submission.price != null ? ` · ${price(submission.price)}` : ''}</span>
            {submission.status === 'rejected' && submission.reason && <p className="text-error">Motivo: {submission.reason}</p>}
            {submission.reviewedAt && <span className="text-on-surface-container-low">Decidido em {date(submission.reviewedAt)}</span>}
          </div>
        })}
      </div>}

      {!!data?.versions.length && <div className="flex flex-col gap-2">
        <h4 className="text-xs font-semibold text-white">Versões publicadas</h4>
        {data.versions.map(version => {
          const live = data.live?.version === version.version && data.live.channel === version.channel
          return <div key={`${version.channel}-${version.version}`} className="rounded-md border border-outline bg-surface-container-low p-3 text-xs">
            <p className="text-white">v{version.version} · {version.channel === 'community' ? 'Community' : 'Verified'} · <span className={live ? 'text-success' : 'text-on-surface-container-low'}>{live ? 'No ar' : data.live ? 'Versão anterior' : 'Fora do ar'}</span></p>
            <p className="text-on-surface-container-low mt-1">{date(version.publishedAt)} · {price(version.price)}</p>
          </div>
        })}
        <p className="text-[11px] text-on-surface-container-low">O histórico da Community é preservado neste workspace a partir das versões acompanhadas pelo Studio.</p>
      </div>}
    </section>
  )
}
