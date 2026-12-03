import { Button, Cluster, ColorPicker, Input, Select, Text } from '@universityrt/ui-kit';
import { t } from '../../i18n';
import type { BlockField, FieldValue } from '../../i18n/blockSchema';

const UNSET = 'unset';

interface DefaultFieldProps {
  /** Название блока: входит в имя поля для программ чтения с экрана. */
  blockLabel: string;
  field: BlockField;
  value: FieldValue | undefined;
  /** undefined — убрать своё значение, действует значение редактора. */
  onChange: (value: FieldValue | undefined) => void;
}

/** Одно значение по умолчанию: пустое поле означает «как в редакторе». */
export function DefaultField({ blockLabel, field, value, onChange }: DefaultFieldProps) {
  const name = `${blockLabel}: ${field.label}`;
  const form = t.admin.audiences.form;

  if (field.type === 'range') {
    return (
      <Input
        label={field.label}
        aria-label={name}
        hint={`${field.min}–${field.max} ${field.unit}`}
        type="number"
        min={field.min}
        max={field.max}
        step={field.step}
        placeholder={form.unset}
        value={value === undefined ? '' : String(value)}
        onChange={(event) => {
          const text = event.target.value;
          onChange(text === '' ? undefined : Number(text));
        }}
      />
    );
  }

  if (field.type === 'select') {
    const options = [
      { value: UNSET, label: form.unset },
      ...field.options.map((option) => ({ value: String(option.value), label: option.label })),
    ];
    return (
      <Select
        label={field.label}
        options={options}
        value={value === undefined ? UNSET : String(value)}
        onChange={(chosen) =>
          onChange(field.options.find((option) => String(option.value) === chosen)?.value)
        }
      />
    );
  }

  const current = typeof value === 'string' ? value : undefined;
  return (
    <Cluster gap={3}>
      <Text>{field.label}</Text>
      <ColorPicker
        aria-label={name}
        value={current ?? 'transparent'}
        valueLabel={current ?? form.unset}
        onChange={onChange}
      />
      {current !== undefined && (
        <Button
          type="button"
          size="s"
          variant="ghost"
          aria-label={`${form.reset}: ${name}`}
          onClick={() => onChange(undefined)}
        >
          {form.reset}
        </Button>
      )}
    </Cluster>
  );
}
