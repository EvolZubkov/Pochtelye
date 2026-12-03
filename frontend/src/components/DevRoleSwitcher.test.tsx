import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import * as devApi from '../api/dev';
import { DevRoleSwitcher } from './DevRoleSwitcher';

const STATE = { roles: ['superuser', 'admin', 'editor', 'user'], asRole: null } as const;

describe('DevRoleSwitcher', () => {
  it('logs in as the chosen role and then reloads', async () => {
    const login = vi.spyOn(devApi, 'loginAs').mockResolvedValue({ asRole: 'editor' });
    const onSwitched = vi.fn();
    render(<DevRoleSwitcher state={{ ...STATE, roles: [...STATE.roles] }} onSwitched={onSwitched} />);

    await userEvent.click(screen.getByRole('button', { name: /Войти как/ }));
    await userEvent.click(screen.getByRole('option', { name: 'Редактор' }));

    expect(login).toHaveBeenCalledWith('editor');
    expect(onSwitched).toHaveBeenCalled();
  });

  it('returns to the developer himself', async () => {
    const login = vi.spyOn(devApi, 'loginAs').mockResolvedValue({ asRole: null });
    render(
      <DevRoleSwitcher state={{ roles: [...STATE.roles], asRole: 'admin' }} onSwitched={vi.fn()} />,
    );

    await userEvent.click(screen.getByRole('button', { name: /Войти как/ }));
    await userEvent.click(screen.getByRole('option', { name: 'Я (суперпользователь)' }));

    expect(login).toHaveBeenCalledWith(null);
  });
});
