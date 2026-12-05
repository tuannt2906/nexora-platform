import { useState } from 'react';

/** Two-step destructive action: the first click only asks, the second one does it. */
export function ConfirmButton({
  label,
  confirmLabel = 'Confirm',
  subject,
  disabled = false,
  onConfirm,
}: {
  label: string;
  confirmLabel?: string;
  /** Names the target for assistive technology, e.g. the connection name. */
  subject: string;
  disabled?: boolean;
  onConfirm: () => void;
}) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button
        type="button"
        disabled={disabled}
        aria-label={`${label} ${subject}`}
        onClick={() => {
          setAsking(true);
        }}
      >
        {label}
      </button>
    );
  }
  return (
    <span className="confirm">
      <button
        type="button"
        className="danger"
        aria-label={`${confirmLabel} ${label.toLowerCase()} ${subject}`}
        onClick={() => {
          setAsking(false);
          onConfirm();
        }}
      >
        {confirmLabel}
      </button>
      <button
        type="button"
        onClick={() => {
          setAsking(false);
        }}
      >
        Cancel
      </button>
    </span>
  );
}
