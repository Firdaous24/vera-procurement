import { useEffect, useRef, useState, type ReactNode } from "react";

/** A button that unfolds a short list. Escape, a choice or a click elsewhere closes it. */
export function Popover({
  label,
  className,
  name,
  here = false,
  children
}: {
  label: ReactNode;
  className: string;
  /** Spoken in place of the label, when the label is only a drawing. */
  name?: string;
  here?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPress = (event: MouseEvent) => {
      if (event.target instanceof Node && !box.current?.contains(event.target)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("mousedown", onPress);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPress);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div
      className="pop"
      ref={box}
      onBlur={(event) => {
        if (event.relatedTarget && !box.current?.contains(event.relatedTarget)) setOpen(false);
      }}
    >
      <button
        ref={button}
        type="button"
        className={here ? `${className} here` : className}
        aria-label={name}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {label}
      </button>
      <div className={open ? "popover open" : "popover"} onClick={() => setOpen(false)}>
        {children}
      </div>
    </div>
  );
}
