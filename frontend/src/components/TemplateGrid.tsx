import {
  Button,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  Cluster,
  Grid,
  IconButton,
  Stack,
  Tag,
} from '@universityrt/ui-kit';
import { Copy, Eye, Pencil, Trash2 } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { TemplateSummary } from '../api/templates';
import { t } from '../i18n';

export type TemplateAction = 'preview' | 'change' | 'copy' | 'delete';

interface TemplateGridProps {
  items: TemplateSummary[];
  onOpen: (template: TemplateSummary) => void;
  /** Действия над шаблоном; без них (на главной) есть только «Открыть». */
  actions?: {
    run: (action: TemplateAction, template: TemplateSummary) => void;
    canChange: (template: TemplateSummary) => boolean;
    canCopy: boolean;
  };
}

const ICON_SIZE = 18;
/** Пять карточек в ряд: так шаблоны крупнее и не мельтешат. */
const TEMPLATE_COLUMNS = 5;

const ICONS: Record<TemplateAction, LucideIcon> = {
  preview: Eye,
  change: Pencil,
  copy: Copy,
  delete: Trash2,
};

export function TemplateGrid({ items, onOpen, actions }: TemplateGridProps) {
  const actionsFor = (template: TemplateSummary): TemplateAction[] => {
    if (!actions) return [];
    const own = actions.canChange(template);
    const offered: (TemplateAction | false)[] = [
      'preview',
      own && 'change',
      actions.canCopy && 'copy',
      own && 'delete',
    ];
    return offered.filter((action): action is TemplateAction => action !== false);
  };

  return (
    <Grid cols={TEMPLATE_COLUMNS} gap={4} aria-label={t.templates.title}>
      {items.map((template) => (
        <Card key={template.id} className="template-card">
          <CardHeader title={template.name} subtitle={template.category || t.templates.uncategorized} />
          <CardBody>
            <Stack gap={2}>
              <Cluster>
                <Tag>{t.templates.scope[template.scope]}</Tag>
              </Cluster>
              <div className="template-preview">
                {template.preview && (
                  <img src={template.preview} alt={template.name} loading="lazy" />
                )}
              </div>
            </Stack>
          </CardBody>
          <CardFooter>
            <div className="template-actions">
              <Button
                size="s"
                aria-label={`${t.templates.open}: ${template.name}`}
                onClick={() => onOpen(template)}
              >
                {t.templates.open}
              </Button>
              <div className="template-actions-icons">
                {actionsFor(template).map((action) => {
                  const Icon = ICONS[action];
                  return (
                    <IconButton
                      key={action}
                      size="s"
                      icon={<Icon size={ICON_SIZE} aria-hidden />}
                      aria-label={`${t.templates[action]}: ${template.name}`}
                      title={t.templates[action]}
                      onClick={() => actions?.run(action, template)}
                    />
                  );
                })}
              </div>
            </div>
          </CardFooter>
        </Card>
      ))}
    </Grid>
  );
}
