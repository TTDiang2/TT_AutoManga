import { useEffect, useState } from 'react';
import { FiChevronDown, FiChevronRight, FiPlus, FiSave, FiTrash2 } from 'react-icons/fi';
import { useProjectStore } from '../../store/projectStore';
import { useTranslation } from '../../hooks/useTranslation';

/**
 * P1-7/E-5: project-level consistency settings, human-editable at last.
 * style / locations / bible live in project.settings and are the ONLY
 * injection source for the agent generate path — until now their only
 * writer was PUT /api/agent/projects/{id}/settings (API/MCP). Same JSON,
 * same endpoint, both tracks read it.
 */

interface LocationEntry { name: string; prompt_block: string; }

export function ProjectSettingsPanel() {
  const { currentProject, setCurrentProject } = useProjectStore();
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [style, setStyle] = useState('');
  const [bible, setBible] = useState('');
  const [qcAutoRun, setQcAutoRun] = useState(false);
  const [locations, setLocations] = useState<LocationEntry[]>([]);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState('');

  useEffect(() => {
    const cfg = (currentProject?.settings || {}) as Record<string, unknown>;
    setStyle((cfg.style as string) || '');
    setBible((cfg.bible as string) || '');
    setLocations(Array.isArray(cfg.locations)
      ? (cfg.locations as LocationEntry[]).map(l => ({
          name: l.name || '', prompt_block: l.prompt_block || '' }))
      : []);
    setQcAutoRun(cfg.qc_auto_run === true);
  }, [currentProject]);

  if (!currentProject) return null;

  const save = async () => {
    setSaving(true);
    try {
      const resp = await fetch(
        `/api/agent/projects/${currentProject.id}/settings`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            style,
            bible,
            qc_auto_run: qcAutoRun,
            locations: locations.filter(l => l.name.trim() && l.prompt_block.trim()),
          }),
        });
      if (resp.ok) {
        // keep the store's copy in sync (agent path reads the same JSON)
        // backend stores style/bible stripped — mirror that so the UI shows
        // exactly what injection will use
        setCurrentProject({
          ...currentProject,
          settings: {
            ...(currentProject.settings || {}),
            style: style.trim(), bible: bible.trim(), qc_auto_run: qcAutoRun,
            locations: locations.filter(l => l.name.trim() && l.prompt_block.trim()),
          },
        });
        setSavedMsg(t.storyboard.settingsSaved || 'Saved!');
        setTimeout(() => setSavedMsg(''), 2000);
      } else {
        setSavedMsg(t.storyboard.settingsSaveFailed || 'Save failed');
        setTimeout(() => setSavedMsg(''), 3000);
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="proj-settings card">
      <button
        className="proj-settings-toggle"
        onClick={() => setOpen(o => !o)}
        aria-expanded={open}
      >
        {open ? <FiChevronDown size={14} /> : <FiChevronRight size={14} />}
        {t.storyboard.projectSettings || 'Project settings (style / locations / bible)'}
        {savedMsg && <span className="proj-settings-saved">{savedMsg}</span>}
      </button>
      {open && (
        <div className="proj-settings-body">
          <div className="proj-settings-field">
            <label>{t.storyboard.styleLabel || 'Style (appended to every panel prompt)'}</label>
            <textarea
              className="input textarea"
              rows={2}
              value={style}
              onChange={e => setStyle(e.target.value)}
              placeholder={t.storyboard.stylePlaceholder ||
                'chinese ink painting style, muted colors'}
            />
          </div>

          <div className="proj-settings-field">
            <label>{t.storyboard.locationsLabel || 'Location library (panels opt in via their location field)'}</label>
            {locations.map((loc, i) => (
              <div key={i} className="proj-location-row">
                <input
                  className="input"
                  style={{ width: '28%' }}
                  value={loc.name}
                  onChange={e => setLocations(ls =>
                    ls.map((l, j) => j === i ? { ...l, name: e.target.value } : l))}
                  placeholder={t.storyboard.locationName || 'name'}
                />
                <input
                  className="input"
                  style={{ flex: 1 }}
                  value={loc.prompt_block}
                  onChange={e => setLocations(ls =>
                    ls.map((l, j) => j === i ? { ...l, prompt_block: e.target.value } : l))}
                  placeholder={t.storyboard.locationBlock || 'old wooden bridge, heavy rain, lanterns'}
                />
                <button className="icon-btn" aria-label="remove"
                        onClick={() => setLocations(ls => ls.filter((_, j) => j !== i))}>
                  <FiTrash2 size={13} />
                </button>
              </div>
            ))}
            <button
              className="btn btn-secondary"
              onClick={() => setLocations(ls => [...ls, { name: '', prompt_block: '' }])}
            >
              <FiPlus size={12} /> {t.storyboard.addLocation || 'Add location'}
            </button>
          </div>

          <div className="proj-settings-field">
            <label>{t.storyboard.bibleLabel || 'Story bible (worldview, recap, continuity — injected into storyboard/enhance LLM stages)'}</label>
            <textarea
              className="input textarea"
              rows={4}
              value={bible}
              onChange={e => setBible(e.target.value)}
              placeholder={t.storyboard.biblePlaceholder ||
                'ch1: Yuki loses the jade pendant on the rain bridge'}
            />
          </div>

          <div className="proj-settings-field">
            <label className="flex items-center gap-sm" style={{ cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={qcAutoRun}
                onChange={e => setQcAutoRun(e.target.checked)}
              />
              {t.storyboard.qcAutoRun || 'Run consistency check automatically after generating all panels (default off)'}
            </label>
          </div>

          <button className="btn btn-primary" onClick={save} disabled={saving}>
            <FiSave size={13} /> {saving ? t.storyboard.settingsSaving : t.storyboard.settingsSave}
          </button>
        </div>
      )}
    </div>
  );
}
