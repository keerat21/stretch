import { useEffect, useRef, type ReactNode } from "react";

type Props = { titleId: string; onClose: () => void; children: ReactNode };

/** A box over the page. Used for logging in and for posting a video. */
export function Popup({ titleId, onClose, children }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);

  // showModal gives us the hard parts for free: Escape closes it, and the
  // keyboard cannot wander off into the page behind.
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  return (
    <dialog
      ref={dialog}
      className="popup"
      aria-labelledby={titleId}
      onCancel={(event) => {
        // Closing the file picker also sends a "cancel", which is not for us.
        if (event.target !== dialog.current) return;
        event.preventDefault(); // let React remove it, so the two never disagree
        onClose();
      }}
    >
      {children}
    </dialog>
  );
}
