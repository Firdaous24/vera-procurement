import { texts } from "../../texts";
import type { ActionItem } from "../../types/api";

/** Who handles an action: a person, a whole role, or whoever comes first. */
export function assigneeOf({ assigned_name, assigned_role }: Pick<ActionItem, "assigned_name" | "assigned_role">): string {
  if (assigned_name) return assigned_name;
  if (!assigned_role) return texts.actions.nobody;
  const role = texts.roles[assigned_role as keyof typeof texts.roles];
  return role ? texts.actions.role(role) : assigned_role;
}
