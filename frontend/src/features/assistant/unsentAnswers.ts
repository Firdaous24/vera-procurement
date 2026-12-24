import { PROCUREMENT_STORAGE_KEYS, clearProcurementState } from "./procurementState";
import { hasUnsavedAnswers } from "./procurementSync";

const lastUserKey = "workspace.lastUserId";
const parkedKey = (userId: string) => `workspace.unsent.${userId}`;

/**
 * Keep the interview of this browser private to one user.
 *
 * Answers that never reached the server are set aside, not deleted, and come
 * back when the user who wrote them signs in again.
 */
export function switchInterviewTo(userId: string): void {
  try {
    const previous = localStorage.getItem(lastUserKey);
    if (previous === userId) return;
    if (previous) {
      if (hasUnsavedAnswers()) {
        const kept = Object.fromEntries(
          PROCUREMENT_STORAGE_KEYS.map((key) => [key, localStorage.getItem(key)])
        );
        // If this fails, the answers stay where they are and nothing is cleared.
        localStorage.setItem(parkedKey(previous), JSON.stringify(kept));
      }
      clearProcurementState();
    }
    localStorage.setItem(lastUserKey, userId);
    restore(userId);
  } catch {
    // Storage can be unavailable; interviews are then not kept in the browser either.
  }
}

function restore(userId: string): void {
  const parked = localStorage.getItem(parkedKey(userId));
  if (!parked) return;
  for (const [key, value] of Object.entries(JSON.parse(parked) as Record<string, string | null>)) {
    if (value !== null) localStorage.setItem(key, value);
  }
  localStorage.removeItem(parkedKey(userId));
}
