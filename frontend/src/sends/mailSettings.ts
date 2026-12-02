import { checkConnection } from '../api/mail';
import { ApiError } from '../api/client';
import { isEmail } from './recipients';
import { credentialVault } from './vault';
import type { CredentialVault, MailAccount, SavedAccount } from './vault';

export interface MailSettingsInput extends MailAccount {
  /** Пустая строка: взять сохранённый пароль. */
  password: string;
}

export interface MailSettingsApi {
  load: () => Promise<SavedAccount>;
  save: (input: MailSettingsInput) => Promise<SavedAccount>;
  /** Проверяет введённое, ничего не сохраняя. */
  check: (input: MailSettingsInput) => Promise<void>;
  forget: () => Promise<SavedAccount>;
}

export const DEFAULT_SERVER = 'cas.rt.ru';

const EMPTY: SavedAccount = {
  server: DEFAULT_SERVER,
  login: '',
  email: '',
  fromAddresses: [],
  hasPassword: false,
};

function reject(code: string): never {
  throw new ApiError(code, code, 400);
}

function accountOf({ password: _password, ...input }: MailSettingsInput): MailAccount {
  const account = {
    server: input.server.trim(),
    login: input.login.trim(),
    email: input.email.trim(),
    fromAddresses: input.fromAddresses,
  };
  if (!account.server || !account.login) reject('connection_required');
  if (![account.email, ...account.fromAddresses].every(isEmail)) reject('bad_email');
  return account;
}

export function createMailSettingsApi(
  userId: string,
  vault: CredentialVault = credentialVault,
  check: typeof checkConnection = checkConnection,
): MailSettingsApi {
  const load = async () => (await vault.load(userId)) ?? EMPTY;

  /** Введённый пароль, иначе сохранённый для тех же сервера и логина. */
  const passwordFor = async (account: MailAccount, typed: string): Promise<string> => {
    if (typed) return typed;
    const saved = await vault.load(userId);
    const sameLogin = saved?.server === account.server && saved.login === account.login;
    const password = sameLogin ? await vault.password(userId) : null;
    return password ?? reject('password_required');
  };

  return {
    load,
    save: async (input) => {
      const account = accountOf(input);
      await passwordFor(account, input.password);
      await vault.save(userId, account, input.password || undefined);
      return load();
    },
    check: async (input) => {
      const account = accountOf(input);
      const password = await passwordFor(account, input.password);
      const { server, login, email } = account;
      await check({ server, login, email, password });
    },
    forget: async () => {
      await vault.forget(userId);
      return load();
    },
  };
}
