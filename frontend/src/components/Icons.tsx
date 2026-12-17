import type { CheckResult } from "../api/types";

const STYLE: Record<CheckResult, { bg: string; fg: string; label: string }> = {
  pass: { bg: "bg-ok-tint", fg: "text-ok", label: "Passed" },
  fail: { bg: "bg-bad-tint", fg: "text-bad", label: "Didn't pass" },
  unknown: { bg: "bg-unknown-tint", fg: "text-unknown", label: "Couldn't check" },
};

export function ResultIcon({ result }: { result: CheckResult }) {
  const s = STYLE[result];
  return (
    <span
      role="img"
      aria-label={s.label}
      className={`grid size-5 shrink-0 place-items-center rounded-full ${s.bg} ${s.fg}`}
    >
      <svg
        viewBox="0 0 16 16"
        className="size-3"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      >
        {result === "pass" && <path d="M3.5 8.5l3 3 6-7" />}
        {result === "fail" && <path d="M4.5 4.5l7 7M11.5 4.5l-7 7" />}
        {result === "unknown" && <path d="M8 4.5v4.5M8 11.6v.1" />}
      </svg>
    </span>
  );
}

export function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={`size-4 transition-transform duration-200 ${open ? "rotate-180" : ""}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      aria-hidden
    >
      <path d="M4 6l4 4 4-4" />
    </svg>
  );
}
