import type { BlockProfile } from '../../api/admin';
import type { FieldValue } from '../../i18n/blockSchema';

/** Копия блока с новым значением по умолчанию; пустые defaults из профиля убираются. */
export function withDefault(
  block: BlockProfile,
  key: string,
  value: FieldValue | undefined,
): BlockProfile {
  const { defaults, ...rest } = block;
  const others = Object.entries((defaults ?? {}) as Record<string, unknown>).filter(
    ([name]) => name !== key,
  );
  const next = value === undefined ? others : [...others, [key, value] as const];
  return next.length === 0 ? rest : { ...rest, defaults: Object.fromEntries(next) };
}

/** Копия блока, где элемент списка включён или выключен; пустой hidden убирается. */
export function withToggled(
  block: BlockProfile,
  list: 'hidden' | 'capabilities',
  item: string,
): BlockProfile {
  const current = (block[list] ?? []) as string[];
  const next = current.includes(item)
    ? current.filter((other) => other !== item)
    : [...current, item];
  if (list === 'capabilities') return { ...block, capabilities: next };
  const { hidden: _removed, ...rest } = block;
  return next.length === 0 ? (rest as BlockProfile) : { ...block, hidden: next };
}
