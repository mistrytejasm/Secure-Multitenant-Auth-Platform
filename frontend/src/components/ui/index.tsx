import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Eye,
  EyeOff,
  Info,
  X,
  type LucideIcon,
} from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { colorFor, initials, passwordScore } from "../../lib/format";

/* ------------------------------------------------------------------ Button */
type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "danger-ghost";
  size?: "sm" | "md" | "lg";
  loading?: boolean;
  block?: boolean;
  icon?: LucideIcon;
};

export function Button({
  variant = "primary",
  size = "md",
  loading,
  block,
  icon: Icon,
  children,
  className = "",
  disabled,
  ...rest
}: ButtonProps) {
  const cls = ["btn", `btn-${variant}`, size !== "md" && `btn-${size}`, block && "btn-block", className]
    .filter(Boolean)
    .join(" ");
  return (
    <button className={cls} disabled={disabled || loading} {...rest}>
      {loading ? <span className="spinner" /> : Icon ? <Icon size={size === "sm" ? 14 : 16} /> : null}
      {children}
    </button>
  );
}

/* ------------------------------------------------------------------- Field */
type FieldProps = InputHTMLAttributes<HTMLInputElement> & {
  label?: string;
  hint?: ReactNode;
  error?: string;
  right?: ReactNode;
};

export function Field({ label, hint, error, right, id, className = "", ...rest }: FieldProps) {
  const auto = useId();
  const fieldId = id ?? auto;
  return (
    <div className="field">
      {label && (
        <div className="row-between">
          <label htmlFor={fieldId}>{label}</label>
          {right}
        </div>
      )}
      <input id={fieldId} className={`input ${className}`} aria-invalid={!!error} {...rest} />
      {error ? <span className="error-text">{error}</span> : hint ? <span className="hint">{hint}</span> : null}
    </div>
  );
}

export function PasswordField({
  label = "Password",
  showStrength,
  right,
  ...rest
}: FieldProps & { showStrength?: boolean }) {
  const [visible, setVisible] = useState(false);
  const id = useId();
  const value = String(rest.value ?? "");
  const { score, label: strength, ok } = passwordScore(value);
  const colors = ["#ef4444", "#f97316", "#eab308", "#22c55e", "#10b981"];
  return (
    <div className="field">
      <div className="row-between">
        <label htmlFor={id}>{label}</label>
        {right}
      </div>
      <div className="input-wrap">
        <input id={id} className="input" type={visible ? "text" : "password"} {...rest} />
        <button
          type="button"
          className="input-action"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Hide password" : "Show password"}
          tabIndex={-1}
        >
          {visible ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
      {showStrength && value && (
        <>
          <div className="strength" aria-hidden>
            {[0, 1, 2, 3].map((i) => (
              <span key={i} style={i < Math.max(score, 1) ? { background: colors[score] } : undefined} />
            ))}
          </div>
          <span className="hint" style={{ color: ok ? "var(--success)" : undefined }}>
            {strength}
            {!ok && " · 12+ characters with 3 of: lowercase, uppercase, number, symbol"}
          </span>
        </>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------- Alert */
const ALERT_ICON = { error: AlertCircle, success: CheckCircle2, info: Info, warning: AlertTriangle };
export function Alert({ kind = "error", children }: { kind?: keyof typeof ALERT_ICON; children: ReactNode }) {
  const Icon = ALERT_ICON[kind];
  return (
    <div className={`alert alert-${kind}`} role={kind === "error" ? "alert" : "status"}>
      <Icon size={16} />
      <div>{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------ Badge/avatar */
export function Badge({
  tone,
  children,
  dot,
}: {
  tone?: "brand" | "success" | "warning" | "danger";
  children: ReactNode;
  dot?: boolean;
}) {
  return (
    <span className={`badge ${tone ? `badge-${tone}` : ""}`}>
      {dot && <span className="dot" />}
      {children}
    </span>
  );
}

export function Avatar({ name, size = 32 }: { name: string; size?: number }) {
  return (
    <span
      className="avatar"
      style={{ background: colorFor(name), width: size, height: size, fontSize: size * 0.38 }}
      aria-hidden
    >
      {initials(name) || "?"}
    </span>
  );
}

export function OrgMark({ name, size = 26 }: { name: string; size?: number }) {
  return (
    <span className="org-mark" style={{ background: colorFor(name + "#org"), width: size, height: size }} aria-hidden>
      {initials(name)}
    </span>
  );
}

/* -------------------------------------------------------------------- Card */
export function Card({
  title,
  description,
  actions,
  children,
  footer,
  flush,
}: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  flush?: boolean;
}) {
  return (
    <section className="card fade-in">
      {(title || actions) && (
        <header className="card-header">
          <div>
            {title && <h3>{title}</h3>}
            {description && <p>{description}</p>}
          </div>
          {actions && <div className="row">{actions}</div>}
        </header>
      )}
      {flush ? children : <div className="card-body">{children}</div>}
      {footer && <footer className="card-footer">{footer}</footer>}
    </section>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
}: {
  icon: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <Icon size={22} />
      </div>
      <h4>{title}</h4>
      {children && <p className="small">{children}</p>}
      {action && <div style={{ marginTop: 14 }}>{action}</div>}
    </div>
  );
}

export function SkeletonRows({ rows = 4, cols = 3 }: { rows?: number; cols?: number }) {
  return (
    <div style={{ padding: 20, display: "grid", gap: 14 }}>
      {Array.from({ length: rows }).map((_, r) => (
        <div key={r} style={{ display: "grid", gridTemplateColumns: `2fr repeat(${cols - 1}, 1fr)`, gap: 16 }}>
          {Array.from({ length: cols }).map((__, c) => (
            <div key={c} className="skeleton" style={{ height: 14 }} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function PageSpinner() {
  return (
    <div style={{ display: "grid", placeItems: "center", height: "100%", minHeight: 240, color: "var(--brand)" }}>
      <span className="spinner" style={{ width: 26, height: 26, borderWidth: 3 }} />
    </div>
  );
}

/* ------------------------------------------------------------------- Modal */
export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  size,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  size?: "lg";
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [open, onClose]);
  if (!open) return null;
  return createPortal(
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${size === "lg" ? "modal-lg" : ""}`} role="dialog" aria-modal="true">
        <div className="modal-header">
          <div>
            <h3>{title}</h3>
            {description && <p>{description}</p>}
          </div>
          <button className="btn btn-ghost btn-sm btn-icon" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  danger = true,
  loading,
  onConfirm,
  onClose,
}: {
  open: boolean;
  title: string;
  message: ReactNode;
  confirmLabel?: string;
  danger?: boolean;
  loading?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading}>
            Cancel
          </Button>
          <Button variant={danger ? "danger" : "primary"} onClick={onConfirm} loading={loading}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <p className="muted">{message}</p>
    </Modal>
  );
}

/* ------------------------------------------------------------------- Copy */
export function CopyButton({ value, label = "Copy" }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      variant="secondary"
      size="sm"
      icon={copied ? Check : Copy}
      onClick={async () => {
        await navigator.clipboard.writeText(value);
        setCopied(true);
        setTimeout(() => setCopied(false), 1600);
      }}
    >
      {copied ? "Copied" : label}
    </Button>
  );
}

/* --------------------------------------------------------------- Dropdown */
export function Dropdown({
  trigger,
  children,
  align = "right",
}: {
  trigger: (open: boolean) => ReactNode;
  children: (close: () => void) => ReactNode;
  align?: "left" | "right";
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div className="dropdown" ref={ref}>
      <div onClick={() => setOpen((o) => !o)}>{trigger(open)}</div>
      {open && <div className={`menu ${align === "left" ? "left" : ""}`}>{children(() => setOpen(false))}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------ Toast */
type Toast = { id: number; kind: "success" | "error" | "info"; title: string; description?: string };
const ToastCtx = createContext<(t: Omit<Toast, "id">) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setToasts((all) => [...all.slice(-3), { ...t, id }]);
    setTimeout(() => setToasts((all) => all.filter((x) => x.id !== id)), t.kind === "error" ? 6000 : 3800);
  }, []);
  const Icon = { success: CheckCircle2, error: AlertCircle, info: Info };
  return (
    <ToastCtx.Provider value={push}>
      {children}
      {createPortal(
        <div className="toasts" aria-live="polite">
          {toasts.map((t) => {
            const I = Icon[t.kind];
            return (
              <div key={t.id} className={`toast ${t.kind}`}>
                <I size={18} />
                <div style={{ flex: 1 }}>
                  <div className="t-title">{t.title}</div>
                  {t.description && <div className="t-desc">{t.description}</div>}
                </div>
                <button
                  className="btn btn-ghost btn-sm btn-icon"
                  aria-label="Dismiss"
                  onClick={() => setToasts((all) => all.filter((x) => x.id !== t.id))}
                >
                  <X size={14} />
                </button>
              </div>
            );
          })}
        </div>,
        document.body,
      )}
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
