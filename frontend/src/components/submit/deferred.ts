/**
 * Loading for the wizard's heavy widgets (rich text editor, date picker).
 *
 * They are not needed to show or start the form, so they load after it has
 * rendered: when the browser is idle (within two seconds), or at once when a
 * field that needs one becomes visible or is focused. Each module loads once.
 */
export function whenIdle(run: () => void): () => void {
  if (typeof window.requestIdleCallback === 'function') {
    const id = window.requestIdleCallback(run, { timeout: 2000 });
    return () => window.cancelIdleCallback(id);
  }
  const id = window.setTimeout(run, 200);
  return () => window.clearTimeout(id);
}

/**
 * Loads a module once and shares the result. A failed load (a network drop, a
 * deploy that replaced the chunk) is forgotten, so the next use tries again.
 */
function loadOnce<T>(load: () => Promise<T>): () => Promise<T> {
  let pending: Promise<T> | undefined;
  return () => pending ??= load().catch((error: unknown) => {
    pending = undefined;
    throw error;
  });
}

export const loadDescriptionEditor = loadOnce(() => import('./DescriptionEditor'));

export const loadDatePicker = loadOnce(() => import('flatpickr'));
