const EMAIL = /^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$/;

export const isEmail = (value: string): boolean => EMAIL.test(value);

/** Адреса из текста: по одному в строке или через запятую, без повторов. */
export function parseRecipients(text: string): string[] {
  const parts = text.split(/[\n,;]/).map((part) => part.trim().toLowerCase());
  return [...new Set(parts.filter((part) => part !== ''))];
}
