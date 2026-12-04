import { useEffect } from 'react';
import type { ReactNode } from 'react';
import type { Me } from '../api/me';
import type { TemplateSummary } from '../api/templates';
import type { Route } from '../hooks/useHashRoute';
import { t } from '../i18n';
import { AudiencesPanel } from './admin/AudiencesPanel';
import { GroupsPanel } from './admin/GroupsPanel';
import { UsersPanel } from './admin/UsersPanel';
import { Approvals } from './approvals/Approvals';
import { EditorApproval } from './approvals/EditorApproval';
import { EditorFrame } from './EditorFrame';
import { Home } from './Home';
import { Page } from './Page';
import { AllSends } from './sends/AllSends';
import { MySends } from './sends/MySends';
import { Settings } from './Settings';
import { Templates } from './Templates';

interface WorkspaceProps {
  user: Me;
  route: Route;
  params: string;
  onNavigate: (route: Route, params?: string) => void;
  onApprovalsChanged: () => void;
}

type PageRoute = Exclude<Route, 'editor' | 'builder'>;

type PageContext = Pick<WorkspaceProps, 'user' | 'onNavigate' | 'onApprovalsChanged'> & {
  onOpen: (template: TemplateSummary) => void;
};

/** Редактор открывается с текстом отложенного письма (bridge.js читает параметр text). */
const textParams = (id: string) => new URLSearchParams({ text: id }).toString();

/** Редактор открывается для шаблона или письма; шаблоны выбираются только в «Шаблонах». */
const EDITOR_TARGETS = ['template', 'text', 'approval'];
const hasEditorTarget = (params: string) => {
  const search = new URLSearchParams(params);
  return EDITOR_TARGETS.some((key) => search.has(key));
};

function Redirect({ onNavigate }: Pick<WorkspaceProps, 'onNavigate'>) {
  useEffect(() => onNavigate('templates'), [onNavigate]);
  return null;
}

const PAGES: Record<PageRoute, (context: PageContext) => ReactNode> = {
  home: (context) => <Home {...context} />,
  templates: ({ user, onOpen }) => <Templates user={user} onOpen={onOpen} />,
  sends: ({ user, onNavigate }) => (
    <MySends userId={user.id} onEditText={({ id }) => onNavigate('editor', textParams(id))} />
  ),
  approvals: ({ onNavigate, onApprovalsChanged }) => (
    <Approvals
      onOpen={(id, blockId) =>
        onNavigate(
          'editor',
          new URLSearchParams({
            approval: id,
            ...(blockId === undefined ? {} : { note: String(blockId) }),
          }).toString(),
        )
      }
      onChanged={onApprovalsChanged}
    />
  ),
  settings: ({ user }) => <Settings user={user} />,
  'all-sends': ({ user, onNavigate }) => (
    <AllSends userId={user.id} onEditText={({ id }) => onNavigate('editor', textParams(id))} />
  ),
  users: ({ user }) => <UsersPanel actorRole={user.role} />,
  groups: () => <GroupsPanel />,
  audiences: () => <AudiencesPanel />,
};

/** Содержимое выбранного раздела. Редакторы занимают всю область без заголовка. */
export function Workspace({ user, route, params, onNavigate, onApprovalsChanged }: WorkspaceProps) {
  if (route === 'editor' && !hasEditorTarget(params)) return <Redirect onNavigate={onNavigate} />;
  if (route === 'editor' || route === 'builder') {
    return (
      <>
        <EditorApproval />
        <EditorFrame key={`${route}?${params}`} mode={route} params={params} userId={user.id} />
      </>
    );
  }
  const onOpen = ({ id, scope }: TemplateSummary) =>
    onNavigate('editor', new URLSearchParams({ template: id, type: scope }).toString());
  return (
    <Page title={t.nav.items[route]}>
      {PAGES[route]({ user, onNavigate, onOpen, onApprovalsChanged })}
    </Page>
  );
}
