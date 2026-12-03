import {
  Banner,
  Chip,
  Cluster,
  EmptyState,
  SearchField,
  SegmentedControl,
  Skeleton,
  Stack,
} from '@universityrt/ui-kit';
import { useState } from 'react';
import { deleteTemplate, fetchTemplates } from '../api/templates';
import type { TemplateSummary } from '../api/templates';
import { useAsync, useReload } from '../hooks/useAsync';
import { errorMessage, t } from '../i18n';
import { NO_FILTER, categoriesOf, filterTemplates } from '../templateFilter';
import type { OwnerFilter, TemplateFilter } from '../templateFilter';
import { canChangeTemplate, canCopyTemplate } from '../templateRights';
import type { TemplateUser } from '../templateRights';
import { ConfirmModal } from './ConfirmModal';
import { TemplateFormModal } from './TemplateFormModal';
import { TemplateGrid } from './TemplateGrid';
import type { TemplateAction } from './TemplateGrid';
import { canBuild, isManager } from '../api/me';
import { TemplatePreviewModal } from './TemplatePreviewModal';
import { ThumbnailBackfill } from './ThumbnailBackfill';

interface TemplatesProps {
  user: TemplateUser;
  onOpen: (template: TemplateSummary) => void;
}

const OWNERS: { value: OwnerFilter; label: string }[] = [
  { value: 'all', label: t.templates.owners.all },
  { value: 'shared', label: t.templates.owners.shared },
  { value: 'personal', label: t.templates.owners.personal },
];

interface Dialog {
  action: TemplateAction;
  template: TemplateSummary;
}

export function Templates({ user, onOpen }: TemplatesProps) {
  const [version, reload] = useReload();
  const state = useAsync(fetchTemplates, [version]);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [filter, setFilter] = useState<TemplateFilter>(NO_FILTER);

  if (state.status === 'loading') return <Skeleton aria-label={t.common.loading} />;
  if (state.status === 'error') return <Banner tone="error" title={errorMessage(state.error)} />;

  const { items } = state.data;
  if (items.length === 0) {
    return <EmptyState title={t.templates.emptyTitle} description={t.templates.emptyHint} />;
  }
  const found = filterTemplates(items, filter);
  const change = (part: Partial<TemplateFilter>) => setFilter({ ...filter, ...part });
  const close = () => setDialog(null);
  const done = () => {
    close();
    reload();
  };

  return (
    <Stack gap={4}>
      <Cluster gap={3}>
        <SearchField
          value={filter.text}
          onChange={(event) => change({ text: event.target.value })}
          placeholder={t.templates.searchPlaceholder}
          aria-label={t.common.search}
        />
        <SegmentedControl<OwnerFilter>
          aria-label={t.templates.ownersLabel}
          items={OWNERS}
          value={filter.owner}
          onChange={(owner) => change({ owner })}
        />
      </Cluster>
      <Cluster gap={2}>
        <Chip selected={filter.category === null} onClick={() => change({ category: null })}>
          {t.templates.allCategories}
        </Chip>
        {categoriesOf(items).map((category) => (
          <Chip
            key={category}
            selected={filter.category === category}
            onClick={() => change({ category })}
          >
            {category || t.templates.uncategorized}
          </Chip>
        ))}
      </Cluster>
      {found.length === 0 ? (
        <EmptyState title={t.templates.nothingFound} />
      ) : (
        <TemplateGrid
          items={found}
          onOpen={onOpen}
          actions={{
            run: (action, template) => setDialog({ action, template }),
            canChange: (template) => canChangeTemplate(user, template),
            canCopy: canCopyTemplate(user),
          }}
        />
      )}

      <ThumbnailBackfill
        ids={items
          .filter((item) => !item.preview && canChangeTemplate(user, item))
          .map((item) => item.id)}
        onSaved={reload}
      />

      {dialog?.action === 'preview' && (
        <TemplatePreviewModal template={dialog.template} onClose={close} onOpen={onOpen} />
      )}
      {(dialog?.action === 'change' || dialog?.action === 'copy') && (
        <TemplateFormModal
          mode={dialog.action}
          template={dialog.template}
          categories={categoriesOf(items).filter(Boolean)}
          canShare={canBuild(user.role)}
          canPickAudiences={isManager(user.role)}
          onClose={close}
          onSaved={done}
        />
      )}
      {dialog?.action === 'delete' && (
        <ConfirmModal
          title={t.templates.deleteTitle}
          text={`${dialog.template.name}. ${t.templates.deleteText}`}
          onClose={close}
          onConfirm={async () => {
            await deleteTemplate(dialog.template.id);
            done();
          }}
        />
      )}
    </Stack>
  );
}
