import { Banner, Modal, Skeleton, Table } from '@universityrt/ui-kit';
import type { Recipient, SendItem, SendsApi } from '../../api/sends';
import { useAsync } from '../../hooks/useAsync';
import { errorMessage, t } from '../../i18n';

interface RecipientsModalProps {
  job: SendItem;
  api: SendsApi;
  onClose: () => void;
}

export function RecipientsModal({ job, api, onClose }: RecipientsModalProps) {
  const detail = useAsync(() => api.get(job.id), [job.id]);
  const columns = [
    { key: 'email', header: t.sends.recipient.email, render: (r: Recipient) => r.email },
    {
      key: 'status',
      header: t.sends.recipient.status,
      render: (r: Recipient) => t.sends.recipient.statuses[r.status],
    },
    {
      key: 'error',
      header: t.sends.recipient.error,
      render: (r: Recipient) => r.error ?? t.common.none,
    },
  ];

  return (
    <Modal
      open
      size="l"
      title={job.subject}
      description={`${t.sends.from}: ${job.from}`}
      onClose={onClose}
    >
      {detail.status === 'loading' && <Skeleton aria-label={t.common.loading} />}
      {detail.status === 'error' && <Banner tone="error" title={errorMessage(detail.error)} />}
      {detail.status === 'ready' && (
        <Table columns={columns} rows={detail.data.recipients} rowKey={(r) => r.email} />
      )}
    </Modal>
  );
}
