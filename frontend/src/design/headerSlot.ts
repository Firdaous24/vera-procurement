import { createContext, useEffect } from "react";

/** The place kept in the header for a save state. Undefined without a header. */
export const HeaderSlot = createContext<HTMLElement | null | undefined>(undefined);

export function usePageTitle(title: string): void {
  useEffect(() => {
    document.title = `${title} | VERA`;
    return () => {
      document.title = "VERA";
    };
  }, [title]);
}
