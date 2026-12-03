import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as adminApi from '../../api/admin';
import { startOfDayIso } from '../../format';
import { fakeSendsApi, sendItem, sendPage } from '../../test/sends';
import { AllSends } from './AllSends';

const other = sendItem({
  id: 's2',
  subject: 'Анонс',
  sender: { id: '12345678-abcd', name: null },
  isOwn: false,
  canEdit: false,
  canCancel: false,
  status: 'canceled',
  canceled: { by: { id: 'u1', name: 'Анна' }, at: '2030-01-01T10:00:00Z' },
});

async function show() {
  const api = fakeSendsApi(sendPage([sendItem(), other]));
  render(<AllSends api={api} />);
  await screen.findByRole('row', { name: /Приглашение/ });
  return api;
}

const lastFilter = (api: ReturnType<typeof fakeSendsApi>) => api.listAll.mock.lastCall?.[2];

beforeEach(() => {
  vi.spyOn(adminApi, 'fetchSendSummary').mockResolvedValue([]);
  vi.spyOn(adminApi, 'fetchSendLog').mockResolvedValue({ items: [], total: 0 });
});

afterEach(() => vi.restoreAllMocks());

describe('AllSends', () => {
  it('names the senders, even those without a name', async () => {
    await show();

    expect(screen.getByRole('row', { name: /Приглашение/ })).toHaveTextContent('Анна');
    expect(screen.getByRole('row', { name: /Анонс/ })).toHaveTextContent('Без имени (12345678)');
  });

  it('shows who canceled and offers only viewing for someone else’s send', async () => {
    await show();

    const row = screen.getByRole('row', { name: /Анонс/ });
    const names = within(row)
      .getAllByRole('button')
      .map((button) => button.textContent);

    expect(row).toHaveTextContent('Анна, ');
    expect(names).toEqual(['Получатели']);
  });

  it('filters by sender', async () => {
    const api = await show();

    await userEvent.click(screen.getByLabelText('Автор'));
    await userEvent.click(screen.getByRole('option', { name: 'Анна' }));

    expect(lastFilter(api)).toMatchObject({ senderId: 'u1' });
  });

  it('filters by date', async () => {
    const api = await show();

    fireEvent.change(screen.getByLabelText('С даты'), { target: { value: '2030-01-05' } });

    expect(lastFilter(api)).toMatchObject({ dateFrom: startOfDayIso('2030-01-05') });
  });

  it('searches after a pause in typing', async () => {
    const api = await show();

    await userEvent.type(screen.getByLabelText('Тема или получатель'), 'partner');

    await vi.waitFor(() => expect(lastFilter(api)).toMatchObject({ query: 'partner' }));
    expect(api.listAll.mock.calls.length).toBeLessThan(4);
  });

  it('keeps the send log on its own tab', async () => {
    await show();

    await userEvent.click(screen.getByRole('tab', { name: /Журнал/ }));

    expect(await screen.findByText('Нет отправок за выбранный период')).toBeInTheDocument();
    expect(screen.queryByText('Статус отложенных писем сверяется с почтой')).not.toBeInTheDocument();
  });
});
