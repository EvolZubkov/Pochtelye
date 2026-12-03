import { Banner, Button, Input, Modal, Skeleton, Stack, Textarea } from '@universityrt/ui-kit';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { ApiError } from '../../api/client';
import type { SendDetail, SendItem, SendsApi } from '../../api/sends';
import { fromLocalInput, toLocalInput } from '../../format';
import { useAsync } from '../../hooks/useAsync';
import { errorMessage, t } from '../../i18n';
import { isEmail, parseRecipients } from '../../sends/recipients';

interface SendEditModalProps {
  job: SendItem;
  api: SendsApi;
  onSaved: () => void;
  onClose: () => void;
}

export function SendEditModal({ job, api, onSaved, onClose }: SendEditModalProps) {
  const detail = useAsync(() => api.get(job.id), [job.id]);

  return (
    <Modal open size="m" title={t.sends.form.title} onClose={onClose}>
      {detail.status === 'loading' && <Skeleton aria-label={t.common.loading} />}
      {detail.status === 'error' && <Banner tone="error" title={errorMessage(detail.error)} />}
      {detail.status === 'ready' && (
        <EditForm job={detail.data} api={api} onSaved={onSaved} onClose={onClose} />
      )}
    </Modal>
  );
}

function EditForm({ job, api, onSaved, onClose }: SendEditModalProps & { job: SendDetail }) {
  const labels = t.sends.form;
  const editable = job.canEditDetails;
  const [subject, setSubject] = useState(job.subject);
  const [time, setTime] = useState(() => toLocalInput(job.sendAt));
  const [recipients, setRecipients] = useState(() =>
    job.recipients
      .filter((r) => r.status === 'pending')
      .map((r) => r.email)
      .join('\n'),
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const changes = () => {
    const emails = parseRecipients(recipients);
    if (!emails.every(isEmail)) throw new ApiError('bad_email', 'bad_email', 400);
    // Неизменённое время не отправляем: в поле ввода нет секунд.
    const timeChanged = time !== toLocalInput(job.sendAt);
    if (editable && timeChanged && !time) {
      throw new ApiError('time_in_past', 'time_in_past', 400);
    }
    return {
      recipients: emails,
      ...(editable ? { subject } : {}),
      ...(editable && timeChanged ? { sendAt: fromLocalInput(time) } : {}),
    };
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await api.update(job.id, changes());
      onSaved();
    } catch (failure) {
      setError(failure);
      setPending(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <Stack gap={4}>
        {!editable && <Banner tone="info" title={labels.startedHint} />}
        <Input
          label={labels.subject}
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
          disabled={!editable}
          fullWidth
        />
        <Input
          type="datetime-local"
          label={labels.sendAt}
          value={time}
          onChange={(event) => setTime(event.target.value)}
          disabled={!editable}
          fullWidth
        />
        <Textarea
          label={labels.recipients}
          hint={labels.recipientsHint}
          value={recipients}
          onChange={(event) => setRecipients(event.target.value)}
          rows={6}
          fullWidth
        />
        {error !== null && <Banner tone="error" title={errorMessage(error)} />}
        <Button type="submit" loading={pending}>
          {t.common.save}
        </Button>
        <Button type="button" variant="secondary" onClick={onClose} disabled={pending}>
          {t.common.cancel}
        </Button>
      </Stack>
    </form>
  );
}
