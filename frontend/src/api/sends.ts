/** Записи об отправках. Что разрешено, решает сервер: он присылает флаги can*. */
import { apiGet, apiGetWithMeta, apiSend, query } from './client';

export type SendTab = 'queue' | 'sent' | 'failed' | 'canceled';
export type SendStatus = 'scheduled' | 'sending' | 'sent' | 'failed' | 'canceled';
export type RecipientStatus = 'pending' | 'sending' | 'sent' | 'failed' | 'canceled';
export type SendKind = 'letter' | 'meeting' | 'bulk';
export type TabCounts = Record<SendTab, number>;

export interface Person {
  id: string;
  name: string | null;
}

export interface SendItem {
  id: string;
  kind: SendKind;
  subject: string;
  from: string;
  /** ISO-время начала отправки. */
  sendAt: string;
  status: SendStatus;
  recipientCount: number;
  sentCount: number;
  sender: Person;
  canceled: { by: Person; at: string } | null;
  isOwn: boolean;
  canEdit: boolean;
  canCancel: boolean;
  canRetry: boolean;
}

export interface Recipient {
  email: string;
  status: RecipientStatus;
  error: string | null;
}

export interface SendDetail extends SendItem {
  canEditDetails: boolean;
  recipients: Recipient[];
}

export interface SendChanges {
  subject?: string;
  sendAt?: string;
  /** Новый список ещё не получивших письмо. */
  recipients?: string[];
}

export interface SendFilter {
  senderId: string;
  /** ISO-границы времени отправки: [dateFrom, dateTo). */
  dateFrom?: string;
  dateTo?: string;
  query: string;
}

export interface SendPage {
  items: SendItem[];
  total: number;
  counts: TabCounts;
}

export interface AllSendsPage extends SendPage {
  senders: Person[];
}

export interface SendsApi {
  list: (tab: SendTab, page: number) => Promise<SendPage>;
  /** Отправки всех пользователей: только для администратора. */
  listAll: (tab: SendTab, page: number, filter: SendFilter) => Promise<AllSendsPage>;
  get: (id: string) => Promise<SendDetail>;
  update: (id: string, changes: SendChanges) => Promise<unknown>;
  cancel: (id: string) => Promise<unknown>;
  retry: (id: string) => Promise<unknown>;
}

export const SEND_PAGE_SIZE = 50;

interface ListMeta {
  total: number;
  counts: TabCounts;
  senders?: Person[];
}

async function fetchList(path: string): Promise<AllSendsPage> {
  const { data, meta } = await apiGetWithMeta<SendItem[]>(path);
  const { total, counts, senders = [] } = meta as unknown as ListMeta;
  return { items: data, total, counts, senders };
}

const url = (id: string, action = '') => `/api/sends/${encodeURIComponent(id)}${action}`;

export const sendsApi: SendsApi = {
  list: (tab, page) => fetchList(`/api/sends${query({ tab, page, limit: SEND_PAGE_SIZE })}`),
  listAll: (tab, page, filter) =>
    fetchList(`/api/admin/sends${query({ tab, page, limit: SEND_PAGE_SIZE, ...filter })}`),
  get: (id) => apiGet<SendDetail>(url(id)),
  update: (id, changes) => apiSend('PATCH', url(id), changes),
  cancel: (id) => apiSend('POST', url(id, '/cancel')),
  retry: (id) => apiSend('POST', url(id, '/retry')),
};
