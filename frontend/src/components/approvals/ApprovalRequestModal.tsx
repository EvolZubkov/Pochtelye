import { Banner, Button, Input, Modal, Select, Stack } from '@universityrt/ui-kit';
import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { fetchApprovers, requestApproval } from '../../api/approvals';
import type { ApprovalDraft } from '../../api/approvals';
import { useAsync } from '../../hooks/useAsync';
import { errorMessage, t } from '../../i18n';

const NAME_MAX = 200;
const MESSAGE_MAX = 2000;

interface ApprovalRequestModalProps {
  /** Письмо из редактора, которое отдают на согласование. */
  draft: ApprovalDraft;
  onClose: () => void;
  onSent: () => void;
}

export function ApprovalRequestModal({ draft, onClose, onSent }: ApprovalRequestModalProps) {
  const approvers = useAsync(fetchApprovers, []);
  const [approverId, setApproverId] = useState('');
  const [name, setName] = useState(draft.name.slice(0, NAME_MAX));
  const [message, setMessage] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const formId = useId();
  const found = approvers.status === 'ready' ? approvers.data : [];

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await requestApproval(approverId, message.trim(), { ...draft, name: name.trim() });
      onSent();
    } catch (failure) {
      setError(failure);
      setPending(false);
    }
  };

  return (
    <Modal
      open
      title={t.approvals.requestTitle}
      description={t.approvals.requestHint}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={pending}>
            {t.common.cancel}
          </Button>
          <Button
            type="submit"
            form={formId}
            loading={pending}
            disabled={!approverId || name.trim() === ''}
          >
            {t.approvals.send}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit}>
        <Stack gap={3}>
          <Input
            label={t.templates.name}
            value={name}
            maxLength={NAME_MAX}
            onChange={(event) => setName(event.target.value)}
            required
            fullWidth
          />
          <Select
            label={t.approvals.approver}
            value={approverId}
            onChange={setApproverId}
            options={found.map((a) => ({ value: a.id, label: a.name ?? t.common.none }))}
            fullWidth
          />
          {approvers.status === 'ready' && found.length === 0 && (
            <Banner tone="warning" title={t.approvals.noApprovers} />
          )}
          <Input
            label={t.approvals.message}
            value={message}
            maxLength={MESSAGE_MAX}
            onChange={(event) => setMessage(event.target.value)}
            fullWidth
          />
          {approvers.status === 'error' && (
            <Banner tone="error" title={errorMessage(approvers.error)} />
          )}
          {error !== null && <Banner tone="error" title={errorMessage(error)} />}
        </Stack>
      </form>
    </Modal>
  );
}
