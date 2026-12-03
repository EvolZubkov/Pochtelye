import { canBuild, isManager } from './api/me';
import type { Me } from './api/me';
import type { TemplateSummary } from './api/templates';

export type TemplateUser = Pick<Me, 'role' | 'sub'>;

/** Личные копии шаблонов может сохранять любая роль. */
export const canCopyTemplate = (_user: TemplateUser): boolean => true;

/** Общие шаблоны меняют администраторы и их авторы-редакторы, личные — их автор. */
export function canChangeTemplate(user: TemplateUser, template: TemplateSummary): boolean {
  if (template.scope === 'shared') {
    return isManager(user.role) || (canBuild(user.role) && template.ownerSub === user.sub);
  }
  return template.ownerSub === user.sub && canCopyTemplate(user);
}
