// @vitest-environment node
import { IDBFactory } from 'fake-indexeddb';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../api/client';
import { createCredentialVault, indexedDbStore } from './vault';
import type { MailAccount, VaultStore } from './vault';

const ACCOUNT: MailAccount = {
  server: 'cas.rt.ru',
  login: 'pr\\ivanov',
  email: 'ivanov@rt.ru',
  fromAddresses: ['team@rt.ru'],
};
const PASSWORD = 'S3cret-пароль';

function setup() {
  const factory = new IDBFactory();
  const store = indexedDbStore(factory);
  return { factory, store, vault: createCredentialVault(store) };
}

const bytesAsText = (value: unknown): string =>
  JSON.stringify(value, (_, item) =>
    item instanceof ArrayBuffer || ArrayBuffer.isView(item)
      ? new TextDecoder().decode(item as ArrayBuffer)
      : item,
  );

describe('credential vault', () => {
  it('is empty for a new user', async () => {
    const { vault } = setup();

    expect(await vault.load('u-1')).toBeNull();
    expect(await vault.password('u-1')).toBeNull();
  });

  it('keeps the password encrypted and gives it back after a restart', async () => {
    const { factory, store, vault } = setup();

    await vault.save('u-1', ACCOUNT, PASSWORD);

    const raw = await store.get('account:u-1');
    expect(bytesAsText(raw)).not.toContain(PASSWORD);
    const reopened = createCredentialVault(indexedDbStore(factory));
    expect(await reopened.load('u-1')).toEqual({ ...ACCOUNT, hasPassword: true });
    expect(await reopened.password('u-1')).toBe(PASSWORD);
  });

  it('stores a key that scripts cannot export', async () => {
    const { store, vault } = setup();
    await vault.save('u-1', ACCOUNT, PASSWORD);

    const key = (await store.get('key')) as CryptoKey;

    expect(key.extractable).toBe(false);
    await expect(crypto.subtle.exportKey('raw', key)).rejects.toThrow();
  });

  it('does not reuse the same encryption vector', async () => {
    const { store, vault } = setup();
    await vault.save('u-1', ACCOUNT, PASSWORD);
    const first = bytesAsText(await store.get('account:u-1'));

    await vault.save('u-1', ACCOUNT, PASSWORD);

    expect(bytesAsText(await store.get('account:u-1'))).not.toBe(first);
  });

  it('keeps the password when only the addresses change', async () => {
    const { vault } = setup();
    await vault.save('u-1', ACCOUNT, PASSWORD);

    await vault.save('u-1', { ...ACCOUNT, fromAddresses: [] });

    expect(await vault.password('u-1')).toBe(PASSWORD);
  });

  it.each([{ server: 'other.rt.ru' }, { login: 'pr\\petrov' }])(
    'drops the password when %o changes without a new one',
    async (change) => {
      const { vault } = setup();
      await vault.save('u-1', ACCOUNT, PASSWORD);

      await vault.save('u-1', { ...ACCOUNT, ...change });

      expect(await vault.password('u-1')).toBeNull();
      expect((await vault.load('u-1'))?.hasPassword).toBe(false);
    },
  );

  it('does not give one user the password of another', async () => {
    const { store, vault } = setup();
    await vault.save('u-1', ACCOUNT, PASSWORD);

    await store.set('account:u-2', await store.get('account:u-1'));

    expect(await vault.password('u-2')).toBeNull();
  });

  it('forgets the password but keeps the connection', async () => {
    const { vault } = setup();
    await vault.save('u-1', ACCOUNT, PASSWORD);

    await vault.forget('u-1');

    expect(await vault.load('u-1')).toEqual({ ...ACCOUNT, hasPassword: false });
  });

  it('does nothing when there is nothing to forget', async () => {
    const { vault } = setup();

    await vault.forget('u-1');

    expect(await vault.load('u-1')).toBeNull();
  });

  const broken: VaultStore = {
    get: () => Promise.reject(new Error('blocked')),
    set: () => Promise.reject(new Error('blocked')),
  };

  it.each([
    ['the browser storage is blocked', createCredentialVault(broken)],
    ['there is no database at all', createCredentialVault(indexedDbStore(undefined))],
    ['the page is not secure', createCredentialVault(indexedDbStore(new IDBFactory()), null)],
  ])('explains that %s', async (_, vault) => {
    const failure = await vault.save('u-1', ACCOUNT, PASSWORD).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as ApiError).code).toBe('vault_unavailable');
  });
});
