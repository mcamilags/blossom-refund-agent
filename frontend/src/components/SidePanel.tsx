import { useState } from "react";
import { useRunCase } from "../api/hooks";
import type { CaseDetail, Check } from "../api/types";
import { day, money, tinyMoney, when } from "../lib/format";
import { Chevron, ResultIcon } from "./Icons";
import { StatusPill } from "./StatusLabel";

export function SidePanel({ c }: { c: CaseDetail }) {
  return (
    <div className="flex flex-col gap-3 p-3">
      <Assistant c={c} />
      {c.day && (
        <Card title={`Activity on ${day(c.day[0].date)}`} aside="In processing order">
          <ol className="flex flex-col">
            {c.day.map((p) => (
              <li
                key={p.order}
                className={`grid grid-cols-[20px_minmax(0,1fr)_auto] gap-x-2.5 border-t border-line/70 px-4 py-2 first:border-t-0 ${
                  p.isFee ? "bg-terracotta-tint" : ""
                }`}
              >
                <span className="row-span-2 pt-px text-[12px] font-semibold text-ink-3 tabular">
                  {p.order}
                </span>
                <span
                  className={`truncate ${p.isFee ? "font-semibold" : ""}`}
                  title={p.description}
                >
                  {p.description}
                </span>
                <span className={`text-right font-medium tabular ${p.amount > 0 ? "text-ok" : ""}`}>
                  {money(p.amount, true)}
                </span>
                <span className="text-[12.5px] text-ink-3">Balance after</span>
                <span
                  className={`text-right text-[12.5px] tabular ${p.balanceAfter < 0 ? "font-medium text-terracotta" : "text-ink-3"}`}
                >
                  {money(p.balanceAfter)}
                </span>
              </li>
            ))}
          </ol>
        </Card>
      )}
      {c.pastRefunds && (
        <Card title="Fee refunds" aside="Last 12 months">
          {c.pastRefunds.length === 0 ? (
            <p className="px-4 py-3 text-ink-3">None</p>
          ) : (
            <ul>
              {c.pastRefunds.map((r) => (
                <li
                  key={r.date + r.description}
                  className="grid grid-cols-[48px_minmax(0,1fr)_auto] gap-2 border-t border-line/70 px-4 py-2 first:border-t-0"
                >
                  <span className="text-ink-3 tabular">{day(r.date)}</span>
                  <span className="min-w-0">
                    <span className="block truncate">{r.description}</span>
                    <span className="block truncate text-[12.5px] text-ink-3">{r.accountName}</span>
                  </span>
                  <span className="tabular">{money(r.amount)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      {c.accounts && (
        <Card title="Accounts">
          <ul>
            {c.accounts.map((a) => (
              <li
                key={a.name + a.last4}
                className="flex justify-between gap-3 border-t border-line/70 px-4 py-2 first:border-t-0"
              >
                <span className="truncate">
                  {a.name} <span className="text-ink-3">••{a.last4}</span>
                </span>
                <span className="tabular">{money(a.balance)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {c.history && (
        <Card title="History">
          <ol>
            {c.history.map((h) => (
              <li
                key={h.at + h.what}
                className="border-t border-line/70 px-4 py-2 first:border-t-0"
              >
                <span className="block">
                  <span className="font-medium">{h.who}</span> · {h.what}
                </span>
                <span className="block text-[12.5px] text-ink-3 tabular">{when(h.at)}</span>
                {h.why && <span className="block text-[12.5px] text-ink-3">{h.why}</span>}
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  );
}

function Assistant({ c }: { c: CaseDetail }) {
  const run = useRunCase(c.id);
  const [open, setOpen] = useState<string | null>(null);

  return (
    <section className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_1px_2px_rgba(0,29,61,0.04)]">
      <header className="flex items-center justify-between gap-2 border-b border-line px-4 py-2.5">
        <span className="flex items-center gap-2 text-[13px] font-semibold">
          <span className="size-2 rounded-full bg-terracotta" aria-hidden />
          Assistant
        </span>
        {/* A call to action; once decided there's nothing left to do (the header says so). */}
        {c.run.state === "done" && c.state !== "done" && (
          <StatusPill state={c.state} verdict={c.verdict} />
        )}
      </header>

      {c.run.state === "idle" && (
        <div className="flex flex-col items-start gap-2 p-4">
          <p className="text-ink-2">Not checked yet.</p>
          <button
            type="button"
            onClick={() => run.mutate()}
            disabled={run.isPending}
            className="min-h-9 rounded-lg bg-navy px-4 font-semibold text-white hover:bg-navy-soft disabled:opacity-50"
          >
            Check this request
          </button>
          <p className="text-[12.5px] text-ink-3">It only reads. Nothing moves until you send.</p>
          {run.error && (
            <p role="alert" className="text-bad">
              {run.error.message}
            </p>
          )}
        </div>
      )}

      {c.run.state === "running" && (
        <ol aria-live="polite" className="flex flex-col gap-1.5 p-4">
          {c.run.steps.map((s) => (
            <li
              key={s.label}
              className={`flex items-center gap-2.5 ${s.state === "waiting" ? "text-ink-3" : ""}`}
            >
              <span
                className={`size-1.5 rounded-full ${
                  s.state === "done"
                    ? "bg-ok"
                    : s.state === "running"
                      ? "pulse-dot bg-terracotta"
                      : "bg-line"
                }`}
              />
              {s.label}
            </li>
          ))}
        </ol>
      )}

      {c.run.state === "failed" && (
        <div className="flex flex-col items-start gap-2 p-4">
          <p className="text-ink-2">
            {c.run.error ?? "The check didn't finish. Reply yourself or try again."}
          </p>
          <button
            type="button"
            onClick={() => run.mutate()}
            disabled={run.isPending}
            className="font-semibold underline underline-offset-4 disabled:opacity-50"
          >
            Try again
          </button>
          {run.error && (
            <p role="alert" className="text-bad">
              {run.error.message}
            </p>
          )}
        </div>
      )}

      {c.run.state === "done" && (
        <div className="settle">
          <div className="px-4 pb-3 pt-3.5">
            <p className="text-[18px] font-semibold leading-snug">{c.headline}</p>
            {c.reason && <p className="mt-1 text-ink-2">{c.reason}</p>}
          </div>

          {c.checks && (
            <ul className="border-t border-line">
              {c.checks.map((k) => (
                <CheckRow
                  key={k.key}
                  check={k}
                  open={open === k.key}
                  onToggle={() => setOpen(open === k.key ? null : k.key)}
                />
              ))}
            </ul>
          )}

          {c.policy && (
            <figure className="m-0 border-t border-line bg-[#fafaf9] px-4 py-3">
              <blockquote className="m-0 text-[13.5px]">“{c.policy.quote}”</blockquote>
              <figcaption className="mt-0.5 text-[12.5px] text-ink-3">{c.policy.source}</figcaption>
            </figure>
          )}

          {c.run.cost != null && (
            <p className="border-t border-line px-4 py-2 text-[12px] text-ink-3">
              This check cost {tinyMoney(c.run.cost)}
            </p>
          )}
        </div>
      )}
    </section>
  );
}

/** One check; open it to see what the assistant found. */
function CheckRow({
  check,
  open,
  onToggle,
}: {
  check: Check;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <li className="border-t border-line/70 first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="flex min-h-10 w-full items-center gap-2.5 px-4 py-2 text-left hover:bg-[#fafaf9]"
      >
        <ResultIcon result={check.result} />
        <span className="flex-1">{check.label}</span>
        <span className="text-ink-3">
          <Chevron open={open} />
        </span>
      </button>
      <div
        className={`grid transition-[grid-template-rows] duration-200 ease-out-soft ${open ? "grid-rows-[1fr]" : "grid-rows-[0fr]"}`}
      >
        <p className="overflow-hidden pl-[46px] pr-4 text-[13px] text-ink-2" hidden={!open}>
          <span className="block pb-2.5">{check.detail}</span>
        </p>
      </div>
    </li>
  );
}

function Card({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="overflow-hidden rounded-xl border border-line bg-white">
      <header className="flex items-baseline justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="text-[13px] font-semibold">{title}</h2>
        {aside && <span className="text-[12.5px] text-ink-3">{aside}</span>}
      </header>
      {children}
    </section>
  );
}
