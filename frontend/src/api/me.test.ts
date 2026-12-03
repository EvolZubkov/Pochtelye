import { describe, expect, it } from 'vitest';
import { assignableRoles, canManageRole, isManager } from './me';

describe('roles', () => {
  it('lets only superuser and admin manage', () => {
    expect(['superuser', 'admin', 'editor', 'user'].map((r) => isManager(r as never))).toEqual([
      true,
      true,
      false,
      false,
    ]);
  });

  it('assigns any role as superuser and only lower ones otherwise', () => {
    expect(assignableRoles('superuser')).toEqual(['user', 'editor', 'admin', 'superuser']);
    expect(assignableRoles('admin')).toEqual(['user', 'editor']);
    expect(assignableRoles('editor')).toEqual(['user']);
    expect(assignableRoles('user')).toEqual([]);
  });

  it('manages only lower roles unless superuser', () => {
    expect(canManageRole('superuser', 'superuser')).toBe(true);
    expect(canManageRole('admin', 'editor')).toBe(true);
    expect(canManageRole('admin', 'admin')).toBe(false);
    expect(canManageRole('admin', 'superuser')).toBe(false);
  });
});
