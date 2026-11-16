import { useEffect, useState } from 'react';
import { FiAlertCircle, FiCheckCircle, FiX } from 'react-icons/fi';
import { useProjectStore } from '../../store/projectStore';
import { useTranslation } from '../../hooks/useTranslation';

/**
 * M2-T1 first-run onboarding: consumes GET /api/agent/doctor (the same
 * data as the doctor CLI) and shows ONLY the failing checks with their
 * fix commands. Dismissed for the session via localStorage — it never
 * nags once everything is green, and the tagger entry explicitly offers
 * reusing an existing local model dir (e.g. kohya_ss's downloads).
 */

interface Check {
  id: string;
  name: string;
  ok: boolean;
  detail: string;
  fix: string;
}

const DISMISS_KEY = 'automanga.onboardingDismissed';

const ACTION_LABELS: Record<string, { en: string; zh: string; tab?: string }> = {
  swarmui: { en: 'Start SwarmUI (launcher: start-swarmui.bat)', zh: '启动 SwarmUI（start-swarmui.bat）' },
  llm: { en: 'Configure the LLM endpoint in Settings', zh: '到 Settings 配置 LLM 端点', tab: 'settings' },
  'dep-onnxruntime': { en: 'pip install -r backend/requirements-inference.txt', zh: 'pip install -r backend/requirements-inference.txt' },
  tagger: { en: 'Point tagger model_dirs at an existing WD14 download (e.g. kohya_ss) in Settings, or use a model once to auto-download', zh: '在 Settings 里把 tagger model_dirs 指向已有 WD14 模型目录（如 kohya_ss），或首次使用时自动下载', tab: 'settings' },
};

export function OnboardingPanel() {
  const { setActiveTab } = useProjectStore();
  const { t, language } = useTranslation();
  const [checks, setChecks] = useState<Check[] | null>(null);
  const [dismissed, setDismissed] = useState(
    () => localStorage.getItem(DISMISS_KEY) === '1');

  useEffect(() => {
    fetch('/api/agent/doctor')
      .then(r => r.json())
      .then(d => setChecks((d.checks || []).filter((c: Check) => !c.ok)))
      .catch(() => setChecks([]));   // backend unreachable: the error boundary
                                     // / offline UX handles it elsewhere
  }, []);

  if (dismissed || checks === null || checks.length === 0) return null;

  return (
    <div className="onboarding-panel card" role="status">
      <div className="flex items-center justify-between">
        <strong className="flex items-center gap-sm">
          <FiAlertCircle size={14} />
          {(t.onboarding?.titleN || 'Setup checklist — {n} item(s) not ready')
            .replace('{n}', String(checks.length))}
        </strong>
        <button
          className="icon-btn"
          aria-label="dismiss"
          onClick={() => {
            localStorage.setItem(DISMISS_KEY, '1');
            setDismissed(true);
          }}
        >
          <FiX size={14} />
        </button>
      </div>
      <ul className="onboarding-list">
        {checks.map(c => {
          const action = ACTION_LABELS[c.id];
          return (
            <li key={c.id} className="onboarding-item">
              <span className="flex items-center gap-sm">
                <FiAlertCircle size={12} style={{ color: '#b37200', flexShrink: 0 }} />
                <span>
                  <strong>{c.name}</strong>
                  <span className="text-xs" style={{ marginLeft: 6, color: 'var(--text-muted)' }}>
                    {c.detail}
                  </span>
                </span>
              </span>
              {action && (
                <button
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    if (action.tab) setActiveTab(action.tab as 'settings');
                  }}
                >
                  {language === 'zh' ? action.zh : action.en}
                </button>
              )}
            </li>
          );
        })}
      </ul>
      <span className="text-xs text-muted flex items-center gap-sm">
        <FiCheckCircle size={11} />
        {t.onboarding?.hint || 'Storyboard, layout and export work without SwarmUI — only image generation needs it.'}
      </span>
    </div>
  );
}
