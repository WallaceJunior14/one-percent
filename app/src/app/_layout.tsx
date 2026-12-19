import { DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import { useColorScheme } from 'react-native';
import { StatusBar } from 'expo-status-bar';

import { configureNotificationHandler } from '@/features/reminders/expoNotificationScheduler';
import { navigationThemeFor } from '@/shared/ui/navigationTheme';

configureNotificationHandler();

export default function RootLayout() {
  const scheme = useColorScheme() === 'dark' ? 'dark' : 'light';
  const own = navigationThemeFor(scheme);
  const theme = { ...DefaultTheme, ...own, colors: { ...DefaultTheme.colors, ...own.colors } };
  return (
    <ThemeProvider value={theme}>
      <Stack screenOptions={{ headerShown: false }} />
      <StatusBar style="auto" />
    </ThemeProvider>
  );
}
