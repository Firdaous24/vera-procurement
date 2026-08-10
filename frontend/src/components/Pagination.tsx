import type { Pagination as PaginationModel } from "../types/api";

type PaginationProps = {
  pagination: PaginationModel;
  onPageChange: (offset: number) => void;
};

export function Pagination({ pagination, onPageChange }: PaginationProps) {
  const previousOffset = Math.max(0, pagination.offset - pagination.limit);
  const nextOffset = pagination.offset + pagination.limit;
  const canGoBack = pagination.offset > 0;

  return (
    <nav className="pagination" aria-label="Pagination">
      <span>
        Showing {pagination.returned} of {pagination.total}
      </span>
      <div>
        <button type="button" onClick={() => onPageChange(previousOffset)} disabled={!canGoBack}>
          Previous
        </button>
        <button type="button" onClick={() => onPageChange(nextOffset)} disabled={!pagination.has_more}>
          Next
        </button>
      </div>
    </nav>
  );
}
