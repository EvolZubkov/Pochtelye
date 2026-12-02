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
