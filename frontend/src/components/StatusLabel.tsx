import type { CaseState, VerdictKind } from "../api/types";

const LABELS: Record<string, { text: string; dot: string }> = {
  new: { text: "New", dot: "bg-navy" },
  running: { text: "Checking", dot: "bg-ink-3" },
  refund: { text: "Refund suggested", dot: "bg-ok" },
  exception: { text: "Your call", dot: "bg-terracotta" },
  decline: { text: "No refund suggested", dot: "bg-ink-3" },
  manual: { text: "Needs review", dot: "bg-terracotta" },
  not_refund: { text: "Other topic", dot: "bg-ink-3" },
  done: { text: "Closed", dot: "bg-ink-3" },
};

export function StatusLabel({ state, verdict }: { state: CaseState; verdict?: VerdictKind }) {
  const key =
    state === "new" || state === "running" || state === "done" ? state : (verdict ?? "manual");
  const { text, dot } = LABELS[key];
  return (
    <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-ink-2">
      <span className={`size-1.5 rounded-full ${dot}`} aria-hidden />
      {text}
    </span>
  );
}

const PILLS: Record<string, { text: string; cls: string; next: string }> = {
  new: { text: "New", cls: "bg-navy/10 text-navy", next: "Ask the assistant to check it" },
  running: { text: "Checking", cls: "bg-clay text-ink-2", next: "Wait a few seconds" },
  refund: {
    text: "Refund suggested",
    cls: "bg-ok-tint text-ok",
    next: "Review the draft and send",
  },
  exception: {
    text: "Your call",
    cls: "bg-terracotta-tint text-terracotta",
    next: "Decide: refund as an exception or not",
  },
  decline: {
    text: "No refund suggested",
    cls: "bg-clay text-ink-2",
    next: "Review the draft and send",
  },
  manual: {
    text: "Needs review",
    cls: "bg-terracotta-tint text-terracotta",
    next: "Read the reason and reply yourself",
  },
  not_refund: {
    text: "Other topic",
    cls: "bg-clay text-ink-2",
    next: "Reply or pass it to the right team",
  },
  done: { text: "Closed", cls: "bg-ok-tint text-ok", next: "Nothing left to do" },
};

const pillKey = (state: CaseState, verdict?: VerdictKind) =>
  state === "new" || state === "running" || state === "done" ? state : (verdict ?? "manual");

export function StatusPill({ state, verdict }: { state: CaseState; verdict?: VerdictKind }) {
  const p = PILLS[pillKey(state, verdict)];
  return (
    <span className={`inline-flex rounded-full px-2.5 py-0.5 text-[12.5px] font-semibold ${p.cls}`}>
      {p.text}
    </span>
  );
}

export const nextStep = (state: CaseState, verdict?: VerdictKind) =>
  PILLS[pillKey(state, verdict)].next;
