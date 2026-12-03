/**
 * Действия над отложенными письмами, которым нужен пароль почты: сверка статуса, отмена,
 * изменение. Письмо ждёт в «Исходящих» автора, поэтому сервер выполняет их только с паролем
 * из браузера.
 */
import { ApiError } from '../api/client';
import type { SendItem } from '../api/sends';
import {
  cancelScheduled,
  refreshScheduled,
  scheduledLetter,
  updateScheduledLetter,
} from '../api/mail';
import type { ConnectionRequest, RefreshResult, ScheduledChanges, ScheduledLetter } from '../api/mail';
import { createEditorMailHook } from './editorMail';
import type { EditorMailHook } from './editorMail';

export interface MailActions {
  refresh: () => Promise<RefreshResult>;
  cancel: (job: SendItem) => Promise<void>;
  /** Письмо так, как оно лежит в «Исходящих». */
  details: (job: SendItem) => Promise<ScheduledLetter>;
  update: (job: SendItem, changes: ScheduledChanges) => Promise<void>;
  /** Открывает редактор, чтобы изменить текст письма. */
  editText: (job: SendItem) => void;
}

export interface MailApi {
  refresh: typeof refreshScheduled;
  cancel: typeof cancelScheduled;
  details: typeof scheduledLetter;
  update: typeof updateScheduledLetter;
}

const NOT_CONFIGURED = 'mail_not_configured';
const DEFAULT_API: MailApi = {
  refresh: refreshScheduled,
  cancel: cancelScheduled,
  details: scheduledLetter,
  update: updateScheduledLetter,
};

export function createMailActions(
  userId: string,
  editText: (job: SendItem) => void,
  hook: EditorMailHook = createEditorMailHook(userId),
  api: MailApi = DEFAULT_API,
): MailActions {
  const connection = async (): Promise<ConnectionRequest> => {
    const saved = await hook.connection();
    if (!saved) throw new ApiError(NOT_CONFIGURED, NOT_CONFIGURED, 0);
    const { server, login, password, email } = saved;
    return { server, login, password, email };
  };

  return {
    refresh: async () => api.refresh(await connection()),
    cancel: async (job) => {
      await api.cancel(job.id, await connection());
    },
    details: async (job) => api.details(job.id, await connection()),
    update: async (job, changes) => {
      await api.update(job.id, await connection(), changes);
    },
    editText,
  };
}
