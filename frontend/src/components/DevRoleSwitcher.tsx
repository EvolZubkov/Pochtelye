import { Select } from "@universityrt/ui-kit";
import { loginAs } from "../api/dev";
import type { DevState } from "../api/dev";
import type { Role } from "../api/me";
import { t } from "../i18n";

const SELF = "self";

interface DevRoleSwitcherProps {
  state: DevState;
  /** После переключения страницу нужно перечитать целиком: у каждой роли свои меню и данные. */
  onSwitched?: () => void;
}

/** Только для разработки: «Войти как» тестовым пользователем с выбранной ролью. */
export function DevRoleSwitcher({
  state,
  onSwitched = () => window.location.reload(),
}: DevRoleSwitcherProps) {
  const choose = async (value: string) => {
    await loginAs(value === SELF ? null : (value as Role));
    onSwitched();
  };

  return (
    <Select
      label={t.dev.loginAs}
      value={state.asRole ?? SELF}
      onChange={choose}
      options={[
        { value: SELF, label: t.dev.self },
        ...state.roles.map((role) => ({ value: role, label: t.roles[role] })),
      ]}
    />
  );
}
