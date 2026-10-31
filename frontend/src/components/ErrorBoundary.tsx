import { Component, type ErrorInfo, type ReactNode } from 'react';
import { useProjectStore } from '../store/projectStore';
import { useTranslation } from '../hooks/useTranslation';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

/**
 * App-level crash guard (audit UIX-001). A single malformed panel (e.g. an
 * agent-written panel without a `prompt` field) used to unmount the whole
 * React tree — and because `activeTab` is persisted, every reload crashed
 * again with no way back except clearing localStorage.
 *
 * The boundary keeps the sidebar alive, offers a retry, and a "back to
 * Storyboard" escape that resets the persisted tab so the crash cannot
 * lock the user out. (App.tsx keys the boundary by activeTab, so switching
 * tabs also gives a fresh boundary.)
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' };

  static getDerivedStateFromError(error: unknown): State {
    return {
      hasError: true,
      message: error instanceof Error ? error.message : String(error),
    };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error('[ErrorBoundary]', error, info.componentStack);
  }

  render() {
    if (!this.state.hasError) return this.props.children;
    return (
      <ErrorFallback
        message={this.state.message}
        onRetry={() => this.setState({ hasError: false, message: '' })}
      />
    );
  }
}

function ErrorFallback({ message, onRetry }: { message: string; onRetry: () => void }) {
  const { t } = useTranslation();
  return (
    <div className="error-boundary-fallback" role="alert">
      <h3>{t.error.title}</h3>
      <p>{t.error.description}</p>
      {message && <pre className="error-boundary-detail">{message}</pre>}
      <div className="flex gap-sm">
        <button
          className="btn btn-secondary"
          onClick={() => {
            // Reset the persisted tab so a reload can't re-crash into the
            // same broken tab, then remount.
            useProjectStore.getState().setActiveTab('storyboard');
            onRetry();
          }}
        >
          {t.error.backToStoryboard}
        </button>
        <button className="btn btn-primary" onClick={onRetry}>
          {t.error.retry}
        </button>
      </div>
    </div>
  );
}
