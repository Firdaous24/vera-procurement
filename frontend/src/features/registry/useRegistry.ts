import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { evaApi } from "../../api/client";
import type { DossierList } from "../../types/api";
import { errorText } from "../../utils/format";

export const PAGE_SIZE = 20;

const filterNames = ["search", "stage", "owner", "due", "sort"] as const;
export type RegistryFilter = (typeof filterNames)[number];

/** The registry follows its address: filters survive a reload and the back button. */
export function useRegistry() {
  const [address, setAddress] = useSearchParams();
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
  }, [params, page, attempt]);

  const change = useCallback(
    (changes: Partial<Record<RegistryFilter | "page", string>>, options?: { replace?: boolean }) =>
      setAddress((previous) => {
        const next = new URLSearchParams(previous);
        if (!("page" in changes)) next.delete("page");
        for (const [name, value] of Object.entries(changes)) {
          if (value) next.set(name, value);
          else next.delete(name);
        }
        return next;
      }, options),
    [setAddress]
  );

  return {
    list,
    error,
    loading,
    filters,
    filtered: Boolean(filters.search || filters.stage || filters.owner || filters.due),
    page,
    change,
    clear: () => change({ search: "", stage: "", owner: "", due: "" }),
    retry: () => setAttempt((value) => value + 1),
    download: () => evaApi.exportDossiers(params)
  };
}
