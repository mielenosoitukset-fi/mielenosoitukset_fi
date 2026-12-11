import { forwardRef, useEffect, useId, useImperativeHandle, useRef, useState } from 'react';
// Quill's theme stays with the form, so the placeholder below and the editor look the same.
import 'react-quill-new/dist/quill.snow.css';
import type { DescriptionEditorHandle, DescriptionEditorProps } from './DescriptionEditor';
import type { DraftDelta } from './draft';
import { loadDescriptionEditor, whenIdle } from './deferred';

type Pending = { kind: 'html'; html: string } | { kind: 'delta'; delta: DraftDelta };

type LazyDescriptionEditorProps = DescriptionEditorProps & {
  /** Notice and reload label shown when the editor's code could not be loaded. */
  unavailable: { notice: string; reload: string };
};

/**
 * The description editor with Quill loaded after the form renders.
 *
 * Quill and its dependencies are the largest part of the submit page's script
 * and the editor sits on the second step, so the first step does not wait for
 * them. The handle works before Quill has loaded: a document set through it
 * (draft restore, Facebook import) is kept and applied once the editor mounts,
 * after its own initial document, as if Quill had been there all along.
 *
 * If the code cannot be loaded, a notice says so and offers a reload: Chromium
 * keeps a failed dynamic import for the life of the page, and the draft is
 * written on pagehide, so a reload keeps what the visitor has filled in. A click
 * on the editor still tries again, which works where the browser refetches.
 */
export const LazyDescriptionEditor = forwardRef<DescriptionEditorHandle, LazyDescriptionEditorProps>(
  function LazyDescriptionEditor({ unavailable, ...props }, ref) {
    const [Editor, setEditor] = useState<typeof import('./DescriptionEditor').DescriptionEditor | null>(null);
    const [failed, setFailed] = useState(false);
    const noticeId = useId();
    const inner = useRef<DescriptionEditorHandle>(null);
    const pending = useRef<Pending | null>(null);
    const placeholder = useRef<HTMLDivElement>(null);
    const load = useRef<() => void>(() => undefined);
    // A click on the placeholder moves focus into the editor once it has mounted.
    const focusWhenReady = useRef(false);

    useEffect(() => {
      let cancelled = false;
      load.current = () => {
        void loadDescriptionEditor().then((module) => {
          if (!cancelled) setEditor(() => module.DescriptionEditor);
        }).catch((error) => {
          console.error('Could not load the description editor', error);
          if (!cancelled) setFailed(true);
        });
      };
      const cancelIdle = whenIdle(() => load.current());
      // Load at once when the editor's step is shown before the browser was idle.
      const node = placeholder.current;
      const observer = node && typeof IntersectionObserver === 'function'
        ? new IntersectionObserver((entries) => { if (entries.some((entry) => entry.isIntersecting)) load.current(); })
        : null;
      if (node) observer?.observe(node);
      return () => { cancelled = true; cancelIdle(); observer?.disconnect(); };
    }, []);

    useEffect(() => {
      if (!Editor) return;
      const next = pending.current;
      if (next && inner.current) {
        pending.current = null;
        if (next.kind === 'html') inner.current.setHtml(next.html);
        else inner.current.setDelta(next.delta);
      }
      if (focusWhenReady.current) {
        focusWhenReady.current = false;
        document.getElementById('editor-container')?.querySelector<HTMLElement>('.ql-editor')?.focus();
      }
    }, [Editor]);

    useImperativeHandle(ref, () => ({
      setHtml(html: string) {
        if (inner.current) inner.current.setHtml(html);
        else pending.current = { kind: 'html', html };
      },
      setDelta(delta: DraftDelta | null) {
        if (inner.current) inner.current.setDelta(delta);
        else if (delta?.ops?.length) pending.current = { kind: 'delta', delta };
      },
      getHtml() {
        if (inner.current) return inner.current.getHtml();
        return pending.current?.kind === 'html' ? pending.current.html : props.initialHtml;
      },
      getDelta() {
        if (inner.current) return inner.current.getDelta();
        return pending.current?.kind === 'delta' ? pending.current.delta : props.initialDelta ?? null;
      },
    }), [props.initialHtml, props.initialDelta]);

    if (Editor) return <Editor ref={inner} {...props} />;
    // The same boxes as the loaded editor: Quill's toolbar groups (see TOOLBAR in
    // DescriptionEditor) with inert buttons, so the toolbar wraps the same way at every
    // width and nothing moves when Quill arrives.
    return (<>
      <div className="editor-container" id="editor-container" ref={placeholder} aria-busy={!failed}
        onPointerDown={() => { focusWhenReady.current = true; load.current(); }}>
        <div className="ql-toolbar ql-snow" aria-hidden="true" style={{ pointerEvents: 'none' }}>
          {[0, 1, 2].map((group) => <span className="ql-formats" key={group}>
            <button type="button" tabIndex={-1} disabled /><button type="button" tabIndex={-1} disabled />
          </span>)}
        </div>
        <div className="ql-container ql-snow"><div className="ql-editor" /></div>
      </div>
      {/* The alert may appear while this step is still hidden; the button carries the
          reason too, so tabbing to it reads why a reload is offered. */}
      {failed && <div className="cache-notice" role="alert">
        <span id={noticeId}>{unavailable.notice}</span>
        <button type="button" aria-describedby={noticeId} onClick={() => window.location.reload()}>
          {unavailable.reload}
        </button>
      </div>}
    </>);
  },
);
