/**
 * Подключение к почте на компьютере пользователя (ADR-0006).
 *
 * Пароль шифруется AES-GCM ключом, который браузер не даёт выгрузить; ключ и шифртекст лежат
 * в IndexedDB. На сервере пароль не хранится. Это защищает от чтения хранилища, но не от
 * чужого скрипта на странице приложения: поэтому блоки шаблонов очищаются (ADR-0003).
 */
import { ApiError } from '../api/client';

export interface MailAccount {
  server: string;
  login: string;
  /** Свой ящик пользователя. */
  email: string;
  /** Другие адреса отправителя (групповые ящики). */
  fromAddresses: string[];
}

export type SavedAccount = MailAccount & { hasPassword: boolean };

export interface CredentialVault {
  load: (userId: string) => Promise<SavedAccount | null>;
  /** Без пароля прежний остаётся, только если не изменились сервер и логин. */
  save: (userId: string, account: MailAccount, password?: string) => Promise<void>;
  password: (userId: string) => Promise<string | null>;
  forget: (userId: string) => Promise<void>;
}

/** Хранилище «ключ — значение», переживающее перезапуск браузера. */
export interface VaultStore {
  get: (name: string) => Promise<unknown>;
  set: (name: string, value: unknown) => Promise<void>;
}

interface Secret {
  iv: Uint8Array<ArrayBuffer>;
  data: ArrayBuffer;
}

interface StoredRecord {
  account: MailAccount;
  secret: Secret | null;
}

const DATABASE = 'pochtelye-vault';
const TABLE = 'values';
const KEY_NAME = 'key';
const ALGORITHM = 'AES-GCM';
const KEY_BITS = 256;
const IV_BYTES = 12;

const unavailable = () => new ApiError('vault_unavailable', 'Browser storage is unavailable', 0);

const done = <T>(request: IDBRequest<T>): Promise<T> =>
  new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

export function indexedDbStore(factory: IDBFactory | undefined): VaultStore {
  const run = async <T>(
    mode: IDBTransactionMode,
    action: (table: IDBObjectStore) => IDBRequest<T>,
  ): Promise<T> => {
    if (!factory) throw unavailable();
    const opening = factory.open(DATABASE, 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore(TABLE);
    const database = await done(opening);
    try {
      const transaction = database.transaction(TABLE, mode);
      const committed = new Promise<void>((resolve, reject) => {
        transaction.oncomplete = () => resolve();
        transaction.onabort = () => reject(transaction.error);
      });
      const result = await done(action(transaction.objectStore(TABLE)));
      await committed;
      return result;
    } finally {
      database.close();
    }
  };

  return {
    get: (name) => run('readonly', (table) => table.get(name)),
    set: async (name, value) => {
      await run('readwrite', (table) => table.put(value, name));
    },
  };
}

const recordName = (userId: string) => `account:${userId}`;

/** Шифртекст привязан к пользователю, серверу и логину: в чужой записи он не расшифруется. */
const boundTo = (userId: string, { server, login }: MailAccount) =>
  new TextEncoder().encode(JSON.stringify([userId, server, login]));

export function createCredentialVault(
  store: VaultStore,
  // Вне https и localhost браузер не даёт crypto.subtle.
  subtle: SubtleCrypto | null = globalThis.crypto?.subtle ?? null,
): CredentialVault {
  const guard = async <T>(work: (crypto: SubtleCrypto) => Promise<T>): Promise<T> => {
    if (!subtle) throw unavailable();
    try {
      return await work(subtle);
    } catch {
      throw unavailable();
    }
  };

  const read = async (userId: string) =>
    (await store.get(recordName(userId))) as StoredRecord | undefined;

  const key = async (crypto: SubtleCrypto): Promise<CryptoKey> => {
    const saved = (await store.get(KEY_NAME)) as CryptoKey | undefined;
    if (saved) return saved;
    const created = await crypto.generateKey({ name: ALGORITHM, length: KEY_BITS }, false, [
      'encrypt',
      'decrypt',
    ]);
    await store.set(KEY_NAME, created);
    return created;
  };

  const encrypt = async (
    crypto: SubtleCrypto,
    userId: string,
    account: MailAccount,
    password: string,
  ): Promise<Secret> => {
    const iv = globalThis.crypto.getRandomValues(new Uint8Array(IV_BYTES));
    const data = await crypto.encrypt(
      { name: ALGORITHM, iv, additionalData: boundTo(userId, account) },
      await key(crypto),
      new TextEncoder().encode(password),
    );
    return { iv, data };
  };

  return {
    load: (userId) =>
      guard(async () => {
        const record = await read(userId);
        return record ? { ...record.account, hasPassword: record.secret !== null } : null;
      }),

    save: (userId, account, password) =>
      guard(async (crypto) => {
        const previous = await read(userId);
        const sameLogin =
          previous?.account.server === account.server && previous.account.login === account.login;
        const secret = password
          ? await encrypt(crypto, userId, account, password)
          : ((sameLogin && previous?.secret) || null);
        await store.set(recordName(userId), { account, secret });
      }),

    password: (userId) =>
      guard(async (crypto) => {
        const record = await read(userId);
        if (!record?.secret) return null;
        const { iv, data } = record.secret;
        try {
          const plain = await crypto.decrypt(
            { name: ALGORITHM, iv, additionalData: boundTo(userId, record.account) },
            await key(crypto),
            data,
          );
          return new TextDecoder().decode(plain);
        } catch {
          return null; // чужая запись или сменившийся ключ: пароль надо ввести заново
        }
      }),

    forget: (userId) =>
      guard(async () => {
        const record = await read(userId);
        if (record) await store.set(recordName(userId), { ...record, secret: null });
      }),
  };
}

export const credentialVault = createCredentialVault(
  indexedDbStore(typeof indexedDB === 'undefined' ? undefined : indexedDB),
);
