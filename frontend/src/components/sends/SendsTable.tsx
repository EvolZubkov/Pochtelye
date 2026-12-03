import { Button, Cluster, Table, Tag } from '@universityrt/ui-kit';
import type { SendItem } from '../../api/sends';
import { formatDateTime } from '../../format';
import { t } from '../../i18n';
import { personName } from '../../sends/view';

export type SendAction = 'recipients' | 'edit' | 'cancel' | 'retry';

interface SendsTableProps {
  jobs: SendItem[];
  showSender?: boolean;
  onAction: (action: SendAction, job: SendItem) => void;
}

const ACTIONS: { action: SendAction; allowed: (job: SendItem) => boolean }[] = [
  { action: 'recipients', allowed: () => true },
  { action: 'edit', allowed: (job) => job.canEdit },
  { action: 'retry', allowed: (job) => job.canRetry },
  { action: 'cancel', allowed: (job) => job.canCancel },
];

const canceledText = ({ canceled }: SendItem) =>
  canceled ? `${personName(canceled.by)}, ${formatDateTime(canceled.at)}` : t.common.none;

export function SendsTable({ jobs, showSender, onAction }: SendsTableProps) {
  const columns = [
    { key: 'subject', header: t.sends.columns.subject, render: (j: SendItem) => j.subject },
    ...(showSender
      ? [
          {
            key: 'sender',
            header: t.sends.columns.author,
            render: (j: SendItem) => personName(j.sender),
          },
        ]
      : []),
    { key: 'kind', header: t.sends.columns.kind, render: (j: SendItem) => t.sends.kinds[j.kind] },
    {
      key: 'sendAt',
      header: t.sends.columns.sendAt,
      render: (j: SendItem) => formatDateTime(j.sendAt),
    },
    {
      key: 'recipients',
      header: t.sends.columns.progress,
      render: (j: SendItem) => `${j.sentCount} ${t.sends.of} ${j.recipientCount}`,
    },
    {
      key: 'status',
      header: t.sends.columns.status,
      render: (j: SendItem) => <Tag>{t.sends.statuses[j.status]}</Tag>,
    },
    // Колонка нужна, только когда среди строк есть отменённые.
    ...(jobs.some((job) => job.canceled)
      ? [{ key: 'canceled', header: t.sends.columns.canceled, render: canceledText }]
      : []),
    {
      key: 'actions',
      header: t.sends.columns.actions,
      render: (j: SendItem) => (
        <Cluster gap={2}>
          {ACTIONS.filter(({ allowed }) => allowed(j)).map(({ action }) => (
            <Button key={action} size="s" variant="secondary" onClick={() => onAction(action, j)}>
              {t.sends.actions[action]}
            </Button>
          ))}
        </Cluster>
      ),
    },
  ];

  return <Table columns={columns} rows={jobs} rowKey={(job) => job.id} />;
}
