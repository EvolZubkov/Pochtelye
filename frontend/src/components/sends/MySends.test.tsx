import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/client';
import { fakeSendsApi, sendDetail, sendItem, sendPage } from '../../test/sends';
import { MySends } from './MySends';

async function show(api = fakeSendsApi()) {
  render(<MySends api={api} />);
  await screen.findByRole('row', { name: /Приглашение/ });
  return api;
}

const row = (subject = 'Приглашение') => screen.getByRole('row', { name: new RegExp(subject) });
const click = (scope: HTMLElement, name: string) =>
  userEvent.click(within(scope).getByRole('button', { name }));
const button = (name: string) => screen.getByRole('button', { name });
const edit = async () => {
  await click(row(), 'Изменить');
  return screen.findByLabelText(/^Получатели/);
};

describe('MySends', () => {
  it('says that nothing is sent yet and shows rows with counters', async () => {
    await show();

    expect(screen.getByText('Отложенные письма пока не обновляются')).toBeInTheDocument();
    expect(row()).toHaveTextContent('Запланировано');
    expect(row()).toHaveTextContent('0 из 2');
    expect(screen.getByRole('tab', { name: /Запланированные/ })).toHaveTextContent('(1)');
  });

  it('loads the chosen tab', async () => {
    const api = await show();

    await userEvent.click(screen.getByRole('tab', { name: /С ошибками/ }));

    expect(api.list).toHaveBeenLastCalledWith('failed', 1);
  });

  it('turns pages when there is more than one', async () => {
    const api = await show(fakeSendsApi(sendPage([sendItem()], { total: 120 })));

    await userEvent.click(screen.getByRole('button', { name: 'Страница 2' }));

    expect(api.list).toHaveBeenLastCalledWith('queue', 2);
  });

  it('offers only the actions the server allows', async () => {
    await show(
      fakeSendsApi(sendPage([sendItem({ canEdit: false, canCancel: false, canRetry: true })])),
    );

    const names = within(row())
      .getAllByRole('button')
      .map((node) => node.textContent);

    expect(names).toEqual(['Получатели', 'Повторить']);
  });

  it('shows an empty tab', async () => {
    render(<MySends api={fakeSendsApi(sendPage([]))} />);

    expect(await screen.findByText('Здесь пока пусто')).toBeInTheDocument();
  });

  it('loads the recipients with the error text on demand', async () => {
    const api = await show();
    expect(api.get).not.toHaveBeenCalled();

    await click(row(), 'Получатели');

    expect(await screen.findByText('Ящик получателя не найден')).toBeInTheDocument();
    expect(api.get).toHaveBeenCalledWith('s1');
  });

  it('saves a new subject and reloads the list', async () => {
    const api = await show();
    await edit();

    const subject = screen.getByLabelText(/^Тема/);
    await userEvent.clear(subject);
    await userEvent.type(subject, 'Перенос');
    await userEvent.click(button('Сохранить'));

    await vi.waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(api.update).toHaveBeenCalledWith('s1', { subject: 'Перенос', recipients: ['a@rt.ru'] });
    expect(api.list).toHaveBeenCalledTimes(2);
  });

  it('checks addresses before saving', async () => {
    const api = await show();
    await userEvent.type(await edit(), '\nне почта');

    await userEvent.click(button('Сохранить'));

    expect(await screen.findByText('Проверьте адреса электронной почты.')).toBeInTheDocument();
    expect(api.update).not.toHaveBeenCalled();
  });

  it('keeps the form open and explains a change the server rejected', async () => {
    const api = fakeSendsApi();
    api.update.mockRejectedValue(new ApiError('time_in_past', 'x', 400));
    await show(api);
    await edit();

    await userEvent.click(button('Сохранить'));

    expect(
      await screen.findByText('Время отправки должно быть в будущем.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('locks subject and time once sending has started', async () => {
    const api = fakeSendsApi(sendPage(), sendDetail({ canEditDetails: false }));
    await show(api);
    await edit();

    expect(screen.getByLabelText(/^Тема/)).toBeDisabled();
    expect(screen.getByLabelText(/^Когда отправить/)).toBeDisabled();
    await userEvent.click(button('Сохранить'));

    expect(api.update).toHaveBeenCalledWith('s1', { recipients: ['a@rt.ru'] });
  });

  it('cancels after confirmation', async () => {
    const api = await show();

    await click(row(), 'Отменить');
    expect(api.cancel).not.toHaveBeenCalled();
    await userEvent.click(button('Отменить отправку'));

    expect(api.cancel).toHaveBeenCalledWith('s1');
  });

  it('retries a failed send and explains a failure', async () => {
    const api = fakeSendsApi(sendPage([sendItem({ canRetry: true })]));
    api.retry.mockRejectedValue(new ApiError('not_editable', 'x', 400));
    await show(api);

    await click(row(), 'Повторить');

    expect(
      await screen.findByText('Это действие уже недоступно для отправки.'),
    ).toBeInTheDocument();
  });

  it('explains a loading failure', async () => {
    const api = fakeSendsApi();
    api.list.mockRejectedValue(new ApiError('network_error', 'x', 0));

    render(<MySends api={api} />);

    expect(await screen.findByText('Нет связи с сервером.')).toBeInTheDocument();
  });
});
