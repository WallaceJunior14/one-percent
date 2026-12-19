import { palettes } from './theme';

/** Cores da navegação iguais às do app, para a abertura não piscar em branco no tema escuro. */
export function navigationThemeFor(scheme: 'light' | 'dark') {
  const colors = palettes[scheme];
  return {
    dark: scheme === 'dark',
    colors: {
      background: colors.background,
      card: colors.surface,
      text: colors.text,
      border: colors.border,
      primary: colors.primary,
    },
  };
}
