import * as Application from 'expo-application';
import Constants from 'expo-constants';
import * as Updates from 'expo-updates';

import { catalogFrom } from '@/features/content/catalog';
import { createHttpContentApi } from '@/features/content/contentApi';
import { contentForCatalog, readCachedContent } from '@/features/content/resolveContent';
import type { DailyFeedDependencies } from '@/features/feed/DailyFeed';
import { resolveFeedSettings } from '@/features/feed/feedSettings';
import { createPreferencesRepository } from '@/features/onboarding/preferences';
import { createQuizRepository } from '@/features/quiz/quizRepository';
import { createSavedCardsRepository } from '@/features/saved/savedCards';
import { createSeenStoriesRepository } from '@/features/stories/seenStories';
import { expoNotificationScheduler } from '@/features/reminders/expoNotificationScheduler';
import { createReminderService } from '@/features/reminders/reminderScheduler';
import { createProgressRepository } from '@/features/streak/progress';
import { contentBaseUrlFrom, downloadUrlFrom } from '@/shared/config/buildConfig';
import { systemClock } from '@/shared/lib/dates';
import { asyncStorageStore } from '@/shared/lib/keyValueStore';

export const CONTENT_BASE_URL = contentBaseUrlFrom(Constants.expoConfig?.extra);

export const DOWNLOAD_URL = downloadUrlFrom(Constants.expoConfig?.extra);

/** Versão do APK instalado e, se houver, a correção aplicada por cima dela. */
export const appVersion = {
  version: Application.nativeApplicationVersion ?? Constants.expoConfig?.version ?? '',
  updateId: Updates.updateId ?? null,
};

const cachedContent = () => readCachedContent(asyncStorageStore, systemClock);

const contentApi = createHttpContentApi(CONTENT_BASE_URL);

/** Catálogo do último conteúdo baixado, do baixado agora no primeiro acesso ou o embutido. */
export const loadCatalog = async () =>
  catalogFrom(
    await contentForCatalog({ api: contentApi, cache: asyncStorageStore, clock: systemClock }),
  );

/** Dependências reais do app; os testes usam as versões de `src/test/fakes`. */
export const preferencesRepository = createPreferencesRepository(asyncStorageStore);
export const progressRepository = createProgressRepository(asyncStorageStore, systemClock);
export const savedCardsRepository = createSavedCardsRepository(asyncStorageStore, systemClock);
export const quizRepository = createQuizRepository(asyncStorageStore, systemClock);
export const seenStoriesRepository = createSeenStoriesRepository(asyncStorageStore, systemClock);
export const reminderService = createReminderService({
  store: asyncStorageStore,
  scheduler: expoNotificationScheduler,
  progress: progressRepository,
  clock: systemClock,
  feedSettings: async () => resolveFeedSettings((await cachedContent())?.settings),
});

export const appDependencies: DailyFeedDependencies = {
  api: contentApi,
  cache: asyncStorageStore,
  clock: systemClock,
  preferences: preferencesRepository,
  progress: progressRepository,
  saved: savedCardsRepository,
  quiz: quizRepository,
  seenStories: seenStoriesRepository,
  reminders: reminderService,
  downloadUrl: DOWNLOAD_URL,
};
