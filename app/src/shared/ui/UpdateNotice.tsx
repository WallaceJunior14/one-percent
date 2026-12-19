import { StyleSheet, Text, View } from 'react-native';

import { t } from '@/shared/i18n/pt-BR';
import { openUrlOrWarn } from '@/shared/lib/links';
import { Pill } from './Pill';
import { type Theme, useTheme } from './theme';

type Props = {
  /** Página de download do APK; sem ela só o texto aparece. */
  downloadUrl?: string;
  onOpenUrl?(url: string): void;
};

/** Aviso de que há conteúdo num formato que só uma versão nova do app lê, com o link para baixá-la. */
export function UpdateNotice({ downloadUrl, onOpenUrl = (url) => void openUrlOrWarn(url) }: Props) {
  const styles = makeStyles(useTheme());
  return (
    <View style={styles.box}>
      <Text style={styles.text}>{t.feed.updateSuggestion}</Text>
      {downloadUrl !== undefined && (
        <Pill label={t.feed.downloadUpdate} onPress={() => onOpenUrl(downloadUrl)} />
      )}
    </View>
  );
}

function makeStyles({ colors, spacing }: Theme) {
  return StyleSheet.create({
    box: {
      alignItems: 'center',
      gap: spacing(1),
      marginHorizontal: spacing(2),
      marginBottom: spacing(1),
      padding: spacing(1.5),
      borderRadius: 12,
      backgroundColor: colors.surface,
    },
    text: { color: colors.warning, fontSize: 14, textAlign: 'center' },
  });
}
