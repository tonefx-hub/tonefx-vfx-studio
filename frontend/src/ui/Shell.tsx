import type { ReactNode } from 'react'

/** Raiz de toda tela no visual do Stitch (escuro, Inter): escopa o CSS em `.mk` e dá o fundo. O editor usa o mesmo. */
export function Shell({ children, fill }: { children: ReactNode; fill?: boolean }) {
  // fill: a tela ocupa exatamente a janela e rola por dentro (o editor); senão ela cresce com o conteúdo
  return (
    <div className={`mk ${fill ? 'h-screen overflow-hidden' : 'min-h-screen'} flex flex-col bg-surface text-on-surface font-body antialiased selection:bg-primary/30 selection:text-white`}>
      {children}
    </div>
  )
}

/** Área de conteúdo padrão das telas de gestão (largura máxima + coluna). */
export function Page({ width = 'max-w-7xl', children }: { width?: string; children: ReactNode }) {
  return <div role="main" className={`flex-1 ${width} w-full mx-auto p-6 flex flex-col gap-6`}>{children}</div>
}

/** Cartão base do design: superfície, borda e raio. */
export function Panel({ className = '', children }: { className?: string; children: ReactNode }) {
  return <div className={`bg-surface-container border border-outline rounded-xl p-5 shadow-sm ${className}`}>{children}</div>
}

/** Indicador de carregamento (anunciado a leitores de tela). */
export function Loading({ label = 'Carregando…' }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-3 text-sm text-on-surface-container-low py-6">
      <span className="inline-block w-5 h-5 rounded-full border-2 border-outline border-t-secondary animate-spin" aria-hidden="true" />
      {label}
    </div>
  )
}
