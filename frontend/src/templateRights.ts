import type { Me } from './api/me';
import type { TemplateSummary } from './api/templates';

export type TemplateUser = Pick<Me, 'role' | 'sub'>;

/** Копию сохраняет тот, кто вправе создавать шаблоны; настоящее право проверяет API. */
export const canCopyTemplate = (user: TemplateUser): boolean => user.role !== 'viewer';

/** Общие шаблоны меняет администратор, личные — их автор. */
export function canChangeTemplate(user: TemplateUser, template: TemplateSummary): boolean {
  if (template.scope === 'shared') return user.role === 'admin';
  return template.ownerSub === user.sub && canCopyTemplate(user);
}
