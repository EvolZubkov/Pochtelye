import { Banner, Button, Card, CardBody, Heading } from '@universityrt/ui-kit';
import { sendsApi } from '../../api/sends';
import { formatDateTime } from '../../format';
import { useAsync } from '../../hooks/useAsync';
import { errorMessage, t } from '../../i18n';

const SHOWN = 3;

/** Ближайшие запланированные письма и встречи. Массовые рассылки здесь не показываются. */
export function UpcomingSends({ onShowAll }: { onShowAll: () => void }) {
  const state = useAsync(() => sendsApi.list('queue', 1));
  if (state.status === 'loading') return null;
  if (state.status === 'error') return <Banner tone="error" title={errorMessage(state.error)} />;

  // Очередь приходит упорядоченной: ближайшие первыми.
  const upcoming = state.data.items
    .filter((job) => job.kind !== 'bulk' && job.status === 'scheduled')
    .slice(0, SHOWN);

  return (
    <Card>
      <CardBody>
        <Heading level={2}>{t.home.upcoming}</Heading>
        {upcoming.length === 0 && <p>{t.home.noUpcoming}</p>}
        <ul>
          {upcoming.map((job) => (
            <li key={job.id}>
              <span>{job.subject}</span>: {formatDateTime(job.sendAt)}
            </li>
          ))}
        </ul>
        <Button variant="secondary" size="s" onClick={onShowAll}>
          {t.home.allSends}
        </Button>
      </CardBody>
    </Card>
  );
}
