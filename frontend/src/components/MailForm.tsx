import {
  Banner,
  Button,
  Card,
  CardBody,
  Cluster,
  Input,
  Stack,
  Textarea,
} from '@universityrt/ui-kit';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { errorMessage, t } from '../i18n';
import type { MailSettingsApi } from '../sends/mailSettings';
import { parseRecipients } from '../sends/recipients';
import type { SavedAccount } from '../sends/vault';

type Action = 'check' | 'save' | 'forget';

type Result = { ok: string } | { error: unknown } | null;

interface MailFormProps {
  initial: SavedAccount;
  api: MailSettingsApi;
}

export function MailForm({ initial, api }: MailFormProps) {
  const labels = t.settings.form;
  const [server, setServer] = useState(initial.server);
  const [login, setLogin] = useState(initial.login);
  const [email, setEmail] = useState(initial.email);
  const [password, setPassword] = useState('');
  const [addresses, setAddresses] = useState(initial.fromAddresses.join('\n'));
  const [hasPassword, setHasPassword] = useState(initial.hasPassword);
  const [pending, setPending] = useState<Action | null>(null);
  const [result, setResult] = useState<Result>(null);

  const input = () => ({
    server,
    login,
    email,
    password,
    fromAddresses: parseRecipients(addresses),
  });

  const run = async (action: Action, work: () => Promise<string>) => {
    setPending(action);
    setResult(null);
    try {
      setResult({ ok: await work() });
    } catch (error) {
      setResult({ error });
    } finally {
      setPending(null);
    }
  };

  const check = () =>
    run('check', async () => {
      await api.check(input());
      return t.settings.connected;
    });

  const save = (event: FormEvent) => {
    event.preventDefault();
    void run('save', async () => {
      const stored = await api.save(input());
      setHasPassword(stored.hasPassword);
      setPassword('');
      return t.settings.saved;
    });
  };

  const forget = () =>
    run('forget', async () => {
      setHasPassword((await api.forget()).hasPassword);
      setPassword('');
      return t.settings.forgotten;
    });

  return (
    <Card>
      <CardBody>
        <form onSubmit={save} noValidate>
          <Stack gap={4}>
            <Input
              label={labels.server}
              hint={labels.serverHint}
              value={server}
              onChange={(event) => setServer(event.target.value)}
              fullWidth
            />
            <Input
              label={labels.login}
              hint={labels.loginHint}
              value={login}
              onChange={(event) => setLogin(event.target.value)}
              autoComplete="off"
              fullWidth
            />
            <Input
              type="password"
              label={labels.password}
              hint={hasPassword ? labels.passwordKept : undefined}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="new-password"
              fullWidth
            />
            <Input
              type="email"
              label={labels.email}
              hint={labels.emailHint}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              fullWidth
            />
            <Textarea
              label={labels.from}
              hint={labels.fromHint}
              value={addresses}
              onChange={(event) => setAddresses(event.target.value)}
              rows={3}
              fullWidth
            />
            {result && 'error' in result && (
              <Banner tone="error" title={errorMessage(result.error)} />
            )}
            {result && 'ok' in result && <Banner tone="success" title={result.ok} />}
            <Cluster gap={3}>
              <Button type="submit" loading={pending === 'save'} disabled={pending !== null}>
                {t.common.save}
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={check}
                loading={pending === 'check'}
                disabled={pending !== null}
              >
                {t.settings.check}
              </Button>
              {hasPassword && (
                <Button type="button" variant="ghost" onClick={forget} disabled={pending !== null}>
                  {t.settings.forget}
                </Button>
              )}
            </Cluster>
          </Stack>
        </form>
      </CardBody>
    </Card>
  );
}
