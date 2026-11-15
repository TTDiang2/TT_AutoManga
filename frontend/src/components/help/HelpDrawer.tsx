import { useState } from 'react';
import { FiHelpCircle, FiX } from 'react-icons/fi';
import { useTranslation } from '../../hooks/useTranslation';

/**
 * M2-T2 in-app help: the five key workflows from docs/USER_GUIDE.md,
 * condensed. Human-facing only — agents read AGENTS.md/SKILL.md.
 */

const SECTIONS = [
  {
    id: 'setup',
    en: { title: '1 · Setup', steps: [
      'run.bat → http://127.0.0.1:5180 (auto-opens if already running).',
      'start-swarmui.bat for image generation — storyboard/layout/export work without it.',
      'Settings: LLM endpoint + key → Test Connection; Probe Vision is optional (WD14 works offline).',
      'Run python -m backend.doctor anytime for a full checkup.',
    ] },
    zh: { title: '1 · 安装与连接', steps: [
      'run.bat → http://127.0.0.1:5180（已运行则直接打开）。',
      '出图需 start-swarmui.bat——分镜/排版/导出无需它。',
      'Settings：LLM 端点 + key → 测试连接；"探测视觉"可选（WD14 离线可用）。',
      '随时可跑 python -m backend.doctor 全面体检。',
    ] },
  },
  {
    id: 'storyboard',
    en: { title: '2 · Storyboard', steps: [
      'Paste novel text → Generate, or add panels by hand.',
      'Each panel: scene, characters, dialogue ("Name：line" marks the speaker), shot, composition.',
      'Maintain characters on the Characters page — their appearance text is injected into every related prompt.',
      'Project settings (style / locations / bible) power cross-chapter continuity.',
    ] },
    zh: { title: '2 · 分镜', steps: [
      '粘贴小说 → 生成分镜，或手动添加。',
      '每格：场景、角色、台词（"角色：台词"标记说话人）、shot、composition。',
      'Characters 页维护角色——外貌描述会注入每张相关 prompt。',
      '项目设定（风格/地点库/故事圣经）支撑跨章连续性。',
    ] },
  },
  {
    id: 'generate',
    en: { title: '3 · Generate', steps: [
      'Assets page: generate per panel or Generate All.',
      'Transparent PNGs (floating characters / SFX): check remove background.',
      'Appearance drift? Run the consistency check on the Storyboard page and regenerate flagged panels.',
    ] },
    zh: { title: '3 · 出图', steps: [
      'Assets 页：逐格或一键生成。',
      '透明 PNG（浮空角色/SFX）：勾选 remove background。',
      '发现外貌漂移？到 Storyboard 页跑一致性检查，重生成不合格格子。',
    ] },
  },
  {
    id: 'compose',
    en: { title: '4 · Layout', steps: [
      'Composer: template browser (filter by kind/slot count, favorites) — click to apply.',
      'Bubbles are auto-placed; drag to fix overlaps. "Auto Pages" previews the plan first.',
      'Custom slanted layouts: save your own templates.',
    ] },
    zh: { title: '4 · 排版', steps: [
      'Composer：模板浏览器（按类型/格数筛选、收藏）——点选即用。',
      '气泡自动排布；拖拽微调重叠。"Auto Pages" 先预览规划再应用。',
      '自定义斜切排版可保存为自己的模板。',
    ] },
  },
  {
    id: 'export',
    en: { title: '5 · Export', steps: [
      'Composer → Export: PDF/ZIP, optional page numbers, scale up to 8×.',
      'The page thumbnails ARE the export rendering — what you see is what ships.',
    ] },
    zh: { title: '5 · 导出', steps: [
      'Composer → Export：PDF/ZIP，可加页码，倍率最高 8×。',
      '页面缩略图就是导出渲染——所见即所得。',
    ] },
  },
];

export function HelpDrawer() {
  const { t, language } = useTranslation();
  const [open, setOpen] = useState(false);

  return (
    <>
      <button
        type="button"
        className="help-btn"
        aria-label={t.help?.title || 'Help'}
        title={t.help?.title || 'Help'}
        onClick={() => setOpen(true)}
      >
        <FiHelpCircle size={18} />
      </button>
      {open && (
        <div className="tpl-browser-overlay" onClick={() => setOpen(false)} role="presentation">
          <div className="tpl-browser help-drawer" onClick={e => e.stopPropagation()}>
            <div className="tpl-browser-header">
              <strong>{t.help?.title || 'Help'}</strong>
              <button className="tpl-browser-close" onClick={() => setOpen(false)} aria-label="close">
                <FiX size={16} />
              </button>
            </div>
            <p className="text-xs text-muted" style={{ marginTop: -8 }}>
              {t.help?.fullGuide || 'Full manual: docs/USER_GUIDE.md'}
            </p>
            {SECTIONS.map(sec => {
              const body = language === 'zh' ? sec.zh : sec.en;
              return (
                <div key={sec.id} className="help-section">
                  <div className="help-section-title">{body.title}</div>
                  <ul>
                    {body.steps.map((step, i) => <li key={i}>{step}</li>)}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </>
  );
}
