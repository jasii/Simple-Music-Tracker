// Catches an error thrown while a page renders, so one broken page shows a
// message and a way out instead of blanking the whole app. Layout keys it by
// path, so moving to another page starts it fresh.
import { Component, type ReactNode } from "react";
import { Button } from "./ui/button";

type State = { error: Error | null };

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: { componentStack?: string | null }) {
    console.error("Page failed to render:", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div role="alert" className="mx-auto max-w-md py-16 text-center">
        <h1 className="text-lg font-semibold">This page hit a problem</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Something went wrong showing it. Reloading usually sorts it out; other pages still work.
        </p>
        <p className="mt-3 font-mono text-xs break-words text-muted-foreground">{error.message}</p>
        <Button className="mt-6" onClick={() => window.location.reload()}>
          Reload
        </Button>
      </div>
    );
  }
}
