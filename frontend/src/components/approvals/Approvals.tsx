import {
  Banner,
  Cluster,
  EmptyState,
  SegmentedControl,
  Skeleton,
  Stack,
} from '@universityrt/ui-kit';
import { useEffect, useState } from 'react';
import {
  decideApproval,
  fetchApprovalCounts,
  fetchApprovals,
  markApprovalsSeen,
  withdrawApproval,
} from '../../api/approvals';
import type { Approval, ApprovalBox, ApprovalStatus } from '../../api/approvals';
import type { TemplateSummary } from '../../api/templates';
import { useAsync, useReload } from '../../hooks/useAsync';
import { errorMessage, t } from '../../i18n';
import { ConfirmModal } from '../ConfirmModal';
import { TemplatePreviewModal } from '../TemplatePreviewModal';
import { ApprovalCard } from './ApprovalCard';
import type { CardAction } from './ApprovalCard';
import { VerdictModal } from './VerdictModal';

interface ApprovalsProps {
  /** Открыть письмо в редакторе с панелью замечаний, при желании на нужном блоке. */
  onOpen: (approvalId: string, blockId?: number) => void;
  /** После решения или просмотра пересчитать значок в меню. */
  onChanged: () => void;
}

type Dialog = { kind: 'preview' | 'revision' | 'rejected' | 'withdraw'; item: Approval } | null;

/** Отозванные запросы нигде не показываются. */
type Category = Exclude<ApprovalStatus, 'withdrawn'>;
const CATEGORIES: Category[] = ['pending', 'approved', 'revision', 'rejected'];

/** Письмо на согласовании — личный шаблон просящего. */
const asTemplate = (item: Approval): TemplateSummary => ({
  id: item.templateId,
  name: item.templateName,
  category: '',
  scope: 'personal',
  preview: null,
  audienceIds: [],
  ownerSub: '',
  createdAt: item.createdAt,
  updatedAt: item.createdAt,
});

export function Approvals({ onOpen, onChanged }: ApprovalsProps) {
  const [box, setBox] = useState<ApprovalBox>('incoming');
  const [category, setCategory] = useState<Category>('pending');
  const [version, reload] = useReload();
  const [countsVersion, recount] = useReload();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [failure, setFailure] = useState<unknown>(null);
  const list = useAsync(() => fetchApprovals(box), [box, version]);
  const counts = useAsync(fetchApprovalCounts, [version, countsVersion]);
  const found = counts.status === 'ready' ? counts.data : null;

  /** Сколько непрочитанного в категории; ноль не показываем. */
  const badge = (of: ApprovalBox, status: Category) => {
    if (!found) return undefined;
    if (status === 'pending') return of === 'incoming' ? found.incoming || undefined : undefined;
    return of === 'outgoing' ? found[status] || undefined : undefined;
  };

  // Зашли в категорию ответов — они прочитаны. Карточки уже загружены и помнят, что было новым.
  const unread = box === 'outgoing' && category !== 'pending' ? (found?.[category] ?? 0) : 0;
  const loaded = list.status === 'ready';
  useEffect(() => {
    if (!loaded || unread === 0 || category === 'pending') return;
    markApprovalsSeen(category)
      .then(() => {
        recount();
        onChanged();
      })
      .catch(setFailure);
    // onChanged и recount новые на каждой отрисовке: отмечаем один раз на непрочитанное.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [category, loaded, unread]);

  const decided = () => {
    setDialog(null);
    reload();
    onChanged();
  };

  const approve = async (item: Approval) => {
    setFailure(null);
    try {
      await decideApproval(item.id, 'approved', '');
      decided();
    } catch (error) {
      setFailure(error);
    }
  };

  const act = (action: CardAction, item: Approval) => {
    if (action === 'open') return onOpen(item.id);
    if (action === 'approve') return void approve(item);
    return setDialog({ kind: action, item });
  };

  const shown = list.status === 'ready' ? list.data.filter((a) => a.status === category) : [];
  const waitingAnswers = found?.outgoing || undefined;

  return (
    <Stack gap={4}>
      <Cluster gap={3}>
        <SegmentedControl<ApprovalBox>
          aria-label={t.nav.items.approvals}
          value={box}
          onChange={setBox}
          items={[
            { value: 'incoming', label: t.approvals.incoming, badge: found?.incoming || undefined },
            { value: 'outgoing', label: t.approvals.outgoing, badge: waitingAnswers },
          ]}
        />
        <SegmentedControl<Category>
          aria-label={t.approvals.categoriesLabel}
          value={category}
          onChange={setCategory}
          items={CATEGORIES.map((status) => ({
            value: status,
            label: t.approvals.categories[status],
            badge: badge(box, status),
          }))}
        />
      </Cluster>
      {failure !== null && <Banner tone="error" title={errorMessage(failure)} />}
      {list.status === 'loading' && <Skeleton aria-label={t.common.loading} />}
      {list.status === 'error' && <Banner tone="error" title={errorMessage(list.error)} />}
      {list.status === 'ready' && shown.length === 0 && <EmptyState title={t.approvals.empty} />}
      {shown.map((item) => (
        <ApprovalCard
          key={item.id}
          item={item}
          box={box}
          onAction={act}
          onPlace={(of, blockId) => onOpen(of.id, blockId)}
        />
      ))}
      {dialog?.kind === 'preview' && (
        <TemplatePreviewModal
          template={asTemplate(dialog.item)}
          onClose={() => setDialog(null)}
          onOpen={() => onOpen(dialog.item.id)}
        />
      )}
      {dialog?.kind === 'withdraw' && (
        <ConfirmModal
          title={t.approvals.withdrawTitle}
          text={t.approvals.withdrawText}
          confirmLabel={t.approvals.withdraw}
          onConfirm={async () => {
            await withdrawApproval(dialog.item.id);
            decided();
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {(dialog?.kind === 'revision' || dialog?.kind === 'rejected') && (
        <VerdictModal
          title={dialog.kind === 'revision' ? t.approvals.sendBackTitle : t.approvals.rejectTitle}
          confirmLabel={dialog.kind === 'revision' ? t.approvals.sendBack : t.approvals.reject}
          destructive={dialog.kind === 'rejected'}
          hasNotes={dialog.item.notes.length > 0}
          onClose={() => setDialog(null)}
          onConfirm={async (comment) => {
            await decideApproval(dialog.item.id, dialog.kind as 'revision' | 'rejected', comment);
            decided();
          }}
        />
      )}
    </Stack>
  );
}
