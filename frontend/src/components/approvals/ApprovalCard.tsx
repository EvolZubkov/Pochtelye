import {
  Banner,
  Button,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  Cluster,
  Stack,
  Tag,
} from '@universityrt/ui-kit';
import type { Approval, ApprovalBox } from '../../api/approvals';
import { formatDateTime } from '../../format';
import { t } from '../../i18n';

export type CardAction = 'preview' | 'open' | 'approve' | 'revision' | 'rejected' | 'withdraw';

interface ApprovalCardProps {
  item: Approval;
  box: ApprovalBox;
  onAction: (action: CardAction, item: Approval) => void;
  /** Открыть письмо сразу на месте замечания. */
  onPlace: (item: Approval, blockId: number) => void;
}

export function ApprovalCard({ item, box, onAction, onPlace }: ApprovalCardProps) {
  const incoming = box === 'incoming';
  const waiting = item.status === 'pending';
  // Согласующему чужое письмо открыто только пока запрос ждёт решения.
  const canOpen = !incoming || waiting;
  const canWithdraw = !incoming && (waiting || item.status === 'revision');
  const person = incoming ? item.requesterName : item.approverName;
  const label = incoming ? t.approvals.from : t.approvals.to;
  const button = (action: CardAction, text: string, variant?: 'secondary' | 'ghost') => (
    <Button size="s" variant={variant} onClick={() => onAction(action, item)}>
      {text}
    </Button>
  );

  return (
    <Card>
      <CardHeader
        title={item.templateName}
        subtitle={`${label}: ${person ?? t.common.none} · ${formatDateTime(item.createdAt)}`}
      />
      <CardBody>
        <Stack gap={2}>
          <Cluster gap={2}>
            <Tag>{t.approvals.status[item.status]}</Tag>
            {!incoming && !waiting && !item.seen && <Tag>{t.approvals.newAnswer}</Tag>}
          </Cluster>
          {item.message && <span>{item.message}</span>}
          {item.notes.map((note, index) => (
            <div key={index} className="approval-note-row">
              {canOpen && note.blockId !== null ? (
                <button
                  type="button"
                  className="approval-note-link"
                  title={t.approvals.goToPlace}
                  onClick={() => onPlace(item, note.blockId as number)}
                >
                  {note.block}
                </button>
              ) : (
                <strong>{note.block || t.approvals.wholeLetter}</strong>
              )}
              <span>{note.text}</span>
            </div>
          ))}
          {item.comment && <Banner tone="info" title={`${t.approvals.comment}: ${item.comment}`} />}
        </Stack>
      </CardBody>
      {canOpen && (
        <CardFooter>
          <Cluster gap={2}>
            {incoming ? (
              <>
                {button('preview', t.templates.preview, 'secondary')}
                {button('open', t.approvals.edit, 'secondary')}
                {button('approve', t.approvals.approve)}
                {button('revision', t.approvals.sendBack, 'secondary')}
                {button('rejected', t.approvals.reject, 'ghost')}
              </>
            ) : (
              <>
                {button(
                  'open',
                  item.status === 'revision' ? t.approvals.rework : t.templates.open,
                  item.status === 'revision' ? undefined : 'secondary',
                )}
                {canWithdraw && button('withdraw', t.approvals.withdraw, 'ghost')}
              </>
            )}
          </Cluster>
        </CardFooter>
      )}
    </Card>
  );
}
