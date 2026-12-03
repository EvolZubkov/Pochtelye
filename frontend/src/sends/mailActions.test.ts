import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { sendItem } from '../test/sends';
import type { EditorConnection, EditorMailHook } from './editorMail';
import { createMailActions } from './mailActions';
import type { MailApi } from './mailActions';

const CONNECTION: EditorConnection = {
  server: 'cas.rt.ru',
  login: 'pr\ivanov',
  password: 'S3cret',
  email: 'ivanov@rt.ru',
  fromAddresses: ['team@rt.ru'],
};
const SENT_TO_SERVER = {
  server: 'cas.rt.ru',
  login: 'pr\ivanov',
  password: 'S3cret',
  email: 'ivanov@rt.ru',
};

function setup(connection: EditorConnection | null = CONNECTION) {
  const hook: EditorMailHook = { connection: async () => connection };
  const api = {
    refresh: vi.fn<MailApi['refresh']>().mockResolvedValue({
      waiting: 1,
      sent: 0,
      canceled: 0,
      skipped: 0,
    }),
    cancel: vi.fn<MailApi['cancel']>().mockResolvedValue({ status: 'canceled' }),
    details: vi.fn<MailApi['details']>().mockResolvedValue({
      id: 'item-1',
      subject: 'Тема',
      to: [],
      cc: [],
      bcc: [],
      sendAt: '2030-01-01T00:00:00Z',
      waiting: true,
      editable: true,
      mailbox: 'ivanov@rt.ru',
    }),
    update: vi.fn<MailApi['update']>().mockResolvedValue({}),
  };
  const edit = vi.fn();
  return { api, edit, actions: createMailActions('u1', edit, hook, api) };
}

describe('mail actions', () => {
  it('refreshes with only the fields the server needs', async () => {
    const { api, actions } = setup();

    const result = await actions.refresh();

    expect(api.refresh).toHaveBeenCalledWith(SENT_TO_SERVER);
    expect(result.waiting).toBe(1);
  });

  it('cancels a letter through the mailbox', async () => {
    const { api, actions } = setup();

    await actions.cancel(sendItem({ id: 's9' }));

    expect(api.cancel).toHaveBeenCalledWith('s9', SENT_TO_SERVER);
  });

  it('asks to configure the connection instead of calling the server without a password', async () => {
    const { api, actions } = setup(null);

    await expect(actions.refresh()).rejects.toMatchObject({ code: 'mail_not_configured' });
    await expect(actions.cancel(sendItem())).rejects.toBeInstanceOf(ApiError);
    expect(api.refresh).not.toHaveBeenCalled();
    expect(api.cancel).not.toHaveBeenCalled();
  });

  it('reads the letter from the mailbox', async () => {
    const { api, actions } = setup();

    const letter = await actions.details(sendItem({ id: 's7' }));

    expect(api.details).toHaveBeenCalledWith('s7', SENT_TO_SERVER);
    expect(letter.subject).toBe('Тема');
  });

  it('updates the letter in the mailbox', async () => {
    const { api, actions } = setup();
    const changes = { subject: 'Новая', to: ['a@rt.ru'], cc: [], bcc: [], sendAt: '2030-01-01T10:00', utcOffset: 3 };

    await actions.update(sendItem({ id: 's7' }), changes);

    expect(api.update).toHaveBeenCalledWith('s7', SENT_TO_SERVER, changes);
  });

  it('hands the job to the editor opener', () => {
    const { edit, actions } = setup();
    const job = sendItem();

    actions.editText(job);

    expect(edit).toHaveBeenCalledWith(job);
  });
});
