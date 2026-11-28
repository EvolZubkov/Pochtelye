import { vi } from 'vitest';
import type { AllSendsPage, SendDetail, SendItem, SendsApi } from '../api/sends';

export const sendItem = (over: Partial<SendItem> = {}): SendItem => ({
  id: 's1',
  kind: 'letter',
  subject: 'Приглашение',
  from: 'me@rt.ru',
  sendAt: '2030-01-10T10:00:00.000Z',
  status: 'scheduled',
  recipientCount: 2,
  sentCount: 0,
  sender: { id: 'u1', name: 'Анна' },
  canceled: null,
  isOwn: true,
  canEdit: true,
  canCancel: true,
  canRetry: false,
  ...over,
});

export const sendDetail = (over: Partial<SendDetail> = {}): SendDetail => ({
  ...sendItem(),
  canEditDetails: true,
  recipients: [
    { email: 'a@rt.ru', status: 'pending', error: null },
    { email: 'b@rt.ru', status: 'failed', error: 'Ящик получателя не найден' },
  ],
  ...over,
});

export const sendPage = (
  items: SendItem[] = [sendItem()],
  over: Partial<AllSendsPage> = {},
): AllSendsPage => ({
  items,
  total: items.length,
  counts: { queue: items.length, sent: 0, failed: 0, canceled: 0 },
  senders: [{ id: 'u1', name: 'Анна' }],
  ...over,
});

export function fakeSendsApi(page: AllSendsPage = sendPage(), detail: SendDetail = sendDetail()) {
  return {
    list: vi.fn<SendsApi['list']>().mockResolvedValue(page),
    listAll: vi.fn<SendsApi['listAll']>().mockResolvedValue(page),
    get: vi.fn<SendsApi['get']>().mockResolvedValue(detail),
    update: vi.fn<SendsApi['update']>().mockResolvedValue({}),
    cancel: vi.fn<SendsApi['cancel']>().mockResolvedValue({}),
    retry: vi.fn<SendsApi['retry']>().mockResolvedValue({}),
  };
}
