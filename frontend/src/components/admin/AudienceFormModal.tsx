import {
  Accordion,
  AccordionItem,
  Banner,
  Button,
  Cluster,
  Input,
  Modal,
  Stack,
  Switch,
  Tag,
  Text,
} from '@universityrt/ui-kit';
import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { createAudience, updateAudience } from '../../api/admin';
import type { Audience, AudienceProfile, BlockProfile } from '../../api/admin';
import { errorMessage, t } from '../../i18n';
import { BlockSettings } from './BlockSettings';

const BLOCK_TYPES = [
  'banner',
  'text',
  'heading',
  'button',
  'list',
  'expert',
  'important',
  'divider',
  'image',
  'spacer',
  'table',
  'canvas',
] as const;
const FEATURES = ['bulk_mail', 'exchange_send'] as const;

interface AudienceFormModalProps {
  /** Аудитория для правки; без неё форма создаёт новую на основе `template`. */
  audience?: Audience;
  template?: AudienceProfile;
  onClose: () => void;
  onSaved: () => void;
}

const blockOf = (profile: AudienceProfile, type: string): BlockProfile =>
  profile.blocks[type] ?? { enabled: true, capabilities: [] };

/** Неизвестные ключи профиля сохраняются: форма меняет только свои. */
function withBlock(profile: AudienceProfile, type: string, block: BlockProfile): AudienceProfile {
  return { ...profile, blocks: { ...profile.blocks, [type]: block } };
}

export function AudienceFormModal({ audience, template, onClose, onSaved }: AudienceFormModalProps) {
  const [name, setName] = useState(audience?.name ?? '');
  const [isDefault, setIsDefault] = useState(audience?.isDefault ?? false);
  const [profile, setProfile] = useState<AudienceProfile>(
    audience?.profile ?? template ?? { blocks: {} },
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [openBlock, setOpenBlock] = useState('');
  const formId = useId();

  const setFeature = (feature: string, on: boolean) =>
    setProfile({ ...profile, features: { ...profile.features, [feature]: on } });

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const input = { name: name.trim(), profile, isDefault };
      if (audience) await updateAudience(audience.id, input);
      else await createAudience(input);
      onSaved();
    } catch (failure) {
      setError(failure);
      setPending(false);
    }
  };

  const labels = t.admin.audiences;
  return (
    <Modal
      open
      size="l"
      title={audience ? labels.form.editTitle : labels.form.createTitle}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" type="button" onClick={onClose} disabled={pending}>
            {t.common.cancel}
          </Button>
          <Button type="submit" form={formId} loading={pending} disabled={name.trim() === ''}>
            {t.common.save}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit}>
        <Stack gap={4}>
          <Input
            label={labels.form.name}
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
            fullWidth
          />
          <Switch
            label={labels.form.isDefault}
            checked={isDefault}
            disabled={audience?.isDefault}
            onChange={(event) => setIsDefault(event.target.checked)}
          />

          <Stack gap={2}>
            <Text weight="semibold">{labels.form.features}</Text>
            <Cluster gap={4}>
              {FEATURES.map((feature) => (
                <Switch
                  key={feature}
                  label={labels.features[feature]}
                  checked={profile.features?.[feature] ?? false}
                  onChange={(event) => setFeature(feature, event.target.checked)}
                />
              ))}
            </Cluster>
          </Stack>

          <Input
            label={labels.form.contentPadding}
            type="number"
            min={0}
            max={200}
            value={profile.contentPadding ?? ''}
            onChange={(event) => {
              const { contentPadding: _removed, ...rest } = profile;
              const text = event.target.value;
              setProfile(text === '' ? rest : { ...rest, contentPadding: Number(text) });
            }}
          />

          <Stack gap={2}>
            <Text weight="semibold">{labels.form.blocks}</Text>
            <Accordion
              type="single"
              value={openBlock}
              onChange={(value) => setOpenBlock(String(value))}
            >
              {BLOCK_TYPES.map((type) => {
                const block = blockOf(profile, type);
                const label = labels.blocks[type];
                const change = (next: BlockProfile) => setProfile(withBlock(profile, type, next));
                return (
                  <AccordionItem
                    key={type}
                    value={type}
                    title={label}
                    tags={block.enabled ? undefined : <Tag>{labels.form.blockOff}</Tag>}
                    actions={
                      <Switch
                        aria-label={label}
                        checked={block.enabled}
                        onChange={(event) => change({ ...block, enabled: event.target.checked })}
                      />
                    }
                  >
                    {openBlock === type && (
                      <BlockSettings type={type} label={label} block={block} onChange={change} />
                    )}
                  </AccordionItem>
                );
              })}
            </Accordion>
          </Stack>

          {error !== null && <Banner tone="error" title={errorMessage(error)} />}
        </Stack>
      </form>
    </Modal>
  );
}
