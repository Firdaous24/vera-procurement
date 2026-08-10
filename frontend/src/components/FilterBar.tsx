import type { ReactNode } from "react";

type FilterBarProps = {
  children: ReactNode;
  onClear: () => void;
};

export function FilterBar({ children, onClear }: FilterBarProps) {
  return (
    <div className="filter-bar">
      <div className="filter-grid">{children}</div>
      <button type="button" onClick={onClear}>
        Clear filters
      </button>
    </div>
  );
}
