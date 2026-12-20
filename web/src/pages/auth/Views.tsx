import { Preferences } from '../account/Preferences';
import { useState, type FormEvent, type ReactNode } from 'react';
import { ArrowRight, Check, Eye, EyeOff, Mail, Radio } from 'lucide-react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  useGetMyQuota, forgotPassword, resetPassword, loginAccount, logoutAccount, logoutAllSessions, registerAccount, verifyEmail, type SessionView,
} from '../../api/generated';
import { ApiError } from '../../api/http';

function Cover({ title, accent, intro, children }: {
  title: string; accent: string; intro: string; children: ReactNode;
}) {
  return <section className="auth-sheet">
    <div className="auth-intro">
      <span className="eyebrow"><span className="signal-dot" /> YOUR SPACE</span>
      <h1>{title}<br /><em>{accent}.</em></h1>
      <p>{intro}</p>
      {import.meta.env.MODE === 'mock' && <p>Sample sign-in only. Use fictional details.</p>}
      <div className="auth-wave" aria-hidden><Radio size={26} />
        {Array.from({ length: 52 }, (_, i) => (
          <i key={i} style={{ height: 3 + Math.sin(i * .43) ** 2 * (36 - i * .62) }} />
        ))}
      </div>
    </div>
    <div className="auth-panel">{children}</div>
  </section>;
}

function ChatBalance() {
  const { data } = useGetMyQuota({ query: { retry: false, staleTime: 0, refetchOnWindowFocus: true } });
  if (!data) return null;
  return <p>{data.limit ? 'Ask AI · ' + data.used + ' of ' + data.limit + ' questions used today. Resets at 00:00 UTC.' : 'Ask AI is disabled.'}</p>;
}

export function Account({ session, onLogout }: { session: SessionView; onLogout(): void }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const viewer = session.viewer;
  async function leave(all: boolean) {
    setBusy(true);
    setFailed(false);
    try {
      await (all ? logoutAllSessions({}) : logoutAccount({}));
      onLogout();
    } catch { setFailed(true); setBusy(false); }
  }
  return <Cover title="Your space." accent="Your pace"
    intro="Return to the feed or manage your session here.">
    {viewer ? <>
      <span className="eyebrow"><Check size={16} /> SIGNED IN</span>
      {!viewer.permissions.includes("profile.self") && <h2>{viewer.display_name}</h2>}
      <p>{viewer.role === 'admin' ? 'Administrator' : 'Reader'}</p>
      {viewer.permissions.includes('chat.ask') && <ChatBalance />}
      {viewer.permissions.includes('monitoring.read') && <Link className="text-link" to="/admin">Open dashboard →</Link>}
      <Link className="text-link" to="/">Back to the feed</Link>
      {viewer.permissions.includes('profile.self') && <Preferences onLogout={onLogout} />}
      <button className="pill-button" disabled={busy} onClick={() => void leave(false)}>Sign out</button>
      <button className="text-link" disabled={busy} onClick={() => void leave(true)}>Sign out everywhere</button>
      {failed && <p role="alert">Couldn’t confirm sign-out. Check your connection and try again.</p>}
    </> : <>
      <h2>Welcome to AI-Radar</h2>
      <Link className="pill-button primary-button" to="/login">Sign in <ArrowRight size={16} /></Link>
      {session.registration_enabled && <Link className="text-link" to="/register">Create an account</Link>}
    </>}
  </Cover>;
}

export function Entry({ kind, enabled, recovery, token, onLogin, refresh }: {
  kind: 'login' | 'register' | 'verify' | 'forgot' | 'reset'; recovery: boolean; enabled: boolean; token: string;
  onLogin(session: SessionView): void; refresh(): void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sent, setSent] = useState(false);
  const [show, setShow] = useState(false);
  const login = kind === 'login';
  const reset = kind === 'reset';
  const forgot = kind === 'forgot';
  const verify = kind === 'verify' || reset;
  const navigate = useNavigate();
  const { state } = useLocation();
  const title = reset ? 'New' : forgot ? 'Find your' : login ? 'Welcome' : verify ? 'Make it' : 'Stay in';
  const accent = reset ? 'password' : forgot ? 'account' : login ? 'back' : verify ? 'yours' : 'the loop';
  const intro = reset ? 'Choose a new password. All sessions will end.' :
    forgot ? 'Enter your account email to request a password reset.' : login ? 'Sign in to your AI-Radar account.' : verify ?
    'Choose your name and a password to finish setting up your account.' :
    'Verify your email first. You’ll choose a password when you open the link.';
  const blocked = !login && !(reset || forgot ? recovery : enabled);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    const field = (name: string) => String(data.get(name) ?? '');
    const password = field('password');
    if ((login || verify) && ([...password].length < 15 || [...password].length > 128)) {
      setError('Use 15 to 128 characters for your password.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      if (login) {
        const result = await loginAccount({ email: field('email'), password });
        onLogin(result);
      } else if (reset) {
        await resetPassword({ token, new_password: password });
        navigate('/login', { replace: true, state: { reset: true } });
      } else if (verify) {
        await verifyEmail({ token, display_name: field('name'), password });
        navigate('/login', { replace: true, state: { verified: true } });
      } else {
        await (forgot ? forgotPassword : registerAccount)({ email: field('email') });
        setSent(true);
      }
    } catch (e) {
      const code = e instanceof ApiError ? e.status : 0;
      setError(code === 401 ? 'Check your email and password, then try again.' :
        code === 400 ? 'This link is invalid or expired. Request a new link.' :
        code === 403 ? 'Your session changed. Refresh before trying again.' :
        code === 422 ? 'Please check the details you entered.' :
        code === 429 ? 'Too many attempts. Please wait before trying again.' :
        'Couldn’t reach AI-Radar. Check your connection and try again.');
    } finally { setBusy(false); }
  }
  return <Cover title={title} accent={accent} intro={intro}>
    {blocked ? <p role="status">{forgot || reset ? 'Password recovery is unavailable.' : 'Registration is closed.'}</p> :
      verify && !token ? <p role="alert">This link is incomplete. Request a new link.</p> :
      <form onSubmit={submit}>
        {login && state?.reset && <p role="status">Password updated. Please sign in.</p>}
        {login && state?.verified && <p role="status">Email verified. Sign in to continue.</p>}
        {sent && <p role="status">Check your inbox. If eligible, you’ll receive a link valid for {forgot ? 15 : 30} minutes.</p>}
        {reset ? null : verify ? <label>Display name<input autoComplete="nickname" required name="name" maxLength={60} /></label> :
          <label>Email address<input type="email" autoComplete={login ? 'username' : 'email'}
            placeholder="you@example.com" required name="email" /></label>}
        {(login || verify) && <div>
          <label htmlFor="password">{verify ? 'New password' : 'Password'}</label>
          <div className="auth-secret">
            <input id="password" required name="password" type={show ? 'text' : 'password'}
              autoComplete={verify ? 'new-password' : 'current-password'} />
            <button type="button" aria-label={show ? 'Hide password' : 'Show password'}
              onClick={() => setShow(!show)}>{show ? <EyeOff size={18} /> : <Eye size={18} />}</button>
          </div>
          {verify && <small>Use 15–128 characters. Spaces count.</small>}
        </div>}
        {error && <p role="alert">{error}</p>}
        {error.includes('Refresh') && <button type="button" className="text-link" onClick={refresh}>Refresh session</button>}
        <button className="pill-button primary-button" disabled={busy}>
          {busy ? 'Please wait…' : login ? 'Sign in' : reset ? 'Reset password' : verify ? 'Create account' : sent ? 'Resend link' : forgot ? 'Send reset link' : 'Send verification link'}
          {kind === 'register' ? <Mail size={16} /> : <ArrowRight size={16} />}
        </button>
      </form>}
    {login && recovery && <Link className="text-link" to="/forgot-password">Forgot password?</Link>}
    {reset && recovery && <Link className="text-link" to="/forgot-password">Request a new link</Link>}
    {login && enabled && <Link className="text-link" to="/register">Create an account</Link>}
    {verify && !reset && enabled && <Link className="text-link" to="/register">Request a new link</Link>}
    {!login && <Link className="text-link" to="/login">Back to sign in</Link>}
  </Cover>;
}
