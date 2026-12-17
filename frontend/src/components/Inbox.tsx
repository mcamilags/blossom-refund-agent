import { useState } from "react";
import type { CaseSummary } from "../api/types";
import { StatusLabel } from "./StatusLabel";

interface Props {
  cases: CaseSummary[] | undefined;
  loading: boolean;
  error: Error | null;
  selected: number | null;
  onSelect: (id: number) => void;
}

const time = (iso: string) =>
  new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });

const initials = (name: string) =>
  name
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 2);

export function Inbox({ cases, loading, error, selected, onSelect }: Props) {
  const [tab, setTab] = useState<"open" | "done">("open");
  const list = (cases ?? []).filter((c) =>
    tab === "open" ? c.state !== "done" : c.state === "done",
  );
  const openCount = (cases ?? []).filter((c) => c.state !== "done").length;

  return (
    <div className="flex h-full flex-col">
      <div className="flex gap-1 border-b border-line px-3 pt-3" role="tablist">
        {(["open", "done"] as const).map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-3 pb-2.5 font-semibold ${
              tab === t ? "border-navy text-navy" : "border-transparent text-ink-3 hover:text-ink-2"
            }`}
          >
            {t === "open" ? `Open ${cases ? openCount : ""}` : "Done"}
          </button>
        ))}
      </div>

      {error && <p className="p-4 text-ink-2">{error.message}</p>}
      {loading && <p className="p-4 text-ink-3">Loading…</p>}
      {!loading && !error && list.length === 0 && (
        <p className="p-4 text-ink-3">
          {tab === "open" ? "You're all caught up." : "Nothing handled yet."}
        </p>
      )}

      <ul className="min-h-0 flex-1 overflow-y-auto">
        {list.map((c) => {
          const active = c.id === selected;
          return (
            <li key={c.id}>
              <button
                type="button"
                onClick={() => onSelect(c.id)}
                aria-current={active ? "true" : undefined}
                className={`grid w-full grid-cols-[32px_minmax(0,1fr)] gap-3 border-b border-line/70 px-4 py-3 text-left ${
                  active ? "bg-white" : "hover:bg-white/50"
                }`}
              >
                <span className="grid size-8 place-items-center rounded-full bg-navy/10 text-[12px] font-semibold">
                  {initials(c.memberName)}
                </span>
                <span className="min-w-0">
                  <span className="flex items-baseline justify-between gap-2">
                    <span className="truncate font-semibold">{c.memberName}</span>
                    <span className="shrink-0 text-[12px] text-ink-3">{time(c.receivedAt)}</span>
                  </span>
                  <span className="block truncate text-ink-2">{c.preview}</span>
                  <span className="mt-1 block">
                    <StatusLabel state={c.state} verdict={c.verdict} />
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
