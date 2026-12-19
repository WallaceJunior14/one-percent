import { t } from '@/shared/i18n/pt-BR';

const SHORT_ID_LENGTH = 8;

/** Texto da versão instalada; `updateId` é nulo quando nenhuma correção foi aplicada. */
export function versionLabel({
  version,
  updateId,
}: {
  version: string;
  updateId: string | null;
}): string {
  const base = t.appInfo.version(version);
  return updateId === null
    ? base
    : `${base} · ${t.appInfo.fix(updateId.slice(0, SHORT_ID_LENGTH))}`;
}
