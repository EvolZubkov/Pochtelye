import { describe, expect, it } from 'vitest';
import { createEditorMailHook } from './editorMail';
import type { CredentialVault, SavedAccount } from './vault';

const ACCOUNT: SavedAccount = {
  server: 'cas.rt.ru',
  login: 'pr\ivanov',
  email: 'ivanov@rt.ru',
  fromAddresses: ['team@rt.ru'],
  hasPassword: true,
};

function vaultWith(account: SavedAccount | null, password: string | null): CredentialVault {
  return {
    load: async () => account,
    save: async () => undefined,
    password: async () => password,
    forget: async () => undefined,
  };
}

describe('editor mail hook', () => {
  it('hands the saved connection with the decrypted password to the editor', async () => {
    const hook = createEditorMailHook('u1', vaultWith(ACCOUNT, 'S3cret'));

    expect(await hook.connection()).toEqual({
      server: 'cas.rt.ru',
      login: 'pr\ivanov',
      email: 'ivanov@rt.ru',
      fromAddresses: ['team@rt.ru'],
      password: 'S3cret',
      hasPassword: true,
    });
  });

  it.each([
    ['nothing is saved', null, null],
    ['the password was forgotten', { ...ACCOUNT, hasPassword: false }, null],
    ['the password cannot be decrypted', ACCOUNT, null],
  ])('returns null when %s', async (_name, account, password) => {
    const hook = createEditorMailHook('u1', vaultWith(account, password));

    expect(await hook.connection()).toBeNull();
  });

  it('returns null when the vault is unavailable', async () => {
    const broken: CredentialVault = {
      ...vaultWith(null, null),
      load: async () => {
        throw new Error('no crypto');
      },
    };

    expect(await createEditorMailHook('u1', broken).connection()).toBeNull();
  });
});
