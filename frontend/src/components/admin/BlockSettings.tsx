import { Chip, Cluster, Stack, Switch, Tabs, Text } from '@universityrt/ui-kit';
import type { BlockProfile } from '../../api/admin';
import { t } from '../../i18n';
import { BLOCK_SCHEMA, SECTION_LABELS } from '../../i18n/blockSchema';
import type { BlockSchema, FieldValue } from '../../i18n/blockSchema';
import { withDefault, withToggled } from './blockProfile';
import { DefaultField } from './DefaultField';

const EMPTY_SCHEMA: BlockSchema = { defaults: [], hideable: [], capabilities: [] };

interface BlockSettingsProps {
  type: string;
  label: string;
  block: BlockProfile;
  onChange: (block: BlockProfile) => void;
}

const labelsOfCapabilities: Record<string, string> = t.admin.audiences.capabilities;

function Defaults({ type, label, block, onChange }: BlockSettingsProps) {
  const fields = (BLOCK_SCHEMA[type] ?? EMPTY_SCHEMA).defaults;
  const defaults = (block.defaults ?? {}) as Record<string, FieldValue>;
  return (
    <Stack gap={3}>
      <Text variant="body-s" tone="muted">{t.admin.audiences.form.defaultsHint}</Text>
      {fields.map((field) => (
        <DefaultField
          key={field.key}
          blockLabel={label}
          field={field}
          value={defaults[field.key]}
          onChange={(value) => onChange(withDefault(block, field.key, value))}
        />
      ))}
    </Stack>
  );
}

function Hidden({ type, label, block, onChange }: BlockSettingsProps) {
  const schema = BLOCK_SCHEMA[type] ?? EMPTY_SCHEMA;
  const hidden = (block.hidden ?? []) as string[];
  const nameOf = (key: string) =>
    schema.defaults.find((field) => field.key === key)?.label ?? SECTION_LABELS[key] ?? key;
  return (
    <Stack gap={3}>
      <Text variant="body-s" tone="muted">{t.admin.audiences.form.hiddenHint}</Text>
      <Cluster gap={2}>
        {/* Уже скрытые, но незнакомые ключи тоже показываем, чтобы их можно было вернуть. */}
        {Array.from(new Set([...schema.hideable, ...hidden])).map((key) => (
          <Chip
            key={key}
            type="button"
            aria-label={`${label}: ${t.admin.audiences.form.hide} «${nameOf(key)}»`}
            aria-pressed={hidden.includes(key)}
            selected={hidden.includes(key)}
            onClick={() => onChange(withToggled(block, 'hidden', key))}
          >
            {nameOf(key)}
          </Chip>
        ))}
      </Cluster>
    </Stack>
  );
}

function Capabilities({ type, label, block, onChange }: BlockSettingsProps) {
  const offered = (BLOCK_SCHEMA[type] ?? EMPTY_SCHEMA).capabilities;
  const all = Array.from(new Set([...offered, ...block.capabilities]));
  return (
    <Stack gap={3}>
      {all.map((capability) => (
        <Switch
          key={capability}
          label={labelsOfCapabilities[capability] ?? capability}
          aria-label={`${label}: ${labelsOfCapabilities[capability] ?? capability}`}
          checked={block.capabilities.includes(capability)}
          onChange={() => onChange(withToggled(block, 'capabilities', capability))}
        />
      ))}
    </Stack>
  );
}

/** Вкладки одного блока: значения по умолчанию, скрытые настройки, возможности. */
export function BlockSettings(props: BlockSettingsProps) {
  const schema = BLOCK_SCHEMA[props.type] ?? EMPTY_SCHEMA;
  const tabs = t.admin.audiences.form.tabs;
  const items = [
    schema.defaults.length > 0 && {
      id: 'defaults',
      label: tabs.defaults,
      content: <Defaults {...props} />,
    },
    (schema.hideable.length > 0 || Boolean(props.block.hidden)) && {
      id: 'hidden',
      label: tabs.hidden,
      content: <Hidden {...props} />,
    },
    (schema.capabilities.length > 0 || props.block.capabilities.length > 0) && {
      id: 'capabilities',
      label: tabs.capabilities,
      content: <Capabilities {...props} />,
    },
  ].filter((item) => item !== false);

  if (items.length === 0) return <Text variant="body-s" tone="muted">{t.admin.audiences.form.noSettings}</Text>;
  return <Tabs items={items} listAriaLabel={props.label} />;
}
