import { useMemo, useState } from "react";
import { useDecide } from "../api/hooks";
import type { CaseDetail, DecisionInput } from "../api/types";
import { firstName, money, when } from "../lib/format";
import { nextStep, StatusPill } from "./StatusLabel";

export function Conversation({ c }: { c: CaseDetail }) {
  const name = firstName(c.memberName);

  return (
    <div className="flex h-full min-h-0 flex-col bg-white">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-line px-6 py-3.5">
        <div className="flex min-w-0 items-center gap-3">
          <Avatar text={name[0]} />
          <div className="min-w-0">
            <h1 className="truncate text-[16px] font-semibold leading-tight">{c.memberName}</h1>
            <p className="truncate text-[13px] text-ink-3">{c.subject}</p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden text-[13px] text-ink-3 sm:inline">
            Next: {nextStep(c.decision ? "done" : c.state, c.verdict)}
          </span>
          <StatusPill state={c.decision ? "done" : c.state} verdict={c.verdict} />
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto bg-[#fafaf9] px-6 py-6">
        <ol className="flex flex-col gap-5">
          <li className="flex gap-3">
            <Avatar text={name[0]} />
            <div className="max-w-[560px]">
              <p className="text-[12.5px] text-ink-3">
                <span className="font-semibold text-navy">{c.memberName}</span> {when(c.receivedAt)}
              </p>
              <p className="mt-1 rounded-2xl rounded-tl-md border border-line bg-white px-4 py-2.5 text-[15px]">
                {c.message.body}
              </p>
            </div>
          </li>

          {c.decision && (
            <>
              <li className="flex flex-row-reverse gap-3">
                <Avatar text="L" dark />
                <div className="max-w-[560px] text-right">
                  <p className="text-[12.5px] text-ink-3">
                    <span className="font-semibold text-navy">{c.decision.by}</span>{" "}
                    {when(c.decision.at)}
                  </p>
                  <p className="mt-1 whitespace-pre-line rounded-2xl rounded-tr-md bg-navy px-4 py-2.5 text-left text-[15px] text-white">
                    {c.decision.reply}
                  </p>
                </div>
              </li>
              <li className="settle flex items-center gap-3 text-[13px] text-ink-2">
                <span className="h-px flex-1 bg-line" />
                {c.decision.action !== "reject"
                  ? `${c.decision.by} refunded ${money(c.amount ?? 0)} to ${c.account?.name} ••${c.account?.last4}`
                  : `${c.decision.by} closed the conversation without a refund`}
                <span className="h-px flex-1 bg-line" />
              </li>
            </>
          )}
        </ol>
      </div>

      {!c.decision && <Composer key={`${c.id}-${c.run.state}`} c={c} />}
    </div>
  );
}

function Composer({ c }: { c: CaseDetail }) {
  const decide = useDecide(c.id);
  const name = firstName(c.memberName);
  const suggestsRefund = c.verdict === "refund" || c.verdict === "exception";
  const [refund, setRefund] = useState(suggestsRefund);
  const draft = c.drafts ? c.drafts[refund ? "approve" : "reject"] : "";
  const [text, setText] = useState<string | null>(null);
  const reply = text ?? draft;
  // One key per conversation and choice: a double click can't refund twice.
  const key = useMemo(() => crypto.randomUUID(), [c.id, refund]); // eslint-disable-line react-hooks/exhaustive-deps
  const running = c.run.state === "running";
  const canRefund = !!c.drafts && refund;
  const amount = money(c.amount ?? 0).replace(".00", "");

  const send = () => {
    const input: DecisionInput = {
      action: canRefund ? (text !== null && text !== draft ? "edit" : "approve") : "reject",
      reply,
      idempotencyKey: key,
    };
    decide.mutate(input);
  };

  const toggle = () => {
    setRefund(!refund);
    setText(null);
  };

  return (
    <div className="border-t border-line bg-white p-4">
      <div className="overflow-hidden rounded-xl border border-line shadow-[0_1px_2px_rgba(0,29,61,0.04)] focus-within:border-navy/40">
        {c.drafts && (
          <p className="flex items-center gap-1.5 px-4 pt-3 text-[12.5px] text-ink-3">
            <span className="size-1.5 rounded-full bg-terracotta" aria-hidden />
            Drafted by the assistant. You can edit it.
          </p>
        )}
        <textarea
          aria-label={`Reply to ${name}`}
          value={reply}
          onChange={(e) => setText(e.target.value)}
          disabled={running}
          rows={3}
          placeholder={
            running ? "The assistant is checking this request…" : `Write a reply to ${name}`
          }
          className="block w-full resize-none bg-transparent px-4 py-3 text-[15px] leading-relaxed outline-none placeholder:text-ink-3 disabled:cursor-wait"
        />
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 bg-[#fafaf9] px-3 py-2.5">
          <p className="px-1 text-[13px] text-ink-2">
            {canRefund ? (
              <>
                Sends this reply and refunds{" "}
                <strong className="font-semibold text-navy">{amount}</strong> to {c.account?.name}{" "}
                ••{c.account?.last4}
              </>
            ) : (
              "Sends this reply. No money moves."
            )}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {c.drafts && (
              <button
                type="button"
                onClick={toggle}
                className="min-h-9 rounded-lg px-3 font-semibold text-ink-2 hover:bg-clay"
              >
                {refund ? "Send without refund" : `Refund ${amount} instead`}
              </button>
            )}
            <button
              type="button"
              onClick={send}
              disabled={running || decide.isPending || !reply.trim()}
              className="min-h-9 rounded-lg bg-navy px-4 font-semibold text-white hover:bg-navy-soft disabled:cursor-not-allowed disabled:opacity-50"
            >
              {decide.isPending ? "Sending…" : canRefund ? `Refund ${amount} and send` : "Send"}
            </button>
          </div>
        </div>
      </div>
      {decide.error && <p className="mt-2 text-bad">{decide.error.message}</p>}
    </div>
  );
}

function Avatar({ text, dark }: { text: string; dark?: boolean }) {
  return (
    <span
      className={`grid size-8 shrink-0 place-items-center rounded-full text-[12px] font-semibold ${
        dark ? "bg-navy text-white" : "bg-navy/10"
      }`}
    >
      {text}
    </span>
  );
}
