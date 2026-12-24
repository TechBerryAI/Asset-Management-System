import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';

/**
 * Success confirmation after an action finishes ("Asset added").
 *
 * Errors stay next to the form that caused them. A notice only confirms that
 * something worked, and it stays visible across page changes so a save that
 * opens another page still shows what happened.
 */

type NoticeApi = { notify: (message: string, title?: string) => void };

// Without a provider (for example in a page test) notices are simply not shown.
const NoticeContext = createContext<NoticeApi>({ notify: () => undefined });

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notice, setNotice] = useState<{ id: number; title: string; message: string } | null>(null);
  const nextId = useRef(1);
  const titleId = useId();

  const notify = useCallback((message: string, title = 'Success') => {
    setNotice({ id: nextId.current++, title, message });
  }, []);

  const dismiss = useCallback(() => setNotice(null), []);

  useEffect(() => {
    if (!notice) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') dismiss();
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [notice, dismiss]);

  const value = useMemo(() => ({ notify }), [notify]);

  return (
    <NoticeContext.Provider value={value}>
      {children}
      {notice ? (
        <div className="modal-backdrop notice-backdrop" onClick={dismiss}>
          <div
            className="modal confirm-modal success-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            key={notice.id}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="success-modal-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M20 6 9 17l-5-5" />
              </svg>
            </div>
            <p className="confirm-kicker">Asset Management</p>
            <h3 id={titleId}>{notice.title}</h3>
            <p>{notice.message}</p>
            <div className="form-actions">
              <button type="button" className="btn primary" onClick={dismiss} autoFocus>
                Done
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </NoticeContext.Provider>
  );
}

export function useNotice(): NoticeApi {
  return useContext(NoticeContext);
}
