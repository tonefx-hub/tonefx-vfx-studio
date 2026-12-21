// A imagem do pedal de um efeito (a "capa" da vitrine). O autor gera a imagem fora (ChatGPT, com o prompt daqui), anexa, e o navegador
// a reduz: no máximo COVER_MAX px de altura e de largura, WebP (a transparência é mantida), até COVER_MAX_BYTES. Sobe junto com o pacote como cover.webp
// (storage.rules confere o tipo e o tamanho de novo).
export const COVER_MAX = 250
export const COVER_MAX_BYTES = 100 * 1024
export const COVER_FILE = 'cover.webp'

const PEDAL: Record<string, string> = {
  PRE: 'booster/compressor', WAH: 'wah/filtro', DST: 'distorção/overdrive', AMP: 'pré-amplificador', NR: 'noise gate',
  EQ: 'equalizador', MOD: 'modulação (chorus/flanger/tremolo)', DLY: 'delay', RVB: 'reverb',
}
export const COLORS = ['verde-azulado (teal)', 'roxo', 'laranja', 'azul royal', 'vermelho', 'verde', 'amarelo', 'preto', 'prata', 'rosa'] as const

/** um texto para colar no ChatGPT (gerador de imagens): o pedal deste efeito, no estilo da vitrine */
export function coverPrompt(o: { name: string; slot: string; knobs: string[]; color: string }): string {
  const knobs = o.knobs.filter(k => k.trim()).slice(0, 4)
  const n = knobs.length
  const name = o.name.trim() || 'EFEITO'
  const kind = PEDAL[o.slot] ?? 'efeito'
  const knobText = n === 0 ? 'sem knobs, só o nome e o footswitch'
    : `${n} knob${n > 1 ? 's' : ''} redondo${n > 1 ? 's' : ''} de metal escovado, com os rótulos ${knobs.map(k => `"${k.toUpperCase()}"`).join(', ')} impressos em branco logo abaixo de cada um`
  return [
    `Crie a imagem de um pedal de efeito para guitarra, vista frontal de cima, na vertical (proporção 2:3).`,
    `Pedal de ${kind} chamado "${name.toUpperCase()}": caixa de metal retangular com cantos arredondados, acabamento ${o.color} metálico levemente texturizado, com brilho suave nas bordas.`,
    `O nome "${name.toUpperCase()}" aparece em letras brancas grandes e legíveis na metade de baixo, acima do footswitch. Não escreva mais nenhum texto além do nome e dos rótulos pedidos.`,
    `${knobText.charAt(0).toUpperCase()}${knobText.slice(1)}, na parte de cima.`,
    `Um LED pequeno aceso (laranja) e um footswitch cromado grande na parte de baixo; plugues de entrada e saída aparecendo discretamente nas laterais.`,
    `FUNDO TRANSPARENTE (canal alfa): sem cor de fundo, sem cenário, sem mesa, sem reflexo e sem sombra projetada fora do pedal; só o pedal recortado. O pedal fica centralizado, ocupando quase toda a altura, bem iluminado, estilo render de produto realista.`,
    `Entregue uma única imagem em PNG com fundo transparente, sem moldura.`,
  ].join('\n')
}

const load = (file: Blob) => new Promise<HTMLImageElement>((ok, no) => {
  const url = URL.createObjectURL(file), img = new Image()
  img.onload = () => { URL.revokeObjectURL(url); ok(img) }
  img.onerror = () => { URL.revokeObjectURL(url); no(new Error('não consegui abrir essa imagem (use PNG, JPG ou WebP)')) }
  img.src = url
})
const toBlob = (c: HTMLCanvasElement, q: number) => new Promise<Blob | null>(ok => c.toBlob(ok, 'image/webp', q))

/** reduz a imagem escolhida para caber em COVER_MAX x COVER_MAX (sem ampliar) e a devolve como WebP em data URL */
export async function shrinkCover(file: Blob): Promise<string> {
  const img = await load(file)
  const k = Math.min(1, COVER_MAX / img.naturalHeight, COVER_MAX / img.naturalWidth)
  const w = Math.max(1, Math.round(img.naturalWidth * k)), h = Math.max(1, Math.round(img.naturalHeight * k))
  const c = document.createElement('canvas')
  c.width = w; c.height = h
  const g = c.getContext('2d')
  if (!g) throw new Error('o navegador não conseguiu preparar a imagem')
  g.imageSmoothingQuality = 'high'
  g.drawImage(img, 0, 0, w, h)
  for (const q of [0.88, 0.8, 0.7, 0.55, 0.4]) {
    const b = await toBlob(c, q)
    if (!b || b.type !== 'image/webp') throw new Error('este navegador não gera WebP: use o Chrome ou o Edge')
    if (b.size <= COVER_MAX_BYTES) return await new Promise<string>((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = () => no(r.error); r.readAsDataURL(b) })
  }
  throw new Error(`a imagem ficou maior que ${COVER_MAX_BYTES / 1024} KB mesmo reduzida: use uma imagem mais simples`)
}

export const dataUrlBytes = (u: string) => Uint8Array.from(atob(u.slice(u.indexOf(',') + 1)), ch => ch.charCodeAt(0))
