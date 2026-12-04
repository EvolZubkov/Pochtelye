import { canBuild, isManager } from './api/me';
import type { Me } from './api/me';
import type { TemplateSummary } from './api/templates';

export type TemplateUser = Pick<Me, 'role' | 'sub' | 'audienceId'>;

/** Личные копии шаблонов может сохранять любая роль. */
export const canCopyTemplate = (_user: TemplateUser): boolean => true;

/**
 * Общие шаблоны меняют администраторы, а редакторы — свои и своей аудитории; личные — их автор.
 * Повторяет правило API, чтобы не прятать доступные действия.
 */
export function canChangeTemplate(user: TemplateUser, template: TemplateSummary): boolean {
  if (template.scope === 'shared') {
    const inAudience = user.audienceId !== null && template.audienceIds.includes(user.audienceId);
    const ownOrAudience = template.ownerSub === user.sub || inAudience;
    return isManager(user.role) || (canBuild(user.role) && ownOrAudience);
  }
  return template.ownerSub === user.sub && canCopyTemplate(user);
}
