export const PAGE_SIZE = 20;

/** Previous/next controls for an offset-paginated list whose total is known. */
export function Pager({
  total,
  offset,
  limit = PAGE_SIZE,
  onChange,
}: {
  total: number;
  offset: number;
  limit?: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit && offset === 0) {
    return (
      <p className="muted small" aria-live="polite">
        {total} {total === 1 ? 'item' : 'items'}
      </p>
    );
  }
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + limit, total);
  return (
    <nav className="pager" aria-label="Pagination">
      <button
        type="button"
        disabled={offset === 0}
        onClick={() => {
          onChange(Math.max(0, offset - limit));
        }}
      >
        Previous
      </button>
      <span aria-live="polite">
        {first}–{last} of {total}
      </span>
      <button
        type="button"
        disabled={offset + limit >= total}
        onClick={() => {
          onChange(offset + limit);
        }}
      >
        Next
      </button>
    </nav>
  );
}
