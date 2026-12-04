import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as api from '../../api/approvals';
import type { Approval } from '../../api/approvals';
import { Approvals } from './Approvals';
import { ApprovalRequestModal } from './ApprovalRequestModal';

const ITEM: Approval = {
  id: 'a1',
  templateId: 't1',
  templateName: 'Акция',
  requesterName: 'Анна',
  approverName: 'Борис',
  message: 'Проверьте тему',
  status: 'pending',
  comment: '',
  notes: [],
  createdAt: '2026-12-01T10:00:00Z',
  decidedAt: null,
  seen: false,
};

const COUNTS = { incoming: 1, outgoing: 0, approved: 0, revision: 0, rejected: 0 };

const show = (items: Approval[] = [ITEM], counts = COUNTS) => {
  vi.spyOn(api, 'fetchApprovals').mockResolvedValue(items);
  vi.spyOn(api, 'fetchApprovalCounts').mockResolvedValue(counts);
  const handlers = { onOpen: vi.fn(), onChanged: vi.fn() };
  render(<Approvals {...handlers} />);
  return handlers;
};

afterEach(() => vi.restoreAllMocks());

describe('Approvals', () => {
  it('approves an incoming request and recounts the menu badge', async () => {
    const decide = vi.spyOn(api, 'decideApproval').mockResolvedValue(ITEM);
    const { onChanged } = show();

    await userEvent.click(await screen.findByRole('button', { name: 'Согласовать' }));

    expect(decide).toHaveBeenCalledWith('a1', 'approved', '');
    expect(onChanged).toHaveBeenCalled();
  });

  it('rejects only with a comment', async () => {
    const decide = vi.spyOn(api, 'decideApproval').mockResolvedValue(ITEM);
    show();

    await userEvent.click(await screen.findByRole('button', { name: 'Отклонить' }));
    const dialog = screen.getByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Отклонить' });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/^Комментарий/), 'Другая тема');
    await userEvent.click(confirm);

    expect(decide).toHaveBeenCalledWith('a1', 'rejected', 'Другая тема');
  });

  it('sends back for rework without a comment when places are already marked', async () => {
    const decide = vi.spyOn(api, 'decideApproval').mockResolvedValue(ITEM);
    show([{ ...ITEM, notes: [{ blockId: 2, block: 'Текст: дата', text: 'Замените' }] }]);

    await userEvent.click(await screen.findByRole('button', { name: 'На доработку' }));
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'На доработку' }));

    expect(decide).toHaveBeenCalledWith('a1', 'revision', '');
  });

  it('lets the approver open the letter, also right at a marked place', async () => {
    const { onOpen } = show([
      { ...ITEM, notes: [{ blockId: 2, block: 'Текст: дата', text: 'Замените' }] },
    ]);

    await userEvent.click(await screen.findByRole('button', { name: 'Проверить' }));
    await userEvent.click(screen.getByRole('button', { name: 'Текст: дата' }));

    expect(onOpen).toHaveBeenNthCalledWith(1, 'a1');
    expect(onOpen).toHaveBeenNthCalledWith(2, 'a1', 2);
  });

  it('sorts answers into categories and marks a category read on entering it', async () => {
    const seen = vi.spyOn(api, 'markApprovalsSeen').mockResolvedValue({});
    const notes = [{ blockId: 1, block: 'Заголовок: Опрос', text: 'Сократите' }];
    const { onChanged } = show([{ ...ITEM, status: 'revision', comment: 'Другая тема', notes }], {
      incoming: 0,
      outgoing: 1,
      approved: 0,
      revision: 1,
      rejected: 0,
    });

    await userEvent.click(await screen.findByText('Мои запросы'));
    expect(screen.getByText('Здесь пока пусто')).toBeInTheDocument();
    expect(seen).not.toHaveBeenCalled();
    await userEvent.click(screen.getByText('На доработке'));

    expect(await screen.findByText(/Другая тема/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Доработать' })).toBeInTheDocument();
    expect(screen.getByText('Новый ответ')).toBeInTheDocument();
    expect(seen).toHaveBeenCalledWith('revision');
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });
});

describe('ApprovalRequestModal', () => {
  it('sends the letter to the chosen editor', async () => {
    vi.spyOn(api, 'fetchApprovers').mockResolvedValue([{ id: 'e1', name: 'Борис' }]);
    const request = vi.spyOn(api, 'requestApproval').mockResolvedValue(ITEM);
    const onSent = vi.fn();
    const draft = { name: 'Акция', category: '', blocks: [{ id: 1 }] };
    render(<ApprovalRequestModal draft={draft} onClose={vi.fn()} onSent={onSent} />);

    await userEvent.click(screen.getByRole('button', { name: /Согласующий/ }));
    await userEvent.click(await screen.findByRole('option', { name: 'Борис' }));
    await userEvent.click(screen.getByRole('button', { name: 'Отправить на согласование' }));

    expect(request).toHaveBeenCalledWith('e1', '', draft);
    expect(onSent).toHaveBeenCalled();
  });
});

describe('Approvals: withdrawing', () => {
  it('withdraws an own request only after confirmation', async () => {
    const withdraw = vi.spyOn(api, 'withdrawApproval').mockResolvedValue(ITEM);
    show();
    await userEvent.click(await screen.findByText('Мои запросы'));

    await userEvent.click(await screen.findByRole('button', { name: 'Отозвать' }));
    expect(withdraw).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Отозвать' }));

    expect(withdraw).toHaveBeenCalledWith('a1');
  });
});
