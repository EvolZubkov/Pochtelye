import { apiGet, apiSend } from './client';

export type ApprovalStatus = 'pending' | 'revision' | 'approved' | 'rejected' | 'withdrawn';
export type Verdict = Exclude<ApprovalStatus, 'pending' | 'withdrawn'>;
export type ApprovalBox = 'incoming' | 'outgoing';

/** Замечание к месту письма; blockId null: к письму в целом. */
export interface ApprovalNote {
  blockId: number | null;
  block: string;
  text: string;
}

export interface Approval {
  id: string;
  templateId: string;
  templateName: string;
  requesterName: string | null;
  approverName: string | null;
  message: string;
  status: ApprovalStatus;
  comment: string;
  notes: ApprovalNote[];
  createdAt: string;
  decidedAt: string | null;
  /** Видел ли просящий решение. */
  seen: boolean;
}

export interface Approver {
  id: string;
  name: string | null;
}

export interface ApprovalCounts {
  /** Ждут моего решения. */
  incoming: number;
  /** Мои запросы с ответом, который я ещё не видел: всего и по видам. */
  outgoing: number;
  approved: number;
  revision: number;
  rejected: number;
}

export interface ApprovalDraft {
  name: string;
  category: string;
  blocks: unknown[];
  preview?: string | null;
  /** Свой личный шаблон, открытый в редакторе: согласуется он сам. */
  templateId?: string | null;
}

export const fetchApprovers = (): Promise<Approver[]> =>
  apiGet<Approver[]>('/api/approvals/approvers');

export const fetchApprovals = (box: ApprovalBox): Promise<Approval[]> =>
  apiGet<Approval[]>(`/api/approvals?box=${box}`);

export const fetchApprovalCounts = (): Promise<ApprovalCounts> =>
  apiGet<ApprovalCounts>('/api/approvals/counts');

export const requestApproval = (
  approverId: string,
  message: string,
  template: ApprovalDraft,
): Promise<Approval> => {
  const { templateId, ...letter } = template;
  return apiSend('POST', '/api/approvals', { approverId, message, templateId, template: letter });
};

export const decideApproval = (id: string, status: Verdict, comment: string): Promise<Approval> =>
  apiSend('POST', `/api/approvals/${encodeURIComponent(id)}/decide`, { status, comment });

/** Забрать свой запрос: он закрывается без решения. */
export const withdrawApproval = (id: string): Promise<Approval> =>
  apiSend('POST', `/api/approvals/${encodeURIComponent(id)}/withdraw`);

export const markApprovalsSeen = (status: Verdict): Promise<unknown> =>
  apiSend('POST', `/api/approvals/seen?status=${status}`);
