import { apiGet, apiSend } from './client';

export type Role = 'superuser' | 'admin' | 'editor' | 'user';

const RANK: Record<Role, number> = { user: 1, editor: 2, admin: 3, superuser: 4 };

/** Режим конструктора и создание общих шаблонов: редактор и выше. */
export const canBuild = (role: Role): boolean => role !== 'user';

/** Управляет людьми, аудиториями и группами; настоящее право проверяет API. */
export const isManager = (role: Role): boolean => role === 'admin' || role === 'superuser';

/** Роли, которые actor вправе назначать: суперпользователь любые, остальные только ниже своей. */
export function assignableRoles(actor: Role): Role[] {
  const all = Object.keys(RANK) as Role[];
  const allowed = actor === 'superuser' ? all : all.filter((role) => RANK[role] < RANK[actor]);
  return allowed.sort((a, b) => RANK[a] - RANK[b]);
}

/** Кем actor вправе управлять: суперпользователь всеми, остальные нижестоящими (и собой). */
export const canManageRole = (actor: Role, target: Role): boolean =>
  actor === 'superuser' || RANK[target] < RANK[actor];

export interface Me {
  id: string;
  sub: string | null;
  role: Role;
  displayName: string | null;
  email: string | null;
  audienceId: string | null;
}

export const fetchMe = (): Promise<Me> => apiGet<Me>('/api/me');

export const activate = (code: string): Promise<Me> => apiSend<Me>('POST', '/api/me/activate', { code });
