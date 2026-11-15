import { useEffect } from 'react';
import { Sidebar } from './components/layout/Sidebar';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ToastHost } from './components/Toast';
import { StoryboardTab } from './components/storyboard/StoryboardTab';
import { PromptLabTab } from './components/prompt/PromptLabTab';
import { AssetTab } from './components/assets/AssetTab';
import { ComposerTab } from './components/composer/ComposerTab';
import { ShowcaseTab } from './components/showcase/ShowcaseTab';
import { SettingsTab } from './components/settings/SettingsTab';
import { CharacterTab } from './components/characters/CharacterTab';
import { OnboardingPanel } from './components/onboarding/OnboardingPanel';
import { HelpDrawer } from './components/help/HelpDrawer';
import { useProjectStore } from './store/projectStore';
import { useTranslation } from './hooks/useTranslation';
import './styles/globals.css';

function App() {
  const { activeTab, setActiveTab, currentProject, setSettings } = useProjectStore();
  const theme = useProjectStore((s) => s.theme);
  const { t } = useTranslation();

  // Theme is a pure-frontend preference (the backend settings round-trip
  // doesn't know about it) — applied on <html> so tokens cascade everywhere.
  useEffect(() => {
    if (theme === 'dark') {
      document.documentElement.dataset.theme = 'dark';
    } else {
      delete document.documentElement.dataset.theme;
    }
  }, [theme]);

  useEffect(() => {
    fetch('/api/settings/')
      .then(res => res.json())
      .then(data => {
        setSettings({
          api: data.api,
          swarmui: data.swarmui,
          defaults: data.defaults,
          language: data.language || 'en',
        });
      })
      .catch(console.error);
  }, [setSettings]);

  const renderTab = () => {
    switch (activeTab) {
      case 'storyboard':
        return <StoryboardTab />;
      case 'prompt':
        return <PromptLabTab />;
      case 'assets':
        return <AssetTab />;
      case 'composer':
        return <ComposerTab />;
      case 'showcase':
        return <ShowcaseTab />;
      case 'settings':
        return <SettingsTab />;
      case 'characters':
        return <CharacterTab />;
      default:
        return <StoryboardTab />;
    }
  };

  const title = t.tabs[activeTab];
  const descriptions: Record<string, string> = {
    storyboard: t.storyboard.description,
    prompt: t.prompt.description,
    assets: t.assets.description,
    composer: t.composer.description,
    showcase: t.showcase.description,
    settings: t.settings.description,
    characters: t.characters.description,
  };
  const description = descriptions[activeTab] || t.storyboard.description;

  return (
    <div className="app-container">
      <Sidebar />
      <main className="main-content">
        <header className="content-header">
          <div className="content-header-row">
            <h1>{title}</h1>
            <div className="flex items-center gap-sm">
              {currentProject && (
                <button
                  type="button"
                  className="project-name-badge"
                  title={t.showcase.currentProject + ' ' + currentProject.name}
                  onClick={() => setActiveTab('showcase')}
                >
                  {currentProject.name}
                </button>
              )}
              <HelpDrawer />
            </div>
          </div>
          <p>{description}</p>
        </header>
        <OnboardingPanel />
        <div className="content-body animate-fadeIn" key={activeTab}>
          {/* key=activeTab remounts (and resets) the boundary on tab change */}
          <ErrorBoundary key={activeTab}>
            {renderTab()}
          </ErrorBoundary>
        </div>
      </main>
      <ToastHost />
    </div>
  );
}

export default App;
