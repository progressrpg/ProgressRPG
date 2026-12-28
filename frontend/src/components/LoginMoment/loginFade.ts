export const LOGIN_FADE_MS = 2000;

/** False for reduced motion, and for browsers that can't grey out the page. */
export function canPlayLoginFade(): boolean {
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return false;

  const supports = window.CSS?.supports?.bind(window.CSS);
  return Boolean(
    supports?.("backdrop-filter", "grayscale(1)") ||
      supports?.("-webkit-backdrop-filter", "grayscale(1)")
  );
}
