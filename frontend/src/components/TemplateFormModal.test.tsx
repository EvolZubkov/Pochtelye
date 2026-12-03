import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as adminApi from '../api/admin';
import * as templatesApi from '../api/templates';
import type { TemplateSummary } from '../api/templates';
import { TemplateFormModal } from './TemplateFormModal';

const SHARED: TemplateSummary = {
  id: 't1',
  name: 'Акция',
  category: 'HR',
  scope: 'shared',
  preview: null,
  audienceIds: ['a1'],
  ownerSub: 'x',
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
};

const AUDIENCES = [
  { id: 'a1', name: 'B2C' },
  { id: 'a2', name: 'B2B' },
] as adminApi.Audience[];

const show = (canPickAudiences: boolean) => {
  vi.spyOn(adminApi, 'fetchAudiences').mockResolvedValue(AUDIENCES);
  const update = vi.spyOn(templatesApi, 'updateTemplate').mockResolvedValue(SHARED);
  render(
    <TemplateFormModal
      mode="change"
      template={SHARED}
      categories={[]}
      canShare
      canPickAudiences={canPickAudiences}
      onClose={vi.fn()}
      onSaved={vi.fn()}
    />,
  );
  return update;
};

afterEach(() => vi.restoreAllMocks());

describe('TemplateFormModal audiences', () => {
  it('lets an administrator change which audiences see a shared template', async () => {
    const update = show(true);

    await userEvent.click(await screen.findByLabelText('B2B'));
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить' }));

    expect(update).toHaveBeenCalledWith('t1', {
      name: 'Акция',
      category: 'HR',
      audienceIds: ['a1', 'a2'],
    });
  });

  it('does not offer audiences to an editor and does not send them', async () => {
    const update = show(false);

    expect(screen.queryByText('Аудитории шаблона')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить' }));

    expect(update).toHaveBeenCalledWith('t1', { name: 'Акция', category: 'HR' });
  });
});
