import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from 'react';
import { ChevronLeft, ChevronRight, Inbox, Loader2, X } from 'lucide-react';
import type { BetStatus, MatchStatus, SportCode } from '../../domain/types';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md' | 'lg';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  isLoading?: boolean;
  children: ReactNode;
}

const BUTTON_VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary:
    'bg-accent text-canvas font-semibold hover:bg-accent/90 active:bg-accent/80 shadow-sm',
  secondary:
    'bg-surface-elevated text-accent border border-muted/35 hover:border-accent/50 hover:bg-surface-hover',
  ghost:
    'bg-transparent text-text-secondary hover:bg-surface hover:text-accent',
  danger:
    'bg-negative/15 text-negative border border-negative/40 hover:bg-negative/25',
};

const BUTTON_SIZE_STYLES: Record<ButtonSize, string> = {
  sm: 'px-3 py-1.5 text-xs rounded-lg gap-1.5',
  md: 'px-4 py-2 text-sm rounded-xl gap-2',
  lg: 'px-5 py-2.5 text-sm rounded-xl gap-2',
};

export function Button({
  variant = 'primary',
  size = 'md',
  isLoading = false,
  disabled,
  className = '',
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      disabled={disabled || isLoading}
      className={`inline-flex cursor-pointer items-center justify-center transition duration-150 disabled:cursor-not-allowed disabled:opacity-45 ${BUTTON_VARIANT_STYLES[variant]} ${BUTTON_SIZE_STYLES[size]} ${className}`}
      {...rest}
    >
      {isLoading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  );
}

export function Card({
  className = '',
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <div
      className={`panel-border rounded-2xl bg-surface/90 shadow-lg shadow-black/20 ${className}`}
    >
      {children}
    </div>
  );
}

export function Input({
  className = '',
  ...props
}: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={`w-full rounded-xl border border-muted/30 bg-canvas-deep px-3.5 py-2 text-sm text-accent placeholder:text-muted/70 transition focus:border-accent/70 focus:outline-none ${className}`}
      {...props}
    />
  );
}

export function Select({
  className = '',
  children,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={`w-full rounded-xl border border-muted/30 bg-canvas-deep px-3 py-2 text-sm text-accent transition focus:border-accent/70 focus:outline-none ${className}`}
      {...props}
    >
      {children}
    </select>
  );
}

export function SportBadge({ sport }: { sport: SportCode | string }) {
  const labels: Record<string, string> = {
    FOOTBALL: 'Piłka nożna',
    BASKETBALL: 'Koszykówka',
    TENNIS: 'Tenis',
    CS2: 'CS2',
  };
  const label = labels[sport.toUpperCase()] ?? sport;
  return (
    <span className="inline-flex items-center rounded-md border border-muted/35 bg-canvas-deep px-2 py-0.5 text-[11px] font-medium tracking-wide text-accent uppercase">
      {label}
    </span>
  );
}

export function MatchStatusBadge({ status }: { status: MatchStatus | string }) {
  const upper = status.toUpperCase();
  if (upper === 'LIVE') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-warning/40 bg-warning/15 px-2.5 py-0.5 text-[11px] font-semibold text-warning">
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-warning" />
        LIVE
      </span>
    );
  }
  if (upper === 'SCHEDULED') {
    return (
      <span className="inline-flex items-center rounded-full border border-accent/30 bg-accent/10 px-2.5 py-0.5 text-[11px] font-medium text-accent">
        Nadchodzący
      </span>
    );
  }
  if (upper === 'FINISHED') {
    return (
      <span className="inline-flex items-center rounded-full border border-muted/35 bg-canvas-deep px-2.5 py-0.5 text-[11px] font-medium text-text-secondary">
        Zakończony
      </span>
    );
  }
  if (upper === 'POSTPONED') {
    return (
      <span className="inline-flex items-center rounded-full border border-warning/35 bg-warning/10 px-2.5 py-0.5 text-[11px] font-medium text-warning">
        Przełożony
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full border border-negative/40 bg-negative/10 px-2.5 py-0.5 text-[11px] font-medium text-negative">
      {upper === 'CANCELLED' ? 'Odwołany' : status}
    </span>
  );
}

export function BetStatusBadge({ status }: { status: BetStatus | string }) {
  const upper = status.toUpperCase();
  if (upper === 'WON') {
    return (
      <span className="inline-flex items-center rounded-full border border-positive/40 bg-positive/15 px-2.5 py-0.5 text-[11px] font-semibold text-positive">
        WYGRANY
      </span>
    );
  }
  if (upper === 'LOST') {
    return (
      <span className="inline-flex items-center rounded-full border border-negative/45 bg-negative/15 px-2.5 py-0.5 text-[11px] font-semibold text-negative">
        PRZEGRANY
      </span>
    );
  }
  if (upper === 'VOID') {
    return (
      <span className="inline-flex items-center rounded-full border border-muted/40 bg-muted/15 px-2.5 py-0.5 text-[11px] font-semibold text-text-secondary">
        ZWROT
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full border border-warning/40 bg-warning/15 px-2.5 py-0.5 text-[11px] font-semibold text-warning">
      OCZEKUJĄCY
    </span>
  );
}

export function LoadingState({ label = 'Ładowanie danych...' }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-14 text-text-secondary">
      <Loader2 className="h-7 w-7 animate-spin text-accent" />
      <p className="text-sm">{label}</p>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="panel-border flex flex-col items-center justify-center rounded-2xl bg-surface/60 px-6 py-12 text-center">
      <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border border-muted/30 bg-canvas-deep text-muted">
        <Inbox className="h-6 w-6" />
      </div>
      <h3 className="font-display text-base font-semibold text-accent">{title}</h3>
      {description && (
        <p className="mt-1.5 max-w-md text-sm text-text-secondary">{description}</p>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function PaginationControls({
  offset,
  limit,
  hasNextPage,
  onChangeOffset,
}: {
  offset: number;
  limit: number;
  hasNextPage: boolean;
  onChangeOffset: (nextOffset: number) => void;
}) {
  const currentPage = Math.floor(offset / limit) + 1;
  return (
    <div className="flex items-center justify-between gap-4 pt-3">
      <span className="font-numeric text-xs text-text-secondary">
        Strona {currentPage}
      </span>
      <div className="flex items-center gap-2">
        <Button
          variant="secondary"
          size="sm"
          disabled={offset === 0}
          onClick={() => onChangeOffset(Math.max(0, offset - limit))}
        >
          <ChevronLeft className="h-4 w-4" />
          Poprzednia
        </Button>
        <Button
          variant="secondary"
          size="sm"
          disabled={!hasNextPage}
          onClick={() => onChangeOffset(offset + limit)}
        >
          Następna
          <ChevronRight className="h-4 w-4" />
        </Button>
      </div>
    </div>
  );
}

export function Modal({
  isOpen,
  title,
  onClose,
  children,
  maxWidthClass = 'max-w-lg',
}: {
  isOpen: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  maxWidthClass?: string;
}) {
  if (!isOpen) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div
        className={`panel-border-strong w-full ${maxWidthClass} max-h-[90vh] overflow-y-auto rounded-2xl bg-surface p-6 shadow-2xl`}
      >
        <div className="mb-4 flex items-center justify-between gap-4 border-b border-muted/25 pb-3">
          <h2 className="font-display text-lg font-semibold text-accent">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-muted transition hover:bg-canvas-deep hover:text-accent"
            aria-label="Zamknij okno"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
