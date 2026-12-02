import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { createMailSettingsApi } from '../sends/mailSettings';
import type { CredentialVault, MailAccount } from '../sends/vault';
import { Settings } from './Settings';

/** Хранилище в памяти; настоящее шифрование проверяет sends/vault.test.ts. */
function memoryVault(): CredentialVault {
  let account: MailAccount | null = null;
  let secret: string | null = null;
  return {
    load: async () => account && { ...account, hasPassword: secret !== null },
    save: async (_, next, password) => {
      const same = account?.server === next.server && account.login === next.login;
      account = next;
      secret = password ?? (same ? secret : null);
    },
    password: async () => secret,
    forget: async () => {
      secret = null;
    },
  };
}

const USER = { id: 'u-1' };
const field = (label: RegExp) => screen.getByLabelText(label);
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }));

async function show(check = vi.fn().mockResolvedValue({ connected: true })) {
  const vault = memoryVault();
  const api = createMailSettingsApi(USER.id, vault, check);
  const view = render(<Settings user={USER} api={api} />);
  await screen.findByLabelText(/^Сервер/);
  return { api, vault, check, view };
}

async function fill() {
  await userEvent.type(field(/^Логин/), 'pr\\ivanov');
  await userEvent.type(field(/^Пароль/), 'secret');
  await userEvent.type(field(/^Ваша почта/), 'ivan@rt.ru');
}

const CHECKED = {
  server: 'cas.rt.ru',
  login: 'pr\\ivanov',
  email: 'ivan@rt.ru',
  password: 'secret',
};

describe('Settings', () => {
  it('suggests the corporate server and says where the password is kept', async () => {
    await show();

    expect(field(/^Сервер/)).toHaveValue('cas.rt.ru');
    expect(screen.getByText('Пароль хранится только на этом компьютере')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Забыть пароль' })).not.toBeInTheDocument();
  });

  it('checks the connection without saving anything', async () => {
    const { vault, check } = await show();

    await fill();
    await press('Проверить подключение');

    expect(await screen.findByText('Подключение работает')).toBeInTheDocument();
    expect(check).toHaveBeenCalledWith(CHECKED);
    expect(await vault.load(USER.id)).toBeNull();
  });

  it('saves the password, hides it and uses it for the next check', async () => {
    const { check, api, view } = await show();
    await fill();

    await press('Сохранить');
    expect(await screen.findByText('Настройки сохранены')).toBeInTheDocument();
    expect(field(/^Пароль/)).toHaveValue('');
    view.unmount();
    render(<Settings user={USER} api={api} />);
    expect(await screen.findByLabelText(/^Логин/)).toHaveValue('pr\\ivanov');
    await press('Проверить подключение');

    await waitFor(() => expect(check).toHaveBeenCalledWith(CHECKED));
  });

  it('asks for the password again when the login changes', async () => {
    const { check } = await show();
    await fill();
    await press('Сохранить');
    await screen.findByText('Настройки сохранены');

    await userEvent.type(field(/^Логин/), '2');
    await press('Проверить подключение');

    expect(await screen.findByText('Укажите пароль.')).toBeInTheDocument();
    expect(check).not.toHaveBeenCalled();
  });

  it('forgets the password on request', async () => {
    const { vault } = await show();
    await fill();
    await press('Сохранить');
    await screen.findByText('Настройки сохранены');

    await press('Забыть пароль');

    expect(await screen.findByText('Пароль удалён с этого компьютера')).toBeInTheDocument();
    expect(await vault.password(USER.id)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Забыть пароль' })).not.toBeInTheDocument();
  });

  it('explains why the server refused', async () => {
    await show(vi.fn().mockRejectedValue(new ApiError('mail_auth_failed', 'x', 502)));

    await fill();
    await press('Проверить подключение');

    expect(await screen.findByText(/Почта не приняла логин или пароль/)).toBeInTheDocument();
  });

  it.each([
    ['Укажите сервер и логин.', async () => {}],
    ['Проверьте адреса электронной почты.', async () => {
      await userEvent.type(field(/^Логин/), 'ivan');
    }],
    ['Укажите пароль.', async () => {
      await userEvent.type(field(/^Логин/), 'ivan');
      await userEvent.type(field(/^Ваша почта/), 'ivan@rt.ru');
    }],
    ['Проверьте адреса электронной почты.', async () => {
      await fill();
      await userEvent.type(field(/^Другие адреса/), 'не почта');
    }],
  ])('explains: %s', async (message, prepare) => {
    const { check } = await show();

    await prepare();
    await press('Сохранить');

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(check).not.toHaveBeenCalled();
  });

  it('says when the browser cannot keep the password', async () => {
    const failing = () => Promise.reject(new ApiError('vault_unavailable', 'x', 0));
    const vault = { ...memoryVault(), load: failing };

    render(<Settings user={USER} api={createMailSettingsApi(USER.id, vault)} />);

    expect(await screen.findByText(/Браузер не даёт сохранить пароль/)).toBeInTheDocument();
  });
});
