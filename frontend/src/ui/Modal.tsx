import { useEffect, type ReactNode } from 'react'

/** Janela modal do design: fundo escurecido, Esc e clique fora fecham. */
export function Modal({ label, onClose, width = 'max-w-lg', children }: {
  label: string; onClose: () => void; width?: string; children: ReactNode
}) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    addEventListener('keydown', on)
    return () => removeEventListener('keydown', on)
  }, [onClose])
  return (
    <div className="fixed inset-0 bg-black/80 z-50 flex items-center justify-center p-0 sm:p-4"
      onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div role="dialog" aria-label={label} className={`bg-surface-container border-outline sm:border sm:rounded-xl rounded-none ${width} w-full h-[100dvh] sm:h-auto sm:max-h-[90vh] overflow-y-auto p-4 sm:p-6 flex flex-col gap-4 sm:gap-6 shadow-2xl`}>
        {children}
      </div>
    </div>
  )
}
