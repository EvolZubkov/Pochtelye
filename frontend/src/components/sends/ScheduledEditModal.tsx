import { Banner, Button, Input, Modal, Skeleton, Stack, Textarea } from '@universityrt/ui-kit';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { ApiError } from '../../api/client';
import type { ScheduledLetter } from '../../api/mail';
import type { SendItem } from '../../api/sends';
import { toLocalInput } from '../../format';
import { useAsync } from '../../hooks/useAsync';
import { errorMessage, t } from '../../i18n';
import type { MailActions } from '../../sends/mailActions';
import { isEmail, parseRecipients } from '../../sends/recipients';

interface ScheduledEditModalProps {
  job: SendItem;
  mail: MailActions;
  onSaved: () => void;
  onClose: () => void;
}

/** Изменение отложенного письма прямо в почте автора: тема, получатели, время и текст. */
export function ScheduledEditModal({ job, mail, onSaved, onClose }: ScheduledEditModalProps) {
  const letter = useAsync(() => mail.details(job), [job.id]);

  return (
    <Modal open size="m" title={t.sends.scheduled.title} onClose={onClose}>
      {letter.status === 'loading' && <Skeleton aria-label={t.common.loading} />}
      {letter.status === 'error' && <Banner tone="error" title={errorMessage(letter.error)} />}
      {letter.status === 'ready' && (
        <Form job={job} letter={letter.data} mail={mail} onSaved={onSaved} onClose={onClose} />
      )}
    </Modal>
  );
}

const lines = (list: string[]) => list.join('\n');

function Form({
  job,
  letter,
  mail,
  onSaved,
  onClose,
}: ScheduledEditModalProps & { letter: ScheduledLetter }) {
  const labels = t.sends.scheduled;
  const [subject, setSubject] = useState(letter.subject);
  const [to, setTo] = useState(lines(letter.to));
  const [cc, setCc] = useState(lines(letter.cc));
  const [bcc, setBcc] = useState(lines(letter.bcc));
  const [time, setTime] = useState(() => toLocalInput(letter.sendAt));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const changes = () => {
    const [toList, ccList, bccList] = [to, cc, bcc].map(parseRecipients);
    if (![...toList, ...ccList, ...bccList].every(isEmail)) {
      throw new ApiError('bad_email', 'bad_email', 400);
    }
    if (!time) throw new ApiError('time_in_past', 'time_in_past', 400);
    return {
      subject,
      to: toList,
      cc: ccList,
      bcc: bccList,
      sendAt: time,
      utcOffset: -new Date(time).getTimezoneOffset() / 60,
    };
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await mail.update(job, changes());
      onSaved();
    } catch (failure) {
      setError(failure);
      setPending(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <Stack gap={4}>
        {!letter.waiting && <Banner tone="warning" title={labels.notWaiting} />}
        <Input
          label={labels.subject}
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
          fullWidth
        />
        <Input
          type="datetime-local"
          label={labels.sendAt}
          value={time}
          onChange={(event) => setTime(event.target.value)}
          fullWidth
        />
        <Textarea
          label={labels.to}
          hint={labels.recipientsHint}
          value={to}
          onChange={(event) => setTo(event.target.value)}
          rows={3}
          fullWidth
        />
        <Textarea label={labels.cc} value={cc} onChange={(event) => setCc(event.target.value)} rows={2} fullWidth />
        <Textarea label={labels.bcc} value={bcc} onChange={(event) => setBcc(event.target.value)} rows={2} fullWidth />
        {error !== null && <Banner tone="error" title={errorMessage(error)} />}
        <Button type="submit" loading={pending}>
          {t.common.save}
        </Button>
        {letter.editable ? (
          <Button type="button" variant="secondary" onClick={() => mail.editText(job)} disabled={pending}>
            {labels.editText}
          </Button>
        ) : (
          <Banner tone="info" title={labels.textUnavailable} />
        )}
        <Button type="button" variant="secondary" onClick={onClose} disabled={pending}>
          {t.common.cancel}
        </Button>
      </Stack>
    </form>
  );
}
