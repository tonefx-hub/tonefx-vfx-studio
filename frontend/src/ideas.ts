// prompt ideas, by slot (the first ones fit anywhere)
export const IDEAS: Record<string, string[]> = {
  PRE: ['Compressor de guitarra com ataque lento e knob de sustain', 'Boost limpo com ganho de até +20 dB e tone'],
  WAH: ['Auto-wah que segue a dinâmica da palheta, com knobs de sensibilidade e Q'],
  DST: ['Fuzz quente estilo anos 60 com knob de tone e bias', 'Overdrive transparente com Drive, Tone e Level, saturação suave'],
  AMP: ['Amp crunch britânico com Gain, Bass, Mid, Treble e Presence'],
  NR: ['Noise gate com threshold, ataque e release'],
  EQ: ['EQ de 3 bandas com mids semiparamétricos', 'Filtro passa-altas e passa-baixas com Q ajustável'],
  MOD: ['Chorus estéreo lento e macio com Rate, Depth e Mix', 'Phaser de 4 estágios com feedback', 'Tremolo com onda quadrada e knob de simetria'],
  DLY: ['Delay analógico escuro com modulação no feedback', 'Delay ping-pong sincronizado com o tempo do pedal, com trail'],
  RVB: ['Reverb de mola curto com Decay, Tone e Mix', 'Reverb com pré-delay e filtros no tail'],
}
export const GENERAL = ['Efeito de tremolo com forma de onda selecionável', 'Pitch shifter simples com Mix e Fine']

export function ideasFor(menu: string) {
  return [...(IDEAS[menu] ?? []), ...GENERAL].slice(0, 4)
}
