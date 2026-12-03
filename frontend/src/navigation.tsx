import type { SidebarGroup } from '@universityrt/ui-kit';
import {
  CheckCheck,
  FileText,
  Hammer,
  House,
  ListChecks,
  Mail,
  Send,
  Settings,
  Tags,
  UserCog,
  Users,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { canBuild, isManager } from './api/me';
import type { Me } from './api/me';
import type { Route } from './hooks/useHashRoute';
import { t } from './i18n';

const ICON_SIZE = 18;

const USER_ROUTES: readonly Route[] = ['home', 'templates', 'sends', 'approvals', 'settings'];
const ADMIN_ROUTES: readonly Route[] = ['builder', 'all-sends', 'users', 'groups', 'audiences'];
/** Редакторам нужна вся ширина окна: меню на них свёрнуто до значков. */
const FULL_WIDTH_ROUTES: readonly Route[] = ['editor', 'builder'];

const ICONS: Record<Route, LucideIcon> = {
  home: House,
  templates: FileText,
  editor: Mail,
  sends: Send,
  approvals: CheckCheck,
  settings: Settings,
  builder: Hammer,
  'all-sends': ListChecks,
  users: Users,
  groups: UserCog,
  audiences: Tags,
};

type Badges = Partial<Record<Route, number>>;

function items(routes: readonly Route[], badges: Badges = {}): SidebarGroup['items'] {
  return routes.map((route) => {
    const Icon = ICONS[route];
    return {
      id: route,
      label: t.nav.items[route],
      icon: <Icon size={ICON_SIZE} aria-hidden />,
      badge: badges[route] || undefined,
    };
  });
}

/** Разделы администратора скрыты от остальных; настоящее право на них проверяет API. */
export function menuFor(role: Me['role'], badges: Badges = {}): SidebarGroup[] {
  if (!isManager(role)) {
    return [{ items: items(canBuild(role) ? [...USER_ROUTES, 'builder'] : USER_ROUTES, badges) }];
  }
  const user: SidebarGroup = { items: items(USER_ROUTES, badges) };
  return [user, { title: t.nav.adminGroup, items: items(ADMIN_ROUTES) }];
}

export function visibleRoute(route: Route, role: Me['role']): Route {
  if (route === 'builder') return canBuild(role) ? route : 'home';
  return ADMIN_ROUTES.includes(route) && !isManager(role) ? 'home' : route;
}

export const isFullWidth = (route: Route): boolean => FULL_WIDTH_ROUTES.includes(route);
