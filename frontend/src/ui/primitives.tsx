// SPDX-License-Identifier: AGPL-3.0-only
import {
  useId,
  useLayoutEffect,
  useRef,
  type ComponentPropsWithoutRef,
  type ReactNode,
} from "react";

export type StatusTone = "neutral" | "ready" | "pending" | "error";

type ButtonProps = ComponentPropsWithoutRef<"button"> & {
  variant?: "primary" | "secondary" | "quiet" | "danger";
};

export function Button({ variant = "primary", type = "button", className, ...props }: ButtonProps) {
  return (
    <button
      {...props}
      type={type}
      data-variant={variant}
      className={className ? `ui-button ${className}` : "ui-button"}
    />
  );
}

type FieldText = {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
};

function useFieldIds({ id, hint, error, describedBy }: {
  id?: string;
  hint?: ReactNode;
  error?: ReactNode;
  describedBy?: string;
}) {
  const generatedId = useId();
  const controlId = id ?? generatedId;
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  const description = [describedBy, hintId, errorId].filter(Boolean).join(" ") || undefined;
  return { controlId, hintId, errorId, description };
}

function FieldMessages({ hint, error, hintId, errorId }: Omit<FieldText, "label"> & {
  hintId?: string;
  errorId?: string;
}) {
  return (
    <>
      {hintId && <small id={hintId} className="ui-field-hint">{hint}</small>}
      {errorId && <small id={errorId} className="ui-field-error" role="alert">{error}</small>}
    </>
  );
}

type TextFieldProps = FieldText & ComponentPropsWithoutRef<"input">;

export function TextField({
  label, hint, error, id, "aria-describedby": describedBy, "aria-invalid": invalid, ...props
}: TextFieldProps) {
  const { controlId, hintId, errorId, description } = useFieldIds({ id, hint, error, describedBy });
  return (
    <div className="ui-field">
      <label htmlFor={controlId}>{label}</label>
      <input
        {...props}
        id={controlId}
        aria-describedby={description}
        aria-invalid={errorId ? true : invalid}
      />
      <FieldMessages hint={hint} error={error} hintId={hintId} errorId={errorId} />
    </div>
  );
}

type SelectFieldProps = FieldText & ComponentPropsWithoutRef<"select">;

export function SelectField({
  label, hint, error, id, "aria-describedby": describedBy, "aria-invalid": invalid, ...props
}: SelectFieldProps) {
  const { controlId, hintId, errorId, description } = useFieldIds({ id, hint, error, describedBy });
  return (
    <div className="ui-field">
      <label htmlFor={controlId}>{label}</label>
      <select
        {...props}
        id={controlId}
        aria-describedby={description}
        aria-invalid={errorId ? true : invalid}
      />
      <FieldMessages hint={hint} error={error} hintId={hintId} errorId={errorId} />
    </div>
  );
}

type CheckboxFieldProps = FieldText & Omit<ComponentPropsWithoutRef<"input">, "type">;

export function CheckboxField({
  label, hint, error, id, "aria-describedby": describedBy, "aria-invalid": invalid, ...props
}: CheckboxFieldProps) {
  const { controlId, hintId, errorId, description } = useFieldIds({ id, hint, error, describedBy });
  return (
    <div className="ui-field">
      <label className="ui-checkbox">
        <input
          {...props}
          type="checkbox"
          id={controlId}
          aria-describedby={description}
          aria-invalid={errorId ? true : invalid}
        />
        {label}
      </label>
      <FieldMessages hint={hint} error={error} hintId={hintId} errorId={errorId} />
    </div>
  );
}

export function StatusLabel({ tone = "neutral", children }: {
  tone?: StatusTone;
  children: ReactNode;
}) {
  return <span className="ui-status" data-tone={tone}>{children}</span>;
}

export function Feedback({ tone = "neutral", children }: {
  tone?: StatusTone;
  children: ReactNode;
}) {
  return (
    <div className="ui-feedback" data-tone={tone} role={tone === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function Toast({ children, tone = "neutral", onDismiss }: {
  children: ReactNode;
  tone?: StatusTone;
  onDismiss: () => void;
}) {
  return (
    <div className="ui-toast">
      <Feedback tone={tone}>{children}</Feedback>
      <Button variant="quiet" onClick={onDismiss}>Dismiss</Button>
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="ui-loading" role="status">
      <span className="ui-skeleton" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function Dialog({ title, open, onClose, children, actions, variant }: {
  variant?: "menu";
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  actions?: ReactNode;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    // Some mobile keyboards resize only the visual viewport, leaving dvh unchanged.
    const viewport = window.visualViewport;
    function fitKeyboard() {
      if (!viewport || !element || viewport.scale !== 1) return;
      element.style.setProperty("--ui-viewport-height", `${viewport.height}px`);
      element.style.setProperty("--ui-viewport-top", `${viewport.offsetTop}px`);
    }
    if (open && !element.open) {
      element.showModal();
      fitKeyboard();
      viewport?.addEventListener("resize", fitKeyboard);
      viewport?.addEventListener("scroll", fitKeyboard);
    } else if (!open && element.open) element.close();
    return () => {
      viewport?.removeEventListener("resize", fitKeyboard);
      viewport?.removeEventListener("scroll", fitKeyboard);
      // Closing before unmount lets the browser restore focus to the opener.
      if (element.open) element.close();
    };
  }, [open]);

  return (
    <dialog
      ref={dialog}
      className="ui-dialog"
      data-variant={variant}
      onClick={(event) => {
        if (variant !== "menu" || event.target !== event.currentTarget) return;
        const { left, right, top, bottom } = event.currentTarget.getBoundingClientRect();
        if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) {
          onClose();
        }
      }}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <div className="ui-dialog-heading">
        <h2 id={titleId}>{title}</h2>
        {variant === "menu" && <Button variant="quiet" onClick={onClose}>Close</Button>}
      </div>
      {children}
      {variant !== "menu" && <div className="ui-dialog-actions">
        <Button variant="quiet" onClick={onClose}>Close</Button>
        {actions}
      </div>}
    </dialog>
  );
}
