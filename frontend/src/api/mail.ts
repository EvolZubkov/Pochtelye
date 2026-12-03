import { apiSend } from './client';

export interface ConnectionRequest {
  server: string;
  login: string;
  password: string;
  email: string;
}

/** Пароль уходит только на время проверки: сервер его не хранит. */
export const checkConnection = (body: ConnectionRequest): Promise<{ connected: boolean }> =>
  apiSend('POST', '/api/mail/check', body);

export interface RefreshResult {
  waiting: number;
  sent: number;
  canceled: number;
  skipped: number;
}

/** Сверяет свои отложенные письма с «Исходящими» в почте и обновляет их статусы. */
export const refreshScheduled = (connection: ConnectionRequest): Promise<RefreshResult> =>
  apiSend('POST', '/api/mail/refresh', { connection });

/** Убирает отложенное письмо из «Исходящих» и отменяет запись. */
export const cancelScheduled = (
  id: string,
  connection: ConnectionRequest,
): Promise<{ status: string }> =>
  apiSend('POST', `/api/mail/sends/${encodeURIComponent(id)}/cancel`, { connection });

/** Письмо из «Исходящих»: поля так, как они лежат в почте. */
export interface ScheduledLetter {
  id: string;
  subject: string;
  to: string[];
  cc: string[];
  bcc: string[];
  /** ISO-время отправки. */
  sendAt: string;
  waiting: boolean;
  /** Есть ли сохранённые блоки: без них текст изменить нельзя. */
  editable: boolean;
  mailbox: string;
}

export interface ScheduledChanges {
  subject: string;
  to: string[];
  cc: string[];
  bcc: string[];
  /** Местное время «ГГГГ-ММ-ДДTЧЧ:ММ» и пояс пользователя (часы к востоку от UTC). */
  sendAt: string;
  utcOffset: number;
}

const sendUrl = (id: string, action: string) => `/api/mail/sends/${encodeURIComponent(id)}/${action}`;

/** Письмо отправки в «Исходящих» (для формы изменения). */
export const scheduledLetter = (
  id: string,
  connection: ConnectionRequest,
): Promise<ScheduledLetter> => apiSend('POST', sendUrl(id, 'scheduled'), { connection });

/** Меняет тему, получателей и время отложенного письма. */
export const updateScheduledLetter = (
  id: string,
  connection: ConnectionRequest,
  changes: ScheduledChanges,
): Promise<unknown> => apiSend('POST', sendUrl(id, 'update'), { connection, ...changes });
