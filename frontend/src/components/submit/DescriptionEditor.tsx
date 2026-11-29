import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react';
import ReactQuill from 'react-quill-new';
import 'react-quill-new/dist/quill.snow.css';
import type { DraftDelta } from './draft';
import type { EditorToolbarLabels } from './types';

/**
 * Rich text description editor.
 *
 * Wraps Quill (via react-quill-new, the React 19 compatible fork) instead of the
 * legacy global `quill` script. The component stays uncontrolled because Quill
 * owns its own document; the parent receives HTML for the submitted field and
 * the Delta for draft storage.
 */
export type DescriptionEditorHandle = {
  /** Replace the document from HTML (Facebook import). */
  setHtml: (html: string) => void;
  /** Restore a stored draft document silently. */
  setDelta: (delta: DraftDelta | null) => void;
  /** Current editor HTML, or '' when the editor is unavailable. */
  getHtml: () => string;
  /** Current document as a bounded Delta, or null. */
  getDelta: () => DraftDelta | null;
};

type DescriptionEditorProps = {
  initialHtml: string;
  initialDelta?: DraftDelta | null;
  onChange: (html: string, delta: DraftDelta | null) => void;
  ariaLabel: string;
  toolbarLabels: EditorToolbarLabels;
  describedBy?: string;
};

const TOOLBAR = [
  ['bold', 'italic'],
  ['link', 'blockquote'],
  [{ list: 'ordered' }, { list: 'bullet' }],
];

function toolbarKey(button: HTMLButtonElement): string {
  const format = Array.from(button.classList).find((name) => name.startsWith('ql-'))?.slice(3) ?? '';
  return button.value ? `${format}:${button.value}` : format;
}

/**
 * Quill captures Tab and Shift+Tab to insert tabs and indent lists, which traps
 * a keyboard user inside the field (WCAG 2.1.2). Switching those bindings off
 * lets Tab move on to the next control; the toolbar still offers the lists.
 */
const KEYBOARD = {
  bindings: {
    tab: false,
    'remove tab': false,
    indent: false,
    outdent: false,
    'indent code-block': false,
    'outdent code-block': false,
  },
};

export const DescriptionEditor = forwardRef<DescriptionEditorHandle, DescriptionEditorProps>(
  function DescriptionEditor({ initialHtml, initialDelta, onChange, ariaLabel, toolbarLabels, describedBy }, ref) {
    const quillRef = useRef<ReactQuill>(null);
    const onChangeRef = useRef(onChange);
    onChangeRef.current = onChange;
    const restoredRef = useRef(false);

    const getEditor = () => quillRef.current?.getEditor();

    useImperativeHandle(ref, () => ({
      setHtml(html: string) {
        const editor = getEditor();
        if (!editor) return;
        // Quill 2 takes an object here; Quill 1 took a bare HTML string.
        const contents = editor.clipboard.convert({ html });
        editor.setContents(contents, 'silent');
        onChangeRef.current(editor.root.innerHTML, editor.getContents() as DraftDelta);
      },
      setDelta(next: DraftDelta | null) {
        const editor = getEditor();
        if (!editor || !next?.ops?.length) return;
        editor.setContents(next as never, 'silent');
        onChangeRef.current(editor.root.innerHTML, next);
      },
      getHtml() {
        return getEditor()?.root.innerHTML ?? '';
      },
      getDelta() {
        const contents = getEditor()?.getContents();
        return (contents as DraftDelta | undefined) ?? null;
      },
    }));

    // Quill names its toolbar buttons in English ("bold", "list: ordered"); a Finnish
    // screen reader should hear Finnish names.
    useEffect(() => {
      const toolbarNames: Record<string, string> = {
        bold: toolbarLabels.bold, italic: toolbarLabels.italic, link: toolbarLabels.link,
        blockquote: toolbarLabels.blockquote, 'list:ordered': toolbarLabels.orderedList, 'list:bullet': toolbarLabels.bulletList,
      };
      const toolbar = getEditor()?.getModule('toolbar') as { container?: HTMLElement } | undefined;
      toolbar?.container?.querySelectorAll<HTMLButtonElement>('button').forEach((button) => {
        const name = toolbarNames[toolbarKey(button)];
        if (!name) return;
        button.setAttribute('aria-label', name);
        button.setAttribute('title', name);
      });
    }, [toolbarLabels]);

    // Restore a stored draft once, after Quill has mounted.
    useEffect(() => {
      if (restoredRef.current) return;
      restoredRef.current = true;
      const editor = getEditor();
      if (!editor) return;
      if (initialDelta?.ops?.length) {
        editor.setContents(initialDelta as never, 'silent');
        onChangeRef.current(editor.root.innerHTML, initialDelta);
      } else if (initialHtml) {
        editor.setContents(editor.clipboard.convert({ html: initialHtml }), 'silent');
      }
    }, [initialDelta, initialHtml]);

    // Quill ignores aria props on its wrapper. The editable area needs a role and a name of its own.
    useEffect(() => {
      const editor = getEditor();
      if (!editor) return;
      const root = editor.root;
      root.setAttribute('role', 'textbox');
      root.setAttribute('aria-multiline', 'true');
      root.setAttribute('aria-label', ariaLabel);
      if (describedBy) root.setAttribute('aria-describedby', describedBy);
    }, [ariaLabel, describedBy]);

    return (
      <div className="editor-container" id="editor-container">
        <ReactQuill
          ref={quillRef}
          theme="snow"
          modules={{ toolbar: TOOLBAR, keyboard: KEYBOARD }}
          defaultValue=""
          aria-label={ariaLabel}
          aria-describedby={describedBy}
          onChange={() => {
            const editor = getEditor();
            if (!editor) return;
            onChangeRef.current(editor.root.innerHTML, editor.getContents() as DraftDelta);
          }}
        />
      </div>
    );
  },
);
