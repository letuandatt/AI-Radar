import { useAccess } from '../../identity';
import { Link, NavLink, Outlet, useLocation, useMatch } from 'react-router-dom';
import { ArrowLeft, Moon, Radio, SlidersHorizontal, Sun } from 'lucide-react';
import { useEffect, useRef } from 'react';

import { useTheme } from '../../theme';
import { ChatWidget } from '../chat/ChatWidget';

export function Header({ admin = false, accounts = false }: { admin?: boolean; accounts?: boolean }) {
  const { viewer } = useAccess();
  const { theme, toggle } = useTheme();

  return (
    <header className="site-header">
      <Link to="/" className="brand" aria-label="AI-Radar home">
        <Radio size={26} />
        <span>
          ai<span className="brand-dot">.</span>radar
        </span>
      </Link>

      {accounts ? null : admin ? (
        <nav aria-label="Admin dashboard">
          <NavLink to="/admin" end>AI monitoring</NavLink>
          <NavLink to="/admin/notifications">Notifications</NavLink>
          <NavLink to="/admin/integrations">Integrations</NavLink>
          {viewer?.permissions.includes('accounts.manage') && <NavLink to="/admin/accounts">Accounts</NavLink>}
        </nav>
      ) : (
        <nav aria-label="Main navigation">
          <NavLink to="/" end>The feed</NavLink>
          <NavLink to="/knowledge">Explore</NavLink>
          <NavLink to="/digest">Daily digest</NavLink>
        </nav>
      )}

      <div className="header-actions">
        <button
          className="icon-button"
          onClick={toggle}
          aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
        >
          {theme === 'dark' ? <Sun size={19} /> : <Moon size={19} />}
        </button>

        {admin ? (
          <Link to="/" className="text-link space-link" aria-label="Back to feed">
            <ArrowLeft size={17} />
            <span className="preferences">Back to feed</span>
          </Link>
        ) : (
          <Link
            to="/settings"
            className="text-link space-link"
            aria-label="Your space"
          >
            <span className="preferences">Your space</span>
            <SlidersHorizontal size={17} />
          </Link>
        )}
      </div>
    </header>
  );
}

export function AppLayout({ accounts = false }: { accounts?: boolean } = {}) {
  const { can } = useAccess();
  const admin = Boolean(useMatch('/admin/*')) && !accounts && can('monitoring.read');
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' });
    main.current?.focus({ preventScroll: true });
  }, [pathname]);

  return (
    <>
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>

      <div className="site-shell">
        <Header admin={admin} accounts={accounts} />

        {import.meta.env.MODE === 'mock' && (
          <div className="demo-notice">
            {admin || accounts ? 'DESIGN PREVIEW · Sample data' : 'DESIGN PREVIEW · Sample articles, not live news'}
          </div>
        )}

        <main id="main-content" ref={main} tabIndex={-1}>
          <Outlet />
        </main>

        <footer className="site-footer">
          <Link to="/" className="brand">
            <Radio size={20} />
            <span>ai.radar</span>
          </Link>
          <p>A little less noise. A lot more perspective.</p>
          <span>Made for the curious.</span>
        </footer>
      </div>
      {!admin && !accounts && can('chat.ask') && <ChatWidget />}
    </>
  );
}