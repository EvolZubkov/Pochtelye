import { Banner, EmptyState, Pagination, Skeleton, Stack } from '@universityrt/ui-kit';
import { useState } from 'react';
import { SEND_PAGE_SIZE } from '../../api/sends';
import type { SendItem, SendPage, SendsApi } from '../../api/sends';
import { totalPages } from '../../format';
import type { SendPageState } from '../../hooks/useSendPage';
import type { MailActions } from '../../sends/mailActions';
import { errorMessage, t } from '../../i18n';
import { ConfirmModal } from '../ConfirmModal';
import { RecipientsModal } from './RecipientsModal';
import { ScheduledEditModal } from './ScheduledEditModal';
import { SendEditModal } from './SendEditModal';
import { SendsTable } from './SendsTable';
import type { SendAction } from './SendsTable';

interface SendsListProps {
  list: SendPageState<SendPage>;
  api: SendsApi;
  showSender?: boolean;
  /** Действия через почту автора: отложенные письма живут в его «Исходящих». */
  mail?: MailActions;
}

type Dialog = { action: Exclude<SendAction, 'retry'>; job: SendItem } | null;

/** Таблица отправок вместе с окнами и действиями над ними. */
export function SendsList({ list, api, showSender, mail }: SendsListProps) {
  const [dialog, setDialog] = useState<Dialog>(null);
  const [failure, setFailure] = useState<unknown>(null);

  const close = () => setDialog(null);
  const done = () => {
    close();
    list.reload();
  };
  const viaMail = ({ kind, status, isOwn }: SendItem) =>
    mail !== undefined && isOwn && kind === 'letter' && status === 'scheduled';
  const onAction = async (action: SendAction, job: SendItem) => {
    setFailure(null);
    if (action !== 'retry') return setDialog({ action, job });
    try {
      await api.retry(job.id);
      list.reload();
    } catch (error) {
      setFailure(error);
    }
  };

  const rows = () => {
    if (list.error !== null) return <Banner tone="error" title={errorMessage(list.error)} />;
    if (list.data === null) return <Skeleton aria-label={t.common.loading} />;
    if (list.data.items.length === 0) return <EmptyState title={t.sends.empty} />;
    return (
      <>
        <SendsTable jobs={list.data.items} showSender={showSender} onAction={onAction} />
        {list.data.total > SEND_PAGE_SIZE && (
          <Pagination
            page={list.page}
            totalPages={totalPages(list.data.total, SEND_PAGE_SIZE)}
            onChange={list.setPage}
          />
        )}
      </>
    );
  };

  return (
    <Stack gap={4}>
      {failure !== null && <Banner tone="error" title={errorMessage(failure)} />}
      {rows()}
      {dialog?.action === 'recipients' && (
        <RecipientsModal job={dialog.job} api={api} onClose={close} />
      )}
      {dialog?.action === 'edit' &&
        (mail && viaMail(dialog.job) ? (
          <ScheduledEditModal job={dialog.job} mail={mail} onSaved={done} onClose={close} />
        ) : (
          <SendEditModal job={dialog.job} api={api} onSaved={done} onClose={close} />
        ))}
      {dialog?.action === 'cancel' && (
        <ConfirmModal
          title={t.sends.cancelTitle}
          text={t.sends.cancelText}
          confirmLabel={t.sends.cancelConfirm}
          onConfirm={async () => {
            await (mail && viaMail(dialog.job) ? mail.cancel(dialog.job) : api.cancel(dialog.job.id));
            done();
          }}
          onClose={close}
        />
      )}
    </Stack>
  );
}
