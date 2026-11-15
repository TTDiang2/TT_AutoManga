import { useEffect, useMemo, useState } from 'react';
import { FiX, FiStar, FiSearch } from 'react-icons/fi';
import { useTranslation } from '../../hooks/useTranslation';

/**
 * C-2 template browser: thumbnail grid replacing the bare <select>.
 * Catalog (incl. thumbnails) comes from GET /api/agent/templates/thumbnails
 * — 27 builtins + diagonal + legacy-transcribed + webtoon + dynamic + saved
 * user templates, geometry rendered by the backend (no SwarmUI needed).
 * Favorites persist in localStorage; recents are recorded by the store on
 * apply. Click = fetch full geometry + apply to the current page.
 */

interface ThumbEntry {
  template_id: string;
  name: string;
  nameZh: string;
  kind: 'builtin' | 'webtoon' | 'dynamic' | 'diagonal' | 'legacy' | 'user' | 'rows';
  slots: number;
  width: number;
  height: number;
  thumbnail_url: string;
}

const FAV_KEY = 'automanga.tplFavorites';
const RECENT_KEY = 'automanga.tplRecent';

function readIds(key: string): string[] {
  try { return JSON.parse(localStorage.getItem(key) || '[]'); } catch { return []; }
}

const KIND_ORDER: ThumbEntry['kind'][] = [
  'builtin', 'diagonal', 'legacy', 'webtoon', 'dynamic', 'user', 'rows',
];

export function TemplateBrowser({ onClose, onPick }: {
  onClose: () => void;
  onPick: (entry: ThumbEntry) => void;
}) {
  const { t, language } = useTranslation();
  const [catalog, setCatalog] = useState<ThumbEntry[]>([]);
  const [failed, setFailed] = useState(false);
  const [kindFilter, setKindFilter] = useState<'all' | ThumbEntry['kind']>('all');
  const [slotFilter, setSlotFilter] = useState<'all' | string>('all');
  const [favorites, setFavorites] = useState<string[]>(() => readIds(FAV_KEY));
  const [recent] = useState<string[]>(() => readIds(RECENT_KEY));

  useEffect(() => {
    fetch('/api/agent/templates/thumbnails?scale=0.2')
      .then(r => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then(d => setCatalog(d.thumbnails || []))
      .catch(() => setFailed(true));
  }, []);

  const kinds = useMemo(() => {
    const present = new Set(catalog.map(e => e.kind));
    return KIND_ORDER.filter(k => present.has(k));
  }, [catalog]);

  const filtered = useMemo(() => catalog.filter(e =>
    (kindFilter === 'all' || e.kind === kindFilter) &&
    (slotFilter === 'all' || String(e.slots) === slotFilter)
  ), [catalog, kindFilter, slotFilter]);

  const recentEntries = recent
    .map(id => catalog.find(e => e.template_id === id))
    .filter((e): e is ThumbEntry => !!e);

  const toggleFav = (id: string) => {
    setFavorites(prev => {
      const next = prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id];
      try { localStorage.setItem(FAV_KEY, JSON.stringify(next)); } catch { /* noop */ }
      return next;
    });
  };

  const slotCounts = useMemo(
    () => Array.from(new Set(catalog.map(e => e.slots))).sort((a, b) => a - b),
    [catalog]);

  const label = (e: ThumbEntry) =>
    language === 'zh' ? (e.nameZh || e.name) : e.name;

  return (
    <div className="tpl-browser-overlay" onClick={onClose} role="presentation">
      <div className="tpl-browser" onClick={e => e.stopPropagation()}>
        <div className="tpl-browser-header">
          <strong>{t.composer.templates}</strong>
          <button className="tpl-browser-close" onClick={onClose} aria-label="close">
            <FiX size={16} />
          </button>
        </div>

        {failed && (
          <div className="tpl-browser-error">
            {t.composer.templateCatalogFailed || 'Template catalog unavailable (backend offline) — the classic dropdown still works.'}
          </div>
        )}

        <div className="tpl-browser-filters">
          <div className="tpl-filter-chips">
            <button className={`tpl-chip ${kindFilter === 'all' ? 'active' : ''}`}
                    onClick={() => setKindFilter('all')}>
              {t.composer.filterAll || 'All'}
            </button>
            {kinds.map(k => (
              <button key={k} className={`tpl-chip ${kindFilter === k ? 'active' : ''}`}
                      onClick={() => setKindFilter(k)}>
                {t.composer[`kind_${k}` as const] || k}
              </button>
            ))}
          </div>
          <div className="tpl-filter-slots">
            <FiSearch size={12} />
            <select value={slotFilter} onChange={e => setSlotFilter(e.target.value as 'all' | string)}>
              <option value="all">{t.composer.filterAllSlots || 'any slot count'}</option>
              {slotCounts.map(n => (
                <option key={n} value={String(n)}>{n} slots</option>
              ))}
            </select>
          </div>
        </div>

        {recentEntries.length > 0 && (
          <>
            <div className="tpl-browser-group-label">
              {t.composer.recentTemplates || 'Recently used'}
            </div>
            <div className="tpl-browser-grid tpl-browser-grid-recent">
              {recentEntries.map(e => (
                <button key={`recent-${e.template_id}`} className="tpl-card"
                        onClick={() => { onPick(e); onClose(); }}>
                  <img src={e.thumbnail_url} alt={label(e)} loading="lazy" />
                  <span className="tpl-card-name">{label(e)}</span>
                  <span className="tpl-card-slots">{e.slots}</span>
                </button>
              ))}
            </div>
          </>
        )}

        <div className="tpl-browser-group-label">
          {t.composer.templates}
          {favorites.length > 0 && (
            <span className="tpl-fav-hint">
              <FiStar size={10} /> {t.composer.favHint || 'starred templates stay on top'}
            </span>
          )}
        </div>
        <div className="tpl-browser-grid">
          {filtered.length === 0 && !failed && (
            <span className="tpl-browser-empty">{t.composer.noTemplatesMatch || 'No templates match the filters.'}</span>
          )}
          {[...filtered]
            .sort((a, b) =>
              (favorites.includes(b.template_id) ? 1 : 0) - (favorites.includes(a.template_id) ? 1 : 0))
            .map(e => (
              <div key={e.template_id}
                   className={`tpl-card-wrap ${favorites.includes(e.template_id) ? 'fav' : ''}`}>
                <button className="tpl-card" onClick={() => { onPick(e); onClose(); }}
                        title={`${label(e)} — ${e.slots} slots`}>
                  <img src={e.thumbnail_url} alt={label(e)} loading="lazy" />
                  <span className="tpl-card-name">{label(e)}</span>
                  <span className="tpl-card-slots">{e.slots}</span>
                </button>
                <button
                  className="tpl-card-fav"
                  title={favorites.includes(e.template_id)
                    ? (t.composer.unfavorite || 'Remove favorite')
                    : (t.composer.favorite || 'Favorite')}
                  onClick={() => toggleFav(e.template_id)}
                >
                  <FiStar size={12} className={favorites.includes(e.template_id) ? 'starred' : ''} />
                </button>
              </div>
            ))}
        </div>
      </div>
    </div>
  );
}
