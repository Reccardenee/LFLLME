import { useEffect, useId, useRef, type ReactNode } from "react";

export default function Dialog({ title, children, onClose, wide }: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const heading = useId();
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    const trigger = document.activeElement;
    if (element && !element.open) {
      if (typeof element.showModal === "function") element.showModal();
      else element.setAttribute("open", "");
    }
    return () => {
      if (element?.open && typeof element.close === "function") element.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);

  return (
    <dialog
      ref={dialog}
      className={wide ? "workspace-dialog workspace-dialog-wide" : "workspace-dialog"}
      aria-labelledby={heading}
      onCancel={event => { event.preventDefault(); onClose(); }}
    >
      <header className="dialog-heading">
        <h2 id={heading}>{title}</h2>
        <button type="button" className="control" onClick={onClose}>Close</button>
      </header>
      {children}
    </dialog>
  );
}
