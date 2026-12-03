import {
  AppShell,
  AppShellActions,
  AppShellBrand,
  AppShellUser,
  Banner,
  Sidebar,
  Spinner,
} from '@universityrt/ui-kit';
import { useState } from 'react';
import { fetchApprovalCounts } from './api/approvals';
import { ApiError } from './api/client';
import { fetchDevState } from './api/dev';
import { ActivationForm } from './components/ActivationForm';
import { DevRoleSwitcher } from './components/DevRoleSwitcher';
import { Workspace } from './components/Workspace';
import { useAsync, useReload } from './hooks/useAsync';
import { useHashRoute } from './hooks/useHashRoute';
import type { Route } from './hooks/useHashRoute';
import { useMe } from './hooks/useMe';
import { errorMessage, t } from './i18n';
import { isFullWidth, menuFor, visibleRoute } from './navigation';

const NOT_ACTIVATED = 'not_activated';

export function App() {
  const [version, reload] = useReload();
  const state = useMe(version);
  const [route, navigate, params] = useHashRoute();
  // Ручной выбор ширины меню действует только в том разделе, где сделан.
  const [choice, setChoice] = useState<{
    route: Route;
    collapsed: boolean;
  } | null>(null);
  const user = state.status === 'ready' ? state.data : null;
  // Только в dev-режиме бэкенд отвечает; в проде запрос падает, и переключателя нет.
  const dev = useAsync(fetchDevState, []);
  const needsActivation =
    state.status === 'error' &&
    state.error instanceof ApiError &&
    state.error.code === NOT_ACTIVATED;

  const current = user ? visibleRoute(route, user.role) : route;
  const [approvalsVersion, reloadApprovals] = useReload();
  const counts = useAsync(fetchApprovalCounts, [current, approvalsVersion]);
  const waiting = counts.status === 'ready' ? counts.data.incoming + counts.data.outgoing : 0;
  const collapsed = choice?.route === current ? choice.collapsed : isFullWidth(current);

  const open = (id: string) => {
    setChoice(null);
    navigate(id as Route);
  };

  return (
    <AppShell
      collapsed={user !== null && collapsed}
      side={
        user && (
          <Sidebar
            aria-label={t.nav.label}
            brand={<span className="brand-text">{t.appName}</span>}
            groups={menuFor(user.role, { approvals: waiting })}
            activeId={current}
            onSelect={open}
            collapsed={collapsed}
            onToggleCollapse={() => setChoice({ route: current, collapsed: !collapsed })}
          />
        )
      }
      header={
        <>
          <AppShellBrand>{t.appName}</AppShellBrand>
          {user && (
            <AppShellActions>
              {dev.status === 'ready' && <DevRoleSwitcher state={dev.data} />}
              <AppShellUser
                name={user.displayName ?? user.email ?? t.home.unnamed}
                role={t.roles[user.role]}
                interactive={false}
              />
            </AppShellActions>
          )}
        </>
      }
    >
      {state.status === 'loading' && <Spinner aria-label={t.common.loading} />}
      {needsActivation && <ActivationForm onActivated={reload} />}
      {state.status === 'error' && !needsActivation && (
        <Banner tone="error" title={errorMessage(state.error)} />
      )}
      {user && <Workspace
          user={user}
          route={current}
          params={params}
          onNavigate={navigate}
          onApprovalsChanged={reloadApprovals}
        />}
    </AppShell>
  );
}
