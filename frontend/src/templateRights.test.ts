import { describe, expect, it } from 'vitest';
import type { TemplateSummary } from './api/templates';
import { canChangeTemplate } from './templateRights';

const shared = {
  scope: 'shared',
  ownerSub: 'author',
  audienceIds: ['a-1'],
} as TemplateSummary;

const editor = (audienceId: string | null) => ({ role: 'editor', sub: 'me', audienceId }) as const;

describe('canChangeTemplate', () => {
  it('lets an editor change a shared template of their audience', () => {
    expect(canChangeTemplate(editor('a-1'), shared)).toBe(true);
  });

  it('refuses an editor of another audience', () => {
    expect(canChangeTemplate(editor('a-2'), shared)).toBe(false);
    expect(canChangeTemplate(editor(null), shared)).toBe(false);
  });

  it('refuses a user even within the audience', () => {
    expect(canChangeTemplate({ role: 'user', sub: 'me', audienceId: 'a-1' }, shared)).toBe(false);
  });
});
