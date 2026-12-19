import forms from '@tailwindcss/forms'

// Tokens copiados 1:1 do projeto "Custom-FX Studio" no Stitch (tela "Marketplace de Efeitos").
// O Tailwind só varre ui/, cloud/, marketplace/, studio/, editor/, vfx/ e o Player: o resto do app continua com o index.css de sempre, e o
// preflight fica desligado (o reset equivalente vive em src/ui/ui.css, escopado em .mk).
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./src/ui/**/*.{ts,tsx}', './src/cloud/**/*.{ts,tsx}', './src/marketplace/**/*.{ts,tsx}', './src/studio/**/*.{ts,tsx}', './src/editor/**/*.{ts,tsx}', './src/vfx/**/*.{ts,tsx}', './src/components/Player.tsx'],
  corePlugins: { preflight: false },
  plugins: [forms({ strategy: 'class' })],
  theme: {
    extend: {
      colors: {
        primary: '#3B82F6', 'on-primary': '#FFFFFF',
        secondary: '#60A5FA', 'on-secondary': '#0B0F17',
        tertiary: '#8B5CF6', 'on-tertiary': '#0F0F0F',
        surface: '#0B0F17', 'on-surface': '#F3F4F6',
        'surface-container': '#111827', 'on-surface-container': '#E5E7EB',
        'surface-container-high': '#1F2937', 'on-surface-container-high': '#F9FAFB',
        'surface-container-low': '#070A0F', 'on-surface-container-low': '#9CA3AF',
        outline: '#374151', 'outline-variant': '#1F2937',
        success: '#10B981', 'on-success': '#393939',
        warning: '#F59E0B', 'on-warning': '#0B0F17',
        error: '#EF4444', 'on-error': '#1C1C1C',
        'dsp-blue': '#38BDF8', 'dsp-orange': '#FB923C',
      },
      borderRadius: { sm: '4px', DEFAULT: '6px', md: '8px', lg: '12px', full: '9999px' },
      spacing: {
        'gutter-xs': '4px', 'gutter-sm': '8px', 'gutter-md': '12px', 'gutter-lg': '16px',
        'gutter-xl': '24px', section: '32px', 'page-margin': '20px',
      },
      fontFamily: {
        display: ['"Inter"', 'sans-serif'], headline: ['"Inter"', 'sans-serif'],
        body: ['"Inter"', 'sans-serif'], label: ['"Inter"', 'sans-serif'],
        code: ['"JetBrains Mono"', 'monospace'],
      },
      fontSize: {
        'display-lg': ['36px', { lineHeight: '44px', letterSpacing: '-0.02em', fontWeight: '700' }],
        'display-lg-mobile': ['28px', { lineHeight: '36px', letterSpacing: '-0.01em', fontWeight: '700' }],
        'headline-lg': ['24px', { lineHeight: '32px', letterSpacing: '-0.01em', fontWeight: '600' }],
        'headline-md': ['20px', { lineHeight: '28px', fontWeight: '600' }],
        'headline-sm': ['16px', { lineHeight: '24px', fontWeight: '600' }],
        'body-lg': ['16px', { lineHeight: '24px', fontWeight: '400' }],
        'body-md': ['14px', { lineHeight: '20px', fontWeight: '400' }],
        'body-sm': ['12px', { lineHeight: '16px', fontWeight: '400' }],
        'label-lg': ['14px', { lineHeight: '20px', fontWeight: '500' }],
        'label-md': ['12px', { lineHeight: '16px', fontWeight: '500' }],
        'label-sm': ['11px', { lineHeight: '14px', fontWeight: '500' }],
        'code-md': ['13px', { lineHeight: '20px', fontWeight: '400' }],
        'code-sm': ['11px', { lineHeight: '16px', fontWeight: '400' }],
      },
    },
  },
}
