import React from "react";
import { createPortal } from "react-dom";
import { useLocation } from "react-router";
import { useLoginMomentDue } from "./useLoginMoment";
import styles from "./LoginMomentFade.module.scss";

/**
 * Keeps the header and footer grey while the timer page's code is still
 * loading, so the page doesn't flash colour before `LoginMomentFade` starts.
 */
export default function LoginMomentHold(): React.ReactPortal | null {
  const { pathname } = useLocation();
  const { isFading } = useLoginMomentDue();

  if (pathname !== "/timer" || !isFading) return null;
  return createPortal(<div className={styles.hold} aria-hidden="true" />, document.body);
}
