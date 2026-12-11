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

let editorModule: Promise<typeof import('./DescriptionEditor')> | undefined;
export const loadDescriptionEditor = () => editorModule ??= import('./DescriptionEditor');

let pickerModule: Promise<typeof import('flatpickr')> | undefined;
export const loadDatePicker = () => pickerModule ??= import('flatpickr');
