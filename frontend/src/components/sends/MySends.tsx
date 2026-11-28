import { Banner, Stack, Tabs } from '@universityrt/ui-kit';
import { useState } from 'react';
import { sendsApi } from '../../api/sends';
import type { SendTab, SendsApi } from '../../api/sends';
import { useSendPage } from '../../hooks/useSendPage';
import { t } from '../../i18n';
import { tabItems } from '../../sends/view';
import { SendsList } from './SendsList';

/** Свои отправки видны всегда, в том числе рассылки: право проверяется при создании. */
export function MySends({ api = sendsApi }: { api?: SendsApi }) {
  const [tab, setTab] = useState<SendTab>('queue');
  const list = useSendPage(tab, (page) => api.list(tab, page));

  return (
    <Stack gap={4}>
      <Banner tone="warning" title={t.sends.noticeTitle}>
        {t.sends.noticeHint}
      </Banner>
      <Tabs
        items={tabItems(list.counts)}
        value={tab}
        onChange={setTab}
        hidePanel
        listAriaLabel={t.sends.tabsLabel}
      />
      <SendsList list={list} api={api} />
    </Stack>
  );
}
