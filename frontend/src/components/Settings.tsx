import {
  Banner,
  Skeleton,
  Stack,
} from '@universityrt/ui-kit';
import { useMemo } from 'react';
import type { Me } from '../api/me';
import { useAsync } from '../hooks/useAsync';
import { errorMessage, t } from '../i18n';
import { createMailSettingsApi } from '../sends/mailSettings';
import type { MailSettingsApi } from '../sends/mailSettings';
import { MailForm } from './MailForm';

interface SettingsProps {
  user: Pick<Me, 'id'>;
  api?: MailSettingsApi;
}

export function Settings({ user, api }: SettingsProps) {
  const mail = useMemo(() => api ?? createMailSettingsApi(user.id), [api, user.id]);
  const state = useAsync(mail.load, [mail]);

  if (state.status === 'loading') return <Skeleton aria-label={t.common.loading} />;
  if (state.status === 'error') return <Banner tone="error" title={errorMessage(state.error)} />;
  return (
    <Stack gap={4}>
      <Banner tone="info" title={t.settings.storageTitle}>
        {t.settings.storageHint}
      </Banner>
      <MailForm initial={state.data} api={mail} />
    </Stack>
  );
}
