import { useEffect, type ReactNode } from 'react';
import { RefreshCw } from 'lucide-react';
import { useIsFetching, useQuery, useQueryClient } from '@tanstack/react-query';
import { getAdminIntegrations, type NotificationDeliveryView } from '../../api/generated';

export const number = (value: number) => value.toLocaleString('en-US');
export const money = (value: number) => value.toLocaleString('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 5,
});
export type Channel = NotificationDeliveryView['channel'];
export const channelLabels = { log: 'Local log', email: 'Email', zalo: 'Zalo OA' };
export const channelNames = Object.keys(channelLabels) as Channel[];
export const refresh = { refetchInterval: 60_000, retry: false, staleTime: 0, gcTime: 0 };
export const integrationsKey = ['admin', 'integrations'] as const;

export function useIntegrations() {
  return useQuery({
    ...refresh, queryKey: integrationsKey,
    queryFn: ({ signal }) => getAdminIntegrations({ signal }),
  });
}

export function Heading({ title, accent, children }: {
  title: string; accent: string; children?: ReactNode;
}) {
  const client = useQueryClient();
  const busy = useIsFetching({ queryKey: ['admin'] }) > 0;
  useEffect(() => {
    const previous = document.title;
    document.title = [title, accent].join(' ') + ' · AI-Radar';
    return () => { document.title = previous; };
  }, [title, accent]);
  return (
    <header className="edition-heading">
      <div className="eyebrow"><span className="signal-dot" /> ADMIN DASHBOARD</div>
      <div className="edition-title">
        <h1>{title} <em>{accent}.</em></h1>
        <div className="adm-actions">
          {children}
          <button className="icon-button" type="button" aria-label="Refresh dashboard"
            title="Refresh dashboard" disabled={busy}
            onClick={() => client.invalidateQueries({ queryKey: ['admin'] })}>
            <RefreshCw aria-hidden size={16} />
          </button>
        </div>
      </div>
    </header>
  );
}

export function Notice({ loading, children, retry }: {
  loading?: boolean; children: ReactNode; retry?: () => void;
}) {
  return <div className="adm-notice" role={loading ? 'status' : 'alert'}>
    <p>{loading ? 'Loading…' : children}</p>
    {!loading && retry && <button className="text-link" onClick={() => retry()}>Try again ↗</button>}
  </div>;
}
