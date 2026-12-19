import { Component, type ErrorInfo, type ReactNode } from 'react'

/** Um erro de renderização não deixa mais a tela preta: mostra o erro (para diagnóstico) e um botão para recarregar. */
export class ErrorBoundary extends Component<{ children: ReactNode; home?: string; homeLabel?: string }, { error: Error | null }> {
  state = { error: null as Error | null }
  static getDerivedStateFromError(error: Error) { return { error } }
  componentDidCatch(error: Error, info: ErrorInfo) { console.error('erro de renderização', error, info.componentStack) }
  render() {
    const { error } = this.state
    const { home = '#/studio', homeLabel = 'Voltar ao Estúdio' } = this.props
    if (!error) return this.props.children
    return (
      <div className="min-h-screen bg-[#0b0f14] text-gray-200 flex items-center justify-center p-6 font-mono text-sm">
        <div className="max-w-2xl w-full border border-red-500/40 bg-red-500/10 rounded-xl p-5 flex flex-col gap-3">
          <b className="text-red-300">Algo quebrou ao montar esta tela.</b>
          <pre className="whitespace-pre-wrap break-words text-xs text-red-200">{error.message}</pre>
          <div className="flex gap-3">
            <button type="button" onClick={() => location.reload()} className="px-3 py-1.5 rounded bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold">Recarregar</button>
            <a href={home} onClick={() => this.setState({ error: null })} className="px-3 py-1.5 rounded border border-gray-600 text-xs hover:bg-white/5">{homeLabel}</a>
          </div>
        </div>
      </div>
    )
  }
}
