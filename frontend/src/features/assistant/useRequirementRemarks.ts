import { useEffect, useState } from "react";
import { evaApi } from "../../api/client";
import type { RequirementRemark } from "../../types/api";

/** The doubtful points of the saved answers: read again after each change, null when unavailable. */
export function useRequirementRemarks(
  session: { session_id: string; revision_number: number } | null
): RequirementRemark[] | null {
  const [remarks, setRemarks] = useState<RequirementRemark[] | null>([]);
  const id = session?.session_id;
  const revision = session?.revision_number;
  useEffect(() => {
    if (!id) {
      setRemarks([]);
      return;
    }
    let current = true;
    evaApi
      .getRequirementRemarks(id)
      .then((reply) => current && setRemarks(reply.remarks))
      .catch(() => current && setRemarks(null));
    return () => {
      current = false;
    };
  }, [id, revision]);
  return remarks;
}
