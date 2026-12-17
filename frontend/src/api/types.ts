// The contract between the UI and the FastAPI backend.
// The backend returns exactly these shapes from the endpoints in the brief.

export type CaseState =
  | "new" // not checked yet
  | "running" // the agent is checking it
  | "ready" // checked, waiting for Luis
  | "manual" // the agent stopped and handed it to Luis, with a reason
  | "done"; // Luis decided

export type VerdictKind =
  | "refund" // meets the policy: Luis approves
  | "exception" // a good reason to refund, but outside the policy: Luis's call
  | "decline" // doesn't meet the policy
  | "manual" // the agent couldn't decide
  | "not_refund"; // the message isn't a refund request

export interface CaseSummary {
  id: number;
  memberName: string;
  subject: string;
  preview: string; // first line of the member's message
  receivedAt: string; // ISO
  state: CaseState;
  verdict?: VerdictKind;
  needsSupervisor?: boolean;
}

export type CheckResult = "pass" | "fail" | "unknown";

export interface Check {
  key: string;
  label: string; // what was checked, in plain words
  result: CheckResult;
  detail: string; // what was found
}

export interface Posting {
  order: number;
  date: string; // YYYY-MM-DD
  description: string; // plain description, not the raw core text
  amount: number;
  balanceAfter: number;
  isFee?: boolean;
}

export interface PastRefund {
  date: string;
  description: string;
  amount: number;
  accountName: string;
  counts: boolean; // counts toward the policy limit
}

export interface RunStep {
  label: string;
  state: "waiting" | "running" | "done" | "failed";
}

export interface Decision {
  action: "approve" | "edit" | "reject";
  by: string;
  at: string;
  reply: string;
}

export interface HistoryItem {
  at: string;
  who: string; // "Luis" or "Assistant"
  what: string; // plain words: "Approved a $35.00 refund and sent the reply"
  why?: string;
}

export interface CaseDetail extends Omit<CaseSummary, "preview"> {
  message: { body: string; language: "en" | "es" };
  account?: { name: string; last4: string }; // where a refund would go
  accounts?: { name: string; last4: string; balance: number }[]; // the member's sub-accounts
  run: {
    state: "idle" | "running" | "done" | "failed";
    steps: RunStep[];
    error?: string;
    /** US$, once the run is done. */
    cost?: number | null;
  };
  verdict?: VerdictKind;
  headline?: string; // one sentence Luis reads first
  reason?: string; // why, in one or two sentences
  amount?: number;
  day?: Posting[]; // the day of the fee, in posting order
  pastRefunds?: PastRefund[];
  checks?: Check[];
  policy?: { quote: string; source: string };
  drafts?: { approve: string; reject: string };
  decision?: Decision;
  history?: HistoryItem[]; // who did what and when, oldest first
}

export interface DecisionInput {
  action: "approve" | "edit" | "reject";
  reply: string;
  idempotencyKey: string; // the same key twice → one decision, one refund
}
