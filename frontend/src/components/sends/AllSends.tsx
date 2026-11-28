import { Banner, Stack, Tabs } from '@universityrt/ui-kit';
import { useState } from 'react';
import { sendsApi } from '../../api/sends';
import type { SendTab, SendsApi } from '../../api/sends';
import { endOfDayIso, startOfDayIso } from '../../format';
import { useDebounced } from '../../hooks/useDebounced';
import { useSendPage } from '../../hooks/useSendPage';
import { t } from '../../i18n';
import { tabItems } from '../../sends/view';
import { SendLogPanel } from '../admin/SendLogPanel';
import { AllSendsFilters, NO_FILTER } from './AllSendsFilters';
import { SendsList } from './SendsList';

const SEARCH_DELAY_MS = 300;

/** Записи об отправках всех пользователей и прежний журнал отправок. */
export function AllSends({ api = sendsApi }: { api?: SendsApi }) {
  const [tab, setTab] = useState<SendTab | 'log'>('queue');
  const [filter, setFilter] = useState(NO_FILTER);
  const search = useDebounced(filter.query, SEARCH_DELAY_MS);

  const listTab: SendTab = tab === 'log' ? 'queue' : tab;
  const request = {
    senderId: filter.senderId,
    dateFrom: startOfDayIso(filter.from),
    dateTo: endOfDayIso(filter.to),
    query: search,
  };
  const list = useSendPage(JSON.stringify([listTab, request]), (page) =>
    api.listAll(listTab, page, request),
  );

  return (
    <Stack gap={4}>
      <Tabs
        items={[...tabItems(list.counts), { id: 'log' as const, label: t.sends.logTab }]}
        value={tab}
        onChange={setTab}
        hidePanel
        listAriaLabel={t.sends.tabsLabel}
      />
      {tab === 'log' ? (
        <SendLogPanel />
      ) : (
        <>
          <Banner tone="warning" title={t.sends.noticeTitle}>
            {t.sends.noticeHint}
          </Banner>
          <AllSendsFilters
            value={filter}
            senders={list.latest?.senders ?? []}
            onChange={setFilter}
          />
          <SendsList list={list} api={api} showSender />
        </>
      )}
    </Stack>
  );
}
