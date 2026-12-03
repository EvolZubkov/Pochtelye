import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ComponentProps } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import * as templatesApi from '../api/templates';
import type { TemplateSummary } from '../api/templates';
import { Templates } from './Templates';

const template = (over: Partial<TemplateSummary>): TemplateSummary => ({
  id: '1',
  name: 'Приглашение',
  category: 'HR',
  scope: 'shared',
  audienceIds: [],
  preview: null,
  ownerSub: 'u',
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
  ...over,
});

const ITEMS = [
  template({}),
  template({ id: '2', name: 'Мой отчёт', scope: 'personal', category: '' }),
  template({ id: '3', name: 'Акция', category: 'Федеральные' }),
];

const load = (items: TemplateSummary[] = ITEMS) =>
  vi.spyOn(templatesApi, 'fetchTemplates').mockResolvedValue({ items, total: items.length });

const names = () => screen.queryAllByRole('heading', { level: 3 }).map((node) => node.textContent);

const ADMIN = { role: 'admin', sub: 'admin', audienceId: null } as const;
const AUTHOR = { role: 'user', sub: 'u', audienceId: null } as const;
const USER = { role: 'user', sub: 'v', audienceId: null } as const;

const renderLoaded = async (user: ComponentProps<typeof Templates>['user'] = ADMIN) => {
  render(<Templates user={user} onOpen={vi.fn()} />);
  await screen.findByText('Приглашение');
};

const button = (name: string) => screen.queryByRole('button', { name });
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }));

afterEach(() => {
  vi.restoreAllMocks();
  window.location.hash = '';
});

describe('Templates', () => {
  it('shows every template with its scope', async () => {
    load();

    await renderLoaded();

    expect(names()).toEqual(['Приглашение', 'Мой отчёт', 'Акция']);
    expect(screen.getAllByText('Общий')).toHaveLength(2);
    expect(screen.getByText('Личный')).toBeInTheDocument();
  });

  it('searches by name and category, ignoring case', async () => {
    load();
    await renderLoaded();
    const search = screen.getByRole('searchbox', { name: 'Поиск' });

    await userEvent.type(search, 'ОТЧЁТ');
    expect(names()).toEqual(['Мой отчёт']);

    await userEvent.clear(search);
    await userEvent.type(search, 'федер');
    expect(names()).toEqual(['Акция']);
  });

  it('filters by owner', async () => {
    load();
    await renderLoaded();
    const owners = screen.getByRole('group', { name: 'Чьи шаблоны' });

    await userEvent.click(within(owners).getByRole('button', { name: 'Мои' }));
    expect(names()).toEqual(['Мой отчёт']);

    await userEvent.click(within(owners).getByRole('button', { name: 'Общие' }));
    expect(names()).toEqual(['Приглашение', 'Акция']);
  });

  it.each([
    ['HR', ['Приглашение']],
    ['Без категории', ['Мой отчёт']],
  ])('filters by category %s', async (category, expected) => {
    load();
    await renderLoaded();

    await userEvent.click(screen.getByRole('button', { name: category }));

    expect(names()).toEqual(expected);
    await userEvent.click(screen.getByRole('button', { name: 'Все категории' }));
    expect(names()).toHaveLength(3);
  });

  it('says when nothing matches', async () => {
    load();
    await renderLoaded();

    await userEvent.type(screen.getByRole('searchbox', { name: 'Поиск' }), 'zzz');

    expect(screen.getByText('Ничего не найдено')).toBeInTheDocument();
  });

  it('opens the chosen template', async () => {
    load();
    const onOpen = vi.fn();
    render(<Templates user={ADMIN} onOpen={onOpen} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Открыть: Акция' }));

    expect(onOpen).toHaveBeenCalledWith(ITEMS[2]);
  });

  it('shows the preview image when present', async () => {
    load([template({ preview: 'data:image/png;base64,AAAA' })]);

    await renderLoaded();

    expect(screen.getByRole('img', { name: 'Приглашение' })).toBeInTheDocument();
  });

  it('shows the empty state when there are no templates', async () => {
    load([]);

    render(<Templates user={ADMIN} onOpen={vi.fn()} />);

    expect(await screen.findByText('Шаблонов пока нет')).toBeInTheDocument();
  });

  it('shows a localized error banner on failure', async () => {
    vi.spyOn(templatesApi, 'fetchTemplates').mockRejectedValue(
      new ApiError('network_error', 'x', 0),
    );

    render(<Templates user={ADMIN} onOpen={vi.fn()} />);

    expect(await screen.findByText('Нет связи с сервером.')).toBeInTheDocument();
  });
});

describe('Templates: actions', () => {
  it.each([
    ['administrator', ADMIN, ['Приглашение', 'Акция'], ['Мой отчёт']],
    ['author', AUTHOR, ['Мой отчёт'], ['Приглашение', 'Акция']],
    ['user', USER, [], ['Приглашение', 'Мой отчёт', 'Акция']],
  ])('offers changes to the %s only where the server allows them', async (_, user, own, others) => {
    load();

    await renderLoaded(user);

    for (const name of own) {
      expect(button(`Изменить: ${name}`)).toBeInTheDocument();
      expect(button(`Удалить: ${name}`)).toBeInTheDocument();
    }
    for (const name of others) {
      expect(button(`Изменить: ${name}`)).not.toBeInTheDocument();
      expect(button(`Удалить: ${name}`)).not.toBeInTheDocument();
    }
    expect(button('Предпросмотр: Акция')).toBeInTheDocument();
    expect(button('Копировать: Акция')).toBeInTheDocument();
  });

  it('previews a template without opening it', async () => {
    load();
    await renderLoaded();

    await press('Предпросмотр: Мой отчёт');

    expect(screen.getByTitle('Предпросмотр: Мой отчёт')).toHaveAttribute(
      'src',
      'editor/index.html?preview=2&type=personal',
    );
  });

  it('renames a template and moves it to another category', async () => {
    const list = load();
    const update = vi.spyOn(templatesApi, 'updateTemplate').mockResolvedValue(ITEMS[0]);
    await renderLoaded();

    await press('Изменить: Приглашение');
    const dialog = screen.getByRole('dialog');
    const name = within(dialog).getByLabelText(/^Название/);
    await userEvent.clear(name);
    await userEvent.type(name, ' Новое ');
    const category = within(dialog).getByLabelText(/^Категория/);
    await userEvent.clear(category);
    await userEvent.type(category, 'ДМС');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Сохранить' }));

    expect(update).toHaveBeenCalledWith('1', { name: 'Новое', category: 'ДМС', audienceIds: [] });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(list).toHaveBeenCalledTimes(2);
  });

  it('copies a template as a personal one by default', async () => {
    load();
    const full = { ...ITEMS[2], blocks: [{ id: 1 }], preview: 'data:image/png;base64,AAAA' };
    vi.spyOn(templatesApi, 'fetchTemplate').mockResolvedValue(full);
    const create = vi.spyOn(templatesApi, 'createTemplate').mockResolvedValue(full);
    await renderLoaded(AUTHOR);

    await press('Копировать: Акция');
    const dialog = screen.getByRole('dialog');
    expect(
      within(dialog).queryByRole('group', { name: 'Кому доступна копия' }),
    ).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Копировать' }));

    await waitFor(() =>
      expect(create).toHaveBeenCalledWith({
        name: 'Акция (копия)',
        category: 'Федеральные',
        scope: 'personal',
        blocks: full.blocks,
        preview: full.preview,
      }),
    );
  });

  it('lets an administrator make a shared copy', async () => {
    load();
    const full = { ...ITEMS[0], blocks: [] };
    vi.spyOn(templatesApi, 'fetchTemplate').mockResolvedValue(full);
    const create = vi.spyOn(templatesApi, 'createTemplate').mockResolvedValue(full);
    await renderLoaded();

    await press('Копировать: Приглашение');
    const dialog = screen.getByRole('dialog');
    const scope = within(dialog).getByRole('group', { name: 'Кому доступна копия' });
    await userEvent.click(within(scope).getByRole('button', { name: 'Всем' }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Копировать' }));

    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(expect.objectContaining({ scope: 'shared' })),
    );
  });

  it('deletes a template only after confirmation', async () => {
    load();
    const remove = vi.spyOn(templatesApi, 'deleteTemplate').mockResolvedValue({ id: '3' });
    await renderLoaded();

    await press('Удалить: Акция');
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Удалить' }),
    );

    await waitFor(() => expect(remove).toHaveBeenCalledWith('3'));
  });

  it('keeps the dialog open and explains a refusal', async () => {
    load();
    vi.spyOn(templatesApi, 'updateTemplate').mockRejectedValue(new ApiError('forbidden', 'x', 403));
    await renderLoaded();

    await press('Изменить: Акция');
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Сохранить' }));

    expect(await within(dialog).findByText('Недостаточно прав.')).toBeInTheDocument();
  });
});
