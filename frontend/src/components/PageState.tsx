import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { ApiError } from "../lib/apiError";
import { reason } from "../lib/toastError";
import { Button } from "./ui/button";
import { Skeleton } from "./ui/skeleton";

// How long a load may take before the skeleton shows: a quicker one would only
// flicker.
const SKELETON_AFTER_MS = 150;

/** The parts of a useQuery result this reads. */
export interface PageQuery<T> {
  data: T | undefined;
  error: unknown;
  isError: boolean;
  refetch: () => unknown;
}

interface Props<T> {
  query: PageQuery<T>;
  /** Shown when the server answered and there is nothing. */
  empty: ReactNode;
  /** Whether an answer counts as nothing. By default, an empty list. */
  isEmpty?: (data: T) => boolean;
  /** Stands in for the content while it loads. */
  skeleton?: ReactNode;
  errorTitle?: string;
  /** For a page whose h1 is part of the data: the error title stands in for it. */
  errorIsHeading?: boolean;
  /** What a 404 says, and where it sends you. */
  notFound?: NotFoundProps;
  children: ReactNode | ((data: T) => ReactNode);
}

interface NotFoundProps {
  title?: string;
  message?: string;
  backTo?: string;
  backLabel?: string;
}

export function NotFound({
  title = "Not found",
  message = "There is nothing at this address.",
  backTo = "/",
  backLabel = "Go to the home page",
}: NotFoundProps) {
  return (
    <div>
      <h1 className="mb-2 text-2xl font-bold">{title}</h1>
      <p className="mb-3 text-muted-foreground">{message}</p>
      <RouterLink to={backTo} className="inline-flex min-h-8 items-center underline underline-offset-4">
        {backLabel}
      </RouterLink>
    </div>
  );
}

function Loading({ skeleton }: { skeleton?: ReactNode }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShown(true), SKELETON_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <div aria-busy="true">
      {shown && (
        <>
          <span className="sr-only">Loading…</span>
          {skeleton ?? (
            <div className="flex flex-col gap-2" aria-hidden>
              <Skeleton className="h-16" />
              <Skeleton className="h-16" />
              <Skeleton className="h-16" />
            </div>
          )}
        </>
      )}
    </div>
  );
}

/**
 * What a page shows around its data: a skeleton while loading, the reason and a
 * retry when the request failed, and the empty state only after a successful
 * answer. A failed refresh keeps what is already on screen. Give the query
 * `meta: { quietErrors: true }` so the failure isn't also a toast.
 */
export function PageState<T>({
  query,
  empty,
  isEmpty = (data) => Array.isArray(data) && data.length === 0,
  skeleton,
  errorTitle = "Couldn't load this page.",
  errorIsHeading = false,
  notFound,
  children,
}: Props<T>) {
  const { data, error, isError, refetch } = query;
  if (data === undefined) {
    if (!isError) return <Loading skeleton={skeleton} />;
    if (error instanceof ApiError && error.status === 404) return <NotFound {...notFound} />;
    const Title = errorIsHeading ? "h1" : "p";
    return (
      <div role="alert" className="flex flex-col items-start gap-2 py-2">
        <Title className="font-medium">{errorTitle}</Title>
        <p className="text-sm text-muted-foreground">{reason(error)}</p>
        <Button variant="outline" size="sm" onClick={() => void refetch()}>Try again</Button>
      </div>
    );
  }
  return (
    <>
      {isError && (
        <p role="alert" className="mb-2 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          Couldn't refresh.
          <Button variant="outline" size="sm" onClick={() => void refetch()}>Try again</Button>
        </p>
      )}
      {isEmpty(data) ? empty : typeof children === "function" ? children(data) : children}
    </>
  );
}
