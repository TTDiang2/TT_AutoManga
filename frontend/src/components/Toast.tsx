import { useEffect } from 'react';
import { useToastStore } from '../store/toastStore';

/** Renders the global toast (see store/toastStore.ts). Mounted once in App. */
export function ToastHost() {
  const message = useToastStore((s) => s.message);
  const visible = useToastStore((s) => s.visible);
  const hideToast = useToastStore((s) => s.hideToast);

  useEffect(() => {
    if (!visible) return;
    const t = window.setTimeout(hideToast, 2600);
    return () => window.clearTimeout(t);
  }, [visible, message, hideToast]);

  if (!visible) return null;
  return (
    <div className="toast-host">
      <div className="toast" role="status" aria-live="polite">
        {message}
      </div>
    </div>
  );
}
