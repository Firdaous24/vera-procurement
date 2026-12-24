import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { DiscoveryAnswers } from "./interviewDiscovery";
import { ProcurementSync } from "./procurementSync";

/** Connect the interview page to the queue that saves its answers. */
export function useProcurementSync(
  knownAnswers: () => DiscoveryAnswers,
  onAnswersLoaded: (answers: DiscoveryAnswers) => void
) {
  const callbacks = useRef({ knownAnswers, onAnswersLoaded });
  useEffect(() => {
    callbacks.current = { knownAnswers, onAnswersLoaded };
  });
  const [sync] = useState(
    () =>
      new ProcurementSync(
        () => callbacks.current.knownAnswers(),
        (answers) => callbacks.current.onAnswersLoaded(answers)
      )
  );
  useEffect(() => {
    void sync.start();
    return () => sync.dispose();
  }, [sync]);
  return { sync, status: useSyncExternalStore(sync.subscribe, sync.getSnapshot) };
}
