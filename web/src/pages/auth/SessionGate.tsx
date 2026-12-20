import { Identity, Rotation } from '../../identity';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { getWebSession, type SessionView } from '../../api/generated';
import { resetRequests, watchUnauthorized } from '../../api/session';
import { AppLayout } from '../../components/layout/AppLayout';
import { useChatStore } from '../../store/chatStore';
import { Account, Entry } from './Views';
import './auth.css';

/** Remove capability URLs before the router or the mock worker starts. */
export function takeVerificationToken() {
  if (!['/verify-email','/reset-password'].includes(location.pathname)) return '';
  const value = new URLSearchParams(location.hash.slice(1)).get('token') ?? '';
  history.replaceState(null, '', location.pathname);
  return value;
}

type State = 'loading' | 'error' | 'legacy' | SessionView;
const notice = 'ai-radar-session-change';

export function SessionGate({ children, verification = '' }: {
  children: ReactNode; verification?: string;
}) {
  const [state, setState] = useState<State>('loading');
  const generation = useRef(0);
  const token = useRef(verification);
  const { pathname, search } = useLocation();
  const cache = useQueryClient();
  const clear = useCallback((csrf?: string) => {
    resetRequests(csrf);
    cache.clear();
    useChatStore.getState().reset();
    void useChatStore.persist.clearStorage();
  }, [cache]);

  const load = useCallback(async (changed = false) => {
    const turn = ++generation.current;
    if (changed) {
      token.current = '';
      clear();
    }
    setState('loading');
    try {
      const session = await getWebSession();
      if (turn !== generation.current) return;
      if (session === undefined) {
        setState('legacy');
        return;
      }
      if (!session?.csrf_token) throw new Error('Invalid session');
      clear(session.csrf_token);
      setState(session);
    } catch {
      if (turn === generation.current) setState('error');
    }
  }, [clear]);

  function change(session?: SessionView) {
    ++generation.current;
    token.current = '';
    if (session) {
      clear(session.csrf_token);
      setState(session);
    } else void load(true);
    try { localStorage.setItem(notice, crypto.randomUUID()); } catch { /* Storage disabled. */ }
  }

  useEffect(() => {
    void load();
    const sync = (event: StorageEvent) => {
      if (event.key === notice) void load(true);
    };
    const restored = (event: PageTransitionEvent) => { if (event.persisted) void load(true); };
    window.addEventListener('storage', sync);
    window.addEventListener('pageshow', restored);
    watchUnauthorized(() => void load(true));
    return () => {
      ++generation.current;
      window.removeEventListener('storage', sync);
      window.removeEventListener('pageshow', restored);
      watchUnauthorized();
      resetRequests();
    };
  }, [load]);

  useEffect(() => {
    if (!['/verify-email','/reset-password'].includes(pathname)) token.current = '';
  }, [pathname]);

  useEffect(() => {
    if (typeof state === 'string') return;
    const turn = generation.current;
    // Poll without extending the server's idle timeout or losing unfinished forms.
    const check = async () => {
      try {
        const next = await getWebSession();
        if (turn !== generation.current) return;
        if (!next || next.viewer?.id !== state.viewer?.id ||
            next.viewer?.role !== state.viewer?.role) void load(true);
        else if (next.csrf_token !== state.csrf_token) {
          clear(next.csrf_token);
          setState(next);
        }
      } catch {
        if (turn === generation.current) { clear(); setState('error'); }
      }
    };
    const timer = setInterval(check, 60_000);
    window.addEventListener('focus', check);
    return () => { clearInterval(timer); window.removeEventListener('focus', check); };
  }, [state, clear, load]);

  if (state === 'legacy') return children;
  if (state === 'loading') return <div className="auth-wait" role="status">Opening your space…</div>;
  if (state === 'error') return <section className="auth-wait" role="alert">
    <p>We couldn’t check your session.</p>
    <button className="pill-button" onClick={() => void load()}>Try again</button>
  </section>;

  if (/^\/admin(?:\/|$)/i.test(pathname) && !state.viewer?.permissions.includes('monitoring.read')) {
    return <Navigate replace to={state.viewer ? '/settings' : '/login'} />;
  }
  if (!/^\/(login|register|verify-email|forgot-password|reset-password|settings)\/?$/i.test(pathname)) {
    return <Rotation.Provider value={change}><Identity.Provider value={state} key={state.viewer?.id ?? 'guest'}>{children}</Identity.Provider></Rotation.Provider>;
  }
  const next = new URLSearchParams(search).get('next');
  const destination = next && /^\/(?:settings|knowledge\/[a-zA-Z0-9_-]{1,128})?$/.test(next)
    ? next : '/settings';
  const entry = (kind: 'login' | 'register' | 'verify' | 'forgot' | 'reset') =>
    state.viewer ? <Navigate replace to={kind === 'login' ? destination : '/settings'} /> :
    <Entry key={kind} kind={kind} enabled={state.registration_enabled} recovery={!!state.recovery_enabled} token={token.current}
      onLogin={change} refresh={() => void load()} />;
  return <Routes>
    <Route element={<AppLayout accounts />}>
      <Route path="/settings" element={<Account session={state} onLogout={() => change()} />} />
      <Route path="/login" element={entry('login')} />
      <Route path="/register" element={entry('register')} />
      <Route path="/forgot-password" element={entry('forgot')} />
      <Route path="/reset-password" element={entry('reset')} />
      <Route path="/verify-email" element={entry('verify')} />
      <Route path="*" element={<Navigate replace to={state.viewer ? '/settings' : '/login'} />} />
    </Route>
  </Routes>;
}
