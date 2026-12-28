import React, { useEffect } from "react";
import { createPortal } from "react-dom";
import Button from "../Button/Button";
import { LOGIN_FADE_MS } from "./loginFade";
import styles from "./LoginMomentFade.module.scss";

interface LoginMomentFadeProps {
  /** Called when the fade finishes or is skipped. Must be referentially stable. */
  onDone: () => void;
}

/**
 * Fades the page underneath from greyscale to its normal colours. Plays by
 * itself; Skip, a click anywhere or Escape ends it early.
 */
export default function LoginMomentFade({ onDone }: LoginMomentFadeProps): React.ReactPortal {
  useEffect(() => {
    // A timer rather than `animationend`, which never fires if the user's own
    // styles or settings remove the animation.
    const timer = setTimeout(onDone, LOGIN_FADE_MS);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onDone();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [onDone]);

  // The Skip button has no handler of its own: its clicks bubble to the root.
  return createPortal(
    <div className={styles.root} role="region" aria-label="Welcome animation" onClick={onDone}>
      <Button className={styles.skip}>Skip</Button>
      <div
        className={styles.grey}
        style={{ animationDuration: `${LOGIN_FADE_MS}ms` }}
        aria-hidden="true"
      />
    </div>,
    document.body
  );
}
