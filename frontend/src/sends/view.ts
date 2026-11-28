import type { Person, SendTab, TabCounts } from '../api/sends';
import { t } from '../i18n';

const TABS: SendTab[] = ['queue', 'sent', 'failed', 'canceled'];

/** Вкладки состояний; счётчики появляются после первой загрузки. */
export const tabItems = (counts: TabCounts | null) =>
  TABS.map((id) => ({
    id,
    label: counts ? `${t.sends.tabs[id]} (${counts[id]})` : t.sends.tabs[id],
  }));

/** Имя человека; у кого нет ни имени, ни почты, различаем по началу id. */
export const personName = ({ id, name }: Person): string =>
  name ?? `${t.sends.noName} (${id.slice(0, 8)})`;
