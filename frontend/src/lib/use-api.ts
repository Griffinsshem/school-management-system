"use client";

import { useCallback, useEffect, useEffectEvent, useState } from "react";

import { appApi, withReference, type ApiErrorBody } from "@/lib/api";

export type DescribeError = (status: number, error: ApiErrorBody) => string;

const describeWithReference: DescribeError = (_status, error) => withReference(error);

export type ApiData<T> = {
  // The latest data, or null until the first answer arrives and after a
  // failure. When the path changes (another term, another day) the previous
  // data stays until the new answer arrives, so the page does not flash
  // "Loading..."; if that answer is an error, the old data goes, so it is
  // never shown as if it belonged to the new term or day.
  data: T | null;
  // Why the latest request failed, ready to show; null after a success.
  error: string | null;
  // The API's message when it answered 404, if the page asked for that
  // (`notFound: true`); null otherwise.
  notFound: string | null;
  // Replace the data with what a save returned (or update it), so the page
  // shows the result without asking again.
  setData: (next: T | ((previous: T | null) => T | null)) => void;
  // Ask again, for example after a change the API does not send back.
  reload: () => void;
};

// Data for a page behind the login: requests `path` (nothing while it is
// null), again whenever it changes. Answers to requests the page no longer
// wants (another term was chosen meanwhile) are ignored. An ended session
// is handled by appApi: the person is sent to log in.
export function useApi<T>(
  path: string | null,
  {
    notFound: wantsNotFound = false,
    describeError = describeWithReference,
  }: {
    // Show a 404 as `notFound` (a "not found" page) instead of an error.
    notFound?: boolean;
    // How a failure is worded: by default the API's message with its
    // support reference.
    describeError?: DescribeError;
  } = {},
): ApiData<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  // Read when an answer arrives, so a new function from each render does
  // not request the data again.
  const handle = useEffectEvent((response: Awaited<ReturnType<typeof appApi<T>>>) => {
    if (response.ok) {
      setData(response.data);
      setError(null);
      setNotFound(null);
    } else if (response.status === 404 && wantsNotFound) {
      setNotFound(response.error.message);
    } else {
      setData(null);
      setError(describeError(response.status, response.error));
    }
  });

  useEffect(() => {
    if (path === null) {
      return;
    }
    let cancelled = false;
    appApi<T>(path).then((response) => {
      if (!cancelled) {
        handle(response);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [path, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { data, error, notFound, setData, reload };
}
