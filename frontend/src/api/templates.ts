import { apiGet, apiGetPage, apiSend } from './client';
import type { Page } from './client';

export type TemplateScope = 'shared' | 'personal';

export interface TemplateSummary {
  id: string;
  name: string;
  category: string;
  scope: TemplateScope;
  preview: string | null;
  /** Аудитории, которым виден общий шаблон; пусто: всем. */
  audienceIds: string[];
  ownerSub: string;
  createdAt: string;
  updatedAt: string;
}

/** Шаблон вместе с блоками письма. */
export interface Template extends TemplateSummary {
  blocks: unknown[];
}

export type NewTemplate = Pick<Template, 'name' | 'category' | 'scope' | 'blocks' | 'preview'> &
  Partial<Pick<Template, 'audienceIds'>>;

const PAGE_LIMIT = 200;

const urlOf = (id: string): string => `/api/templates/${encodeURIComponent(id)}`;

export const fetchTemplate = (id: string): Promise<Template> => apiGet<Template>(urlOf(id));

export const createTemplate = (input: NewTemplate): Promise<Template> =>
  apiSend<Template>('POST', '/api/templates', input);

export const updateTemplate = (
  id: string,
  changes: Partial<Pick<Template, 'name' | 'category' | 'audienceIds'>>,
): Promise<TemplateSummary> => apiSend<TemplateSummary>('PATCH', urlOf(id), changes);

export const deleteTemplate = (id: string): Promise<{ id: string }> => apiSend('DELETE', urlOf(id));

/** Все доступные шаблоны: поиск и фильтры работают по полному списку. */
export async function fetchTemplates(): Promise<Page<TemplateSummary>> {
  const items: TemplateSummary[] = [];
  for (let page = 1; ; page += 1) {
    const next = await apiGetPage<TemplateSummary>(
      `/api/templates?limit=${PAGE_LIMIT}&page=${page}`,
    );
    items.push(...next.items);
    if (next.items.length === 0 || items.length >= next.total) return { items, total: next.total };
  }
}
