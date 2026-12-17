import { Component, type ReactNode } from "react";

/**
 * Catches a render error so one broken case never blanks the whole page.
 * Luis sees a plain message and a way out; nothing he sent is lost, since it lives in the API.
 */
export class ErrorBoundary extends Component<
  { children: ReactNode; fallback?: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error) {
    console.error("Render error:", error.name); // the name only: messages can carry case data
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      this.props.fallback ?? (
        <div role="alert" className="flex flex-col items-start gap-2 p-6 lg:col-span-2">
          <p className="font-semibold">Something went wrong showing this.</p>
          <p className="text-ink-2">Nothing was sent or refunded. Reload to try again.</p>
          <button
            type="button"
            onClick={() => location.reload()}
            className="min-h-9 rounded-lg bg-navy px-4 font-semibold text-white hover:bg-navy-soft"
          >
            Reload
          </button>
        </div>
      )
    );
  }
}
