import { Banner } from '@universityrt/ui-kit';
import { useEffect, useState } from 'react';
import type { ApprovalDraft } from '../../api/approvals';
import { t } from '../../i18n';
import { ApprovalRequestModal } from './ApprovalRequestModal';

declare global {
  interface Window {
    /** Кнопка «На согласование» редактора (bridge.js) открывает наше окно запроса. */
    pochtelyeApproval?: (draft: ApprovalDraft) => void;
  }
}

/** Принимает письмо из редактора и спрашивает, кому отдать его на согласование. */
export function EditorApproval() {
  const [draft, setDraft] = useState<ApprovalDraft | null>(null);
  const [sent, setSent] = useState(false);

  useEffect(() => {
    window.pochtelyeApproval = (next) => {
      setSent(false);
      // Копия из рамки редактора: объекты другого окна не держим.
      setDraft(JSON.parse(JSON.stringify(next)) as ApprovalDraft);
    };
    return () => {
      delete window.pochtelyeApproval;
    };
  }, []);

  return (
    <>
      {sent && <Banner tone="success" title={t.approvals.sent} />}
      {draft && (
        <ApprovalRequestModal
          draft={draft}
          onClose={() => setDraft(null)}
          onSent={() => {
            setDraft(null);
            setSent(true);
          }}
        />
      )}
    </>
  );
}
