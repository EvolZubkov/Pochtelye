import { Banner, Stack, Tabs } from '@universityrt/ui-kit';
import { useEffect, useMemo, useRef, useState } from 'react';
import { sendsApi } from '../../api/sends';
import type { SendItem, SendTab, SendsApi } from '../../api/sends';
import { useSendPage } from '../../hooks/useSendPage';
import { errorMessage, t } from '../../i18n';
import { createMailActions } from '../../sends/mailActions';
import type { MailActions } from '../../sends/mailActions';
import { tabItems } from '../../sends/view';
import { SendsList } from './SendsList';

interface MySendsProps {
  api?: SendsApi;
  /** Чьи отложенные письма сверяются с почтой; без него действия через почту недоступны. */
  userId?: string;
  /** Открыть редактор, чтобы изменить текст отложенного письма. */
  onEditText?: (job: SendItem) => void;
  mail?: MailActions;
}

const isScheduledLetter = (job: SendItem) => job.kind === 'letter' && job.status === 'scheduled';

/** Свои отправки видны всегда, в том числе рассылки: право проверяется при создании. */
export function MySends({ api = sendsApi, userId, onEditText, mail: provided }: MySendsProps) {
  const [tab, setTab] = useState<SendTab>('queue');
  const [refreshError, setRefreshError] = useState<unknown>(null);
  const list = useSendPage(tab, (page) => api.list(tab, page));
  const mail = useMemo(
    () => provided ?? (userId ? createMailActions(userId, onEditText ?? (() => undefined)) : undefined),
    [provided, userId, onEditText],
  );
  const refreshed = useRef(false);

  // Один раз за визит: письма, ушедшие или убранные в почте, получают настоящий статус.
  const loaded = list.data;
  const reload = list.reload;
  useEffect(() => {
    if (refreshed.current || !mail || tab !== 'queue' || loaded === null) return;
    refreshed.current = true;
    if (!loaded.items.some(isScheduledLetter)) return;
    mail.refresh().then(reload, setRefreshError);
  }, [mail, tab, loaded, reload]);

  return (
    <Stack gap={4}>
      <Banner tone="info" title={t.sends.noticeTitle}>
        {t.sends.noticeHint}
      </Banner>
      {refreshError !== null && (
        <Banner tone="warning" title={t.sends.refreshFailed}>
          {errorMessage(refreshError)}
        </Banner>
      )}
      <Tabs
        items={tabItems(list.counts)}
        value={tab}
        onChange={setTab}
        hidePanel
        listAriaLabel={t.sends.tabsLabel}
      />
      <SendsList list={list} api={api} mail={mail} />
    </Stack>
  );
}
