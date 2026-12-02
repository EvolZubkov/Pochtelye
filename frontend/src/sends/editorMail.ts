/**
 * Подключение к почте для редактора в iframe. Редактор спрашивает его у этой страницы при
 * каждой отправке: пароль расшифровывается на лету и в редакторе не хранится (ADR-0006).
 */
import { credentialVault } from './vault';
import type { CredentialVault } from './vault';

export interface EditorConnection {
  server: string;
  login: string;
  password: string;
  email: string;
  fromAddresses: string[];
}

export interface EditorMailHook {
  /** null, если подключение не настроено или пароль не сохранён. */
  connection: () => Promise<EditorConnection | null>;
}

declare global {
  interface Window {
    pochtelyeMail?: EditorMailHook;
  }
}

export function createEditorMailHook(
  userId: string,
  vault: CredentialVault = credentialVault,
): EditorMailHook {
  return {
    connection: async () => {
      try {
        const account = await vault.load(userId);
        if (!account?.hasPassword) return null;
        const password = await vault.password(userId);
        return password ? { ...account, password } : null;
      } catch {
        return null;
      }
    },
  };
}
