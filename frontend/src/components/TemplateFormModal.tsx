import {
  Banner,
  Button,
  Checkbox,
  Input,
  Modal,
  SegmentedControl,
  Stack,
} from "@universityrt/ui-kit";
import { useId, useState } from "react";
import type { FormEvent } from "react";
import { fetchAudiences } from "../api/admin";
import {
  createTemplate,
  fetchTemplate,
  updateTemplate,
} from "../api/templates";
import type { TemplateScope, TemplateSummary } from "../api/templates";
import { useAsync } from "../hooks/useAsync";
import { errorMessage, t } from "../i18n";

const NAME_MAX = 200;
const CATEGORY_MAX = 100;

interface TemplateFormModalProps {
  mode: "change" | "copy";
  template: TemplateSummary;
  /** Существующие категории: подсказки в поле. */
  categories: string[];
  /** Копию для всех может сделать только администратор. */
  canShare: boolean;
  /** Выбор аудиторий общего шаблона: администратор; редактору шаблон достаётся его аудитории. */
  canPickAudiences?: boolean;
  onClose: () => void;
  onSaved: () => void;
}

const SCOPES: { value: TemplateScope; label: string }[] = [
  { value: "personal", label: t.templates.copyScopes.personal },
  { value: "shared", label: t.templates.copyScopes.shared },
];

/** Название и категория шаблона: правка существующего или параметры копии. */
export function TemplateFormModal(props: TemplateFormModalProps) {
  const {
    mode,
    template,
    categories,
    canShare,
    canPickAudiences = false,
    onClose,
    onSaved,
  } = props;
  const isCopy = mode === "copy";
  const initialName = isCopy
    ? t.templates.copyName(template.name)
    : template.name;
  const [name, setName] = useState(initialName.slice(0, NAME_MAX));
  const [category, setCategory] = useState(template.category);
  const [scope, setScope] = useState<TemplateScope>("personal");
  const [audienceIds, setAudienceIds] = useState<string[]>(
    template.audienceIds ?? [],
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const formId = useId();
  const listId = useId();

  const targetScope = isCopy ? scope : template.scope;
  const pickAudiences = canPickAudiences && targetScope === "shared";
  const audiences = useAsync(
    () => (pickAudiences ? fetchAudiences() : Promise.resolve([])),
    [pickAudiences],
  );

  const toggleAudience = (id: string, on: boolean) =>
    setAudienceIds((ids) =>
      on ? [...ids, id] : ids.filter((item) => item !== id),
    );

  const save = async () => {
    const values = { name: name.trim(), category: category.trim() };
    const audience = pickAudiences ? { audienceIds } : {};
    if (!isCopy) return updateTemplate(template.id, { ...values, ...audience });
    const { blocks, preview } = await fetchTemplate(template.id);
    return createTemplate({ ...values, scope, blocks, preview, ...audience });
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await save();
      onSaved();
    } catch (failure) {
      setError(failure);
      setPending(false);
    }
  };

  return (
    <Modal
      open
      title={isCopy ? t.templates.copyTitle : t.templates.changeTitle}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={pending}>
            {t.common.cancel}
          </Button>
          <Button
            type="submit"
            form={formId}
            loading={pending}
            disabled={name.trim() === ""}
          >
            {isCopy ? t.templates.copy : t.common.save}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit}>
        <Stack gap={3}>
          <Input
            label={t.templates.name}
            value={name}
            maxLength={NAME_MAX}
            onChange={(event) => setName(event.target.value)}
            required
            fullWidth
          />
          <Input
            label={t.templates.category}
            hint={t.templates.categoryHint}
            value={category}
            maxLength={CATEGORY_MAX}
            list={listId}
            onChange={(event) => setCategory(event.target.value)}
            fullWidth
          />
          <datalist id={listId}>
            {categories.map((item) => (
              <option key={item} value={item} />
            ))}
          </datalist>
          {isCopy && canShare && (
            <SegmentedControl<TemplateScope>
              aria-label={t.templates.copyScope}
              items={SCOPES}
              value={scope}
              onChange={setScope}
            />
          )}
          {pickAudiences && audiences.status === "ready" && (
            <Stack gap={1} role="group" aria-label={t.templates.audiences}>
              <span>{t.templates.audiences}</span>
              {audiences.data.map((audience) => (
                <Checkbox
                  key={audience.id}
                  label={audience.name}
                  checked={audienceIds.includes(audience.id)}
                  onChange={(event) =>
                    toggleAudience(audience.id, event.target.checked)
                  }
                />
              ))}
              <span>{t.templates.audiencesHint}</span>
            </Stack>
          )}
          {error !== null && (
            <Banner tone="error" title={errorMessage(error)} />
          )}
        </Stack>
      </form>
    </Modal>
  );
}
