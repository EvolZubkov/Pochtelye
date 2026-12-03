import { apiGet, apiSend } from './client';
import type { Role } from './me';

export interface DevState {
  roles: Role[];
  /** Роль тестового пользователя, под которым идёт вход; null: сам разработчик. */
  asRole: Role | null;
}

/** Только при ENV=dev: в проде этих адресов нет, и запрос завершается ошибкой. */
export const fetchDevState = (): Promise<DevState> => apiGet<DevState>('/api/dev/state');

export const loginAs = (role: Role | null): Promise<{ asRole: Role | null }> =>
  apiSend('POST', '/api/dev/as', { role });
