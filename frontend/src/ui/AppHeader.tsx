import { useEffect, useState, type ReactNode } from 'react'
import { Account } from './Account'

/** Alvo do efeito, conforme os metadados do SDK. `details` só aparece em telas largas (sempre na dica). */
export function DeviceBadge({ text, details }: { text: string; details?: string }) {
  return (
    <div title={details ? `${text} (${details})` : text} className="flex items-center gap-2 px-3 py-1.5 rounded-md bg-surface-container-low border border-outline text-xs font-code whitespace-nowrap">
      <span className="material-symbols-outlined text-sm text-secondary">memory</span>
      <span className="text-white font-semibold">{text}{details && <span className="hidden 2xl:inline"> ({details})</span>}</span>
    </div>
  )
}

/** Cabeçalho global: marca à esquerda, `center` opcional no meio e `children` (status, navegação, ações) à direita.
 *  `home`: para onde a marca leva (o estúdio, se não for dito).
 *  `overlay`: transparente sobre o conteúdo no topo da página; ganha o fundo ao rolar. */
export function AppHeader({ icon, badge, subtitle, center, home = '#/studio', overlay, children }: {
  icon: string; badge: string; subtitle?: string; center?: ReactNode; home?: string; overlay?: boolean; children?: ReactNode
}) {
  const [scrolled, setScrolled] = useState(false)
  useEffect(() => {
    if (!overlay) return
    const update = () => setScrolled(scrollY > 8)
    update()
    addEventListener('scroll', update, { passive: true })
    return () => removeEventListener('scroll', update)
  }, [overlay])
  const solid = !overlay || scrolled
  return (
    <div role="banner" className={`${overlay ? 'h-16' : 'min-h-16 py-2 sm:py-0'} border-b px-3 sm:px-6 flex items-center ${overlay ? 'justify-between' : 'flex-wrap gap-x-3 gap-y-2'} z-30 shrink-0 sticky top-0 transition-colors ${overlay ? '-mb-16' : ''} ${solid ? 'bg-surface-container border-outline shadow-md' : 'border-transparent'}`}>
      <div className="flex items-center gap-6 order-1">
        <a href={home} className="flex items-center gap-2.5 group">
          <div className="w-9 h-9 rounded-lg bg-primary/20 border border-primary/40 flex items-center justify-center text-secondary group-hover:scale-105 transition-transform">
            <span className="material-symbols-outlined text-xl">{icon}</span>
          </div>
          <div>
            <div className="font-headline text-headline-sm font-bold text-white tracking-tight flex items-center gap-2">ToneFX
              <span className="text-[10px] px-1.5 py-[3px] leading-none relative -top-0.5 rounded bg-primary/20 text-secondary border border-primary/30 font-code font-semibold">{badge}</span>
            </div>
            {subtitle && <p className="text-[11px] text-on-surface-container-low font-code -mt-0.5">{subtitle}</p>}
          </div>
        </a>
      </div>
      {center && <div className="flex-1 min-w-0 px-6 flex items-center order-2 sm:order-2">{center}</div>}
      {children && <div className="order-4 sm:order-3 w-full sm:w-auto sm:ml-auto flex flex-wrap items-center gap-2 sm:gap-3.5">{children}</div>}
      <div className={`order-2 sm:order-4 ml-auto ${children ? 'sm:ml-0' : ''} flex items-center`}><Account /></div>
    </div>
  )
}

/** Navegação do cabeçalho: a biblioteca e as extras (funções opcionais, como o firmware da GP-150). */
export function StudioNav({ active, extras }: { active: 'studio' | 'extras'; extras: boolean }) {
  const on = 'px-3.5 py-1.5 rounded-md bg-surface-container-high text-white font-semibold flex items-center gap-1.5 shadow-sm'
  const off = 'px-3.5 py-1.5 rounded-md text-on-surface-container-low hover:text-white hover:bg-surface-container-high/60 transition-colors flex items-center gap-1.5'
  return (
    <nav className="flex items-center bg-surface-container-low p-1 rounded-lg border border-outline font-label text-xs">
      <a href="#/studio" className={active === 'studio' ? on : off}>
        <span className={`material-symbols-outlined text-sm ${active === 'studio' ? 'text-secondary' : ''}`}>dashboard</span>
        <span>Estúdio de Efeitos</span>
      </a>
      {extras && <a href="#/extras" className={active === 'extras' ? on : off}>
        <span className={`material-symbols-outlined text-sm ${active === 'extras' ? 'text-secondary' : ''}`}>extension</span>
        <span>Extras</span>
      </a>}
    </nav>
  )
}
