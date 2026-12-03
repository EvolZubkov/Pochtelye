import { Cluster, Input, Select } from '@universityrt/ui-kit';
import type { Person } from '../../api/sends';
import { t } from '../../i18n';
import { personName } from '../../sends/view';

/** Поля фильтра как их вводят; даты в виде ГГГГ-ММ-ДД. */
export interface FilterFields {
  senderId: string;
  from: string;
  to: string;
  query: string;
}

export const NO_FILTER: FilterFields = { senderId: '', from: '', to: '', query: '' };

interface AllSendsFiltersProps {
  value: FilterFields;
  senders: Person[];
  onChange: (value: FilterFields) => void;
}

export function AllSendsFilters({ value, senders, onChange }: AllSendsFiltersProps) {
  const labels = t.sends.filter;
  const set = (change: Partial<FilterFields>) => onChange({ ...value, ...change });
  const options = [
    { value: '', label: t.common.all },
    ...senders.map((sender) => ({ value: sender.id, label: personName(sender) })),
  ];

  return (
    <Cluster gap={3}>
      <Select
        label={labels.author}
        value={value.senderId}
        options={options}
        onChange={(senderId) => set({ senderId })}
      />
      <Input
        type="date"
        label={labels.from}
        value={value.from}
        onChange={(event) => set({ from: event.target.value })}
      />
      <Input
        type="date"
        label={labels.to}
        value={value.to}
        onChange={(event) => set({ to: event.target.value })}
      />
      <Input
        label={labels.query}
        value={value.query}
        maxLength={200}
        onChange={(event) => set({ query: event.target.value })}
      />
    </Cluster>
  );
}
