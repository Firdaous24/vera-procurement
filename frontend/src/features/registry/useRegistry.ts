import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { evaApi } from "../../api/client";
import type { DossierList } from "../../types/api";
import { errorText } from "../../utils/format";

export const PAGE_SIZE = 20;

const filterNames = ["search", "stage", "owner", "due", "sort"] as const;
export type RegistryFilter = (typeof filterNames)[number];

/** The registry follows its address: filters survive a reload and the back button. */
export function useRegistry(userId: string) {
  const [address, setAddress] = useSearchParams();
  const view = `eva.registry.view.${userId}`;
  // Opened without filters, the page takes back the last view of this person.
  const restored = useRef(false);
  const [kept, setKept] = useState(false);
  const waiting = !restored.current && !address.toString() && readView(view) !== "";
  useEffect(() => {
    if (waiting) setAddress(new URLSearchParams(readView(view)), { replace: true });
    restored.current = true;
  }, [waiting, setAddress, view]);
  const [list, setList] = useState<DossierList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  const query = address.toString();
  const filters = useMemo(() => {
    const read = new URLSearchParams(query);
    return Object.fromEntries(filterNames.map((name) => [name, read.get(name) ?? ""])) as Record<
      RegistryFilter,
      string
    >;
  }, [query]);
  const page = Math.max(1, Number(address.get("page")) || 1);

  const params = useMemo(
    () => ({ ...filters, descending: ["updated", "offers"].includes(filters.sort) }),
    [filters]
  );

  useEffect(() => {
    if (waiting) return;
    let current = true;
    setLoading(true);
    evaApi
      .getDossiers({ ...params, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE })
      .then((result) => {
        if (!current) return;
        setList(result);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (current) setError(errorText(reason));
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [params, page, attempt, waiting]);

  const change = useCallback(
    (changes: Partial<Record<RegistryFilter | "page", string>>, options?: { replace?: boolean }) => {
      const next = new URLSearchParams(query);
      if (!("page" in changes)) next.delete("page");
      for (const [name, value] of Object.entries(changes)) {
        if (value) next.set(name, value);
        else next.delete(name);
      }
      setAddress(next, options);
      if (!("page" in changes)) setKept(keepView(view, next.toString()));
    },
    [query, setAddress, view]
  );

  return {
    list,
    error,
    loading,
    /** The last choice of filters is kept in this browser. */
    kept,
    filters,
    filtered: Boolean(filters.search || filters.stage || filters.owner || filters.due),
    page,
    change,
    clear: () => change({ search: "", stage: "", owner: "", due: "" }),
    retry: () => setAttempt((value) => value + 1),
    download: () => evaApi.exportDossiers(params)
  };
}

function readView(key: string): string {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function keepView(key: string, view: string): boolean {
  try {
    localStorage.setItem(key, view);
    return true;
  } catch {
    return false;
  }
}
