import { Banner, Button, Input, Modal, Stack } from '@universityrt/ui-kit';
import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { errorMessage, t } from '../../i18n';

const COMMENT_MAX = 2000;

interface VerdictModalProps {
  title: string;
  confirmLabel: string;
  destructive?: boolean;
  /** Замечания к местам уже есть: общий комментарий тогда необязателен. */
  hasNotes: boolean;
  onConfirm: (comment: string) => Promise<void>;
  onClose: () => void;
}

/** Решение «вернуть» или «отклонить»: человеку должно быть понятно, что поправить. */
export function VerdictModal(props: VerdictModalProps) {
  const { title, confirmLabel, destructive, hasNotes, onConfirm, onClose } = props;
  const [comment, setComment] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const formId = useId();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await onConfirm(comment.trim());
    } catch (failure) {
      setError(failure);
      setPending(false);
    }
  };

  return (
    <Modal
      open
      size="s"
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={pending}>
            {t.common.cancel}
          </Button>
          <Button
            type="submit"
            form={formId}
            variant={destructive ? 'destructive' : 'primary'}
            loading={pending}
            disabled={!hasNotes && comment.trim() === ''}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit}>
        <Stack gap={3}>
          <Input
            label={t.approvals.comment}
            value={comment}
            maxLength={COMMENT_MAX}
            onChange={(event) => setComment(event.target.value)}
            fullWidth
          />
          {error !== null && <Banner tone="error" title={errorMessage(error)} />}
        </Stack>
      </form>
    </Modal>
  );
}
