import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";

export function useQueryFilters(defaultLimit = 20) {
  const [searchParams, setSearchParams] = useSearchParams();

  const values = useMemo(() => {
    return {
      tender_reference: searchParams.get("tender_reference") ?? "",
      priority: searchParams.get("priority") ?? "",
      state: searchParams.get("state") ?? "",
      status: searchParams.get("status") ?? "",
      assigned_to: searchParams.get("assigned_to") ?? "",
      assigned_role: searchParams.get("assigned_role") ?? "",
      overdue_only: searchParams.get("overdue_only") === "true",
      warning_only: searchParams.get("warning_only") === "true",
      limit: Number(searchParams.get("limit") ?? defaultLimit),
      offset: Number(searchParams.get("offset") ?? 0)
    };
  }, [defaultLimit, searchParams]);

  function updateFilter(key: string, value: string | boolean | number) {
    const next = new URLSearchParams(searchParams);
    if (value === "" || value === false) {
      next.delete(key);
    } else {
      next.set(key, String(value));
    }
    if (key !== "offset") {
      next.set("offset", "0");
    }
    setSearchParams(next);
  }

  function clearFilters() {
    setSearchParams(new URLSearchParams());
  }

  function toParams(extra: Record<string, unknown> = {}) {
    return {
      ...values,
      ...extra
    };
  }

  return { values, updateFilter, clearFilters, toParams };
}
