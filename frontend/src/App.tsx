import { useEffect, useState } from "react";
import { useCase, useCases } from "./api/hooks";
import { Conversation } from "./components/Conversation";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Inbox } from "./components/Inbox";
import { SidePanel } from "./components/SidePanel";

const fromHash = () => {
  const n = Number(location.hash.slice(1));
  return Number.isInteger(n) && n > 0 ? n : null;
};

export default function App() {
  const cases = useCases();
  const [selected, setSelected] = useState<number | null>(fromHash());
  const current = useCase(selected);
  // Each poll of a list that never loaded resets the query to pending and drops the error,
  // so keep the last one on screen until a good answer arrives instead of flickering.
  const [listError, setListError] = useState<Error | null>(null);
  if (cases.error && cases.error !== listError) setListError(cases.error);
  if (cases.isSuccess && listError) setListError(null);

  useEffect(() => {
    const onHash = () => setSelected(fromHash());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  // Open the first open conversation when nothing is selected.
  useEffect(() => {
    if (selected === null && cases.data?.length) {
      setSelected((cases.data.find((c) => c.state !== "done") ?? cases.data[0]).id);
    }
  }, [selected, cases.data]);

  const select = (id: number) => {
    history.replaceState(null, "", `#${id}`);
    setSelected(id);
  };

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-12 shrink-0 items-center justify-between bg-navy px-4 text-white">
        <div className="flex items-center gap-2.5">
          <BlossomMark />
          <span className="font-semibold">Magic</span>
          <span className="ml-3 rounded-md bg-white/10 px-2.5 py-1 text-[13px] font-medium">
            Inbox
          </span>
        </div>
        <span
          className="grid size-7 place-items-center rounded-full bg-white/15 text-[12px] font-semibold"
          title="Luis"
        >
          L
        </span>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[260px_minmax(0,1fr)_300px] lg:overflow-hidden xl:grid-cols-[300px_minmax(0,1fr)_340px]">
        <aside className="max-h-[40vh] min-h-0 border-b border-line lg:max-h-none lg:border-b-0 lg:border-r">
          <Inbox
            cases={cases.data}
            loading={cases.isLoading && !listError}
            error={listError}
            selected={selected}
            onSelect={select}
          />
        </aside>

        <ErrorBoundary key={selected}>
          {current.error ? (
            <p className="p-6 text-ink-2">{current.error.message}</p>
          ) : current.data ? (
            <>
              <main className="h-[520px] min-w-0 lg:h-auto lg:min-h-0">
                <Conversation key={current.data.id} c={current.data} />
              </main>
              <aside className="min-h-0 border-t border-line bg-clay lg:overflow-y-auto lg:border-l lg:border-t-0">
                <SidePanel c={current.data} />
              </aside>
            </>
          ) : (
            <div className="bg-white" />
          )}
        </ErrorBoundary>
      </div>
    </div>
  );
}

function BlossomMark() {
  // A neutral flower mark; swap for the real logo if Blossom shares one.
  return (
    <svg viewBox="0 0 24 24" className="size-5" aria-hidden>
      {[0, 72, 144, 216, 288].map((r) => (
        <ellipse
          key={r}
          cx="12"
          cy="6.5"
          rx="3.2"
          ry="5"
          fill="#DC634B"
          transform={`rotate(${r} 12 12)`}
        />
      ))}
      <circle cx="12" cy="12" r="2.6" fill="#EFEEED" />
    </svg>
  );
}
