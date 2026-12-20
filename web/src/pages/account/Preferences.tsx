import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  useGetMyProfile, updateMyProfile, getGetMyProfileQueryKey, changeMyPassword,
  useGetMyNotifications, setMyNotifications, getGetMyNotificationsQueryKey,
} from '../../api/generated';
import { ApiError } from '../../api/http';
import { useSettingsStore } from '../../store/settingsStore';
import { useTheme } from '../../theme';

const status: Record<string, string> = {
  active: 'Subscribed to reviewed editions', off: 'Not subscribed', paused: 'Paused by you',
  paused_by_admin: 'Paused by admin', setup_incomplete: 'Setup incomplete',
  unsubscribed: 'Unsubscribed', confirmation_required: 'An existing subscription needs your confirmation.',
};

export function Preferences({ onLogout }: { onLogout(): void }) {
  const profile = useGetMyProfile({ query: { retry: false } });
  const notices = useGetMyNotifications({ query: { retry: false, staleTime: 0 } });
  const cache = useQueryClient();
  const navigate = useNavigate();
  const { chatStreaming, setChatStreaming } = useSettingsStore();
  const { theme, toggle } = useTheme();
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  async function save(key: string, job: () => Promise<void>) {
    if (busy) return;
    setBusy(key); setMessage(''); setError('');
    try {
      await job();
      setMessage(key + ' saved.');
    } catch (e) {
      const code = e instanceof ApiError ? e.status : 0;
      setError(code === 400 ? 'Check your current password.' : code === 429 ? 'Too many attempts. Try again later.' :
        code === 409 ? 'Delivery is blocked for this address.' : 'Could not save. Check your details and try again.');
      if (code === 409) void notices.refetch();
    } finally { setBusy(''); }
  }

  function submit(e: FormEvent<HTMLFormElement>, password = false) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const field = (name: string) => String(data.get(name) ?? '');
    if (password) {
      form.reset();
      void save('Password', async () => {
        await changeMyPassword({ current_password: field('current'), new_password: field('next') });
        navigate('/login', { replace: true, state: { reset: true } });
        onLogout();
      });
    } else void save('Profile', async () => {
      const result = await updateMyProfile({ display_name: field('name') });
      cache.setQueryData(getGetMyProfileQueryKey(), result);
    });
  }
  const consent = notices.data;
  const choose = (value: boolean) => void save('Delivery preference', async () => {
    const result = await setMyNotifications({ email_digest: value });
    cache.setQueryData(getGetMyNotificationsQueryKey(), result);
  });
  return <div className="space-options">
    {profile.data && <details open>
      <summary>Profile</summary>
      <form onSubmit={submit}>
        <h2>{profile.data.display_name}</h2><p>{profile.data.email} · Verified</p>
        <label>Display name<input name="name" required maxLength={60} defaultValue={profile.data.display_name} /></label>
        <button className="pill-button" disabled={!!busy}>Save profile</button>
      </form>
    </details>}
    <details>
      <summary>Security</summary>
      <form onSubmit={e => submit(e, true)}>
        <label>Current password<input type="password" name="current" autoComplete="current-password" required minLength={15} maxLength={128} /></label>
        <label>New password<input type="password" name="next" autoComplete="new-password" required minLength={15} maxLength={128} /></label>
        <small>Use 15–128 characters. Changing your password signs out all devices.</small>
        <button className="pill-button" disabled={!!busy}>Change password</button>
      </form>
    </details>
    {consent && <details open>
      <summary>Email digest</summary>
      <p>{status[consent.effective_status] ?? 'Delivery blocked'}</p>
      {consent.can_change && <button className="text-link" disabled={!!busy} onClick={() => choose(!consent.email_digest)}>
        {consent.email_digest ? 'Pause my digest' : consent.effective_status === 'confirmation_required' ? 'Confirm subscription' : 'Receive daily digest'}
      </button>}
      {consent.effective_status === 'confirmation_required' && <button className="text-link" disabled={!!busy} onClick={() => choose(false)}>Stop receiving</button>}
    </details>}
    <details><summary>Appearance</summary>
      <button className="text-link" onClick={toggle}>Switch to {theme === 'dark' ? 'light' : 'dark'} mode</button>
      <button className="text-link" role="switch" aria-checked={chatStreaming} onClick={() => setChatStreaming(!chatStreaming)}>Chat streaming · {chatStreaming ? 'On' : 'Off'}</button>
    </details>
    {(profile.isError || notices.isError) && <button className="text-link" onClick={() => { void profile.refetch(); void notices.refetch(); }}>Retry loading settings</button>}
    {(message || busy) && <p role="status">{busy ? 'Saving…' : message}</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
