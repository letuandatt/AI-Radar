import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronDown, FileText, Mail, MessageCircle, X } from 'lucide-react';
import {
  getNotification, listNotifications, type ListNotificationsParams,
  type NotificationDeliveryView as Delivery,
} from '../../api/generated';
import { Heading, Notice, channelLabels, refresh } from './shared';

const icons = { log: FileText, email: Mail, zalo: MessageCircle };
const statuses = {
  accepted: 'Accepted', failed: 'Failed', skipped: 'Skipped', not_configured: 'Not configured',
  unknown: 'Unknown', sending: 'Sending',
};
const kinds = { digest: 'Daily digest', alert: 'Alert', system: 'System' };
const utc = (time: string) => new Date(time).toLocaleString('en-GB', {
  timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit',
});
const pageSize = 25;

function DeliveryDetails({ id }: { id: string }) {
  const { data, isPending, isError, refetch } = useQuery({
    ...refresh, queryKey: ['admin', 'delivery', id],
    queryFn: ({ signal }) => getNotification(encodeURIComponent(id), { signal }),
  });
  if (!data || isError) return <Notice loading={isPending} retry={refetch}>Delivery details unavailable.</Notice>;
  return <div className="adm-detail">
    <dl className="adm-pairs">
      <div><dt>Delivery ID</dt><dd>{data.delivery_id}</dd></div>
      <div><dt>Destination</dt><dd>{data.channel === 'log' ? 'Local log' : 'Hidden for privacy'}</dd></div>
      <div><dt>Attempts</dt><dd>{data.attempts}</dd></div>
      <div><dt>Last update</dt><dd>{utc(data.updated_at)} UTC</dd></div>
      {data.digest_date && <div><dt>Digest date</dt><dd>{data.digest_date}</dd></div>}
      {data.error_code && <div><dt>Error code</dt><dd>{data.error_code}</dd></div>}
    </dl>
    {data.status === 'unknown' && <p>Check the provider’s records before retrying. This message may have been sent.</p>}
    {data.status === 'accepted' && data.channel !== 'log' &&
      <p>The provider accepted the request. Delivery to the recipient is unconfirmed.</p>}
  </div>;
}

function DeliveryRow({ row, open, toggle }: { row: Delivery; open: boolean; toggle: () => void }) {
  const Icon = icons[row.channel];
  return <li className="adm-delivery">
    <button type="button" aria-expanded={open} onClick={toggle}>
      <span className="adm-symbol"><Icon size={19} /></span>
      <span className="adm-delivery-name">{kinds[row.kind]}
        <small>{channelLabels[row.channel]} · {row.attempts} {row.attempts === 1 ? 'attempt' : 'attempts'}</small>
      </span>
      <time dateTime={row.created_at}>{utc(row.created_at)} UTC</time>
      <span className={'adm-state ' + row.status}>{statuses[row.status]}</span>
      <ChevronDown className="adm-arrow" size={18} aria-hidden />
    </button>
    {open && <DeliveryDetails id={row.delivery_id} />}
  </li>;
}

export function Notifications() {
  const [filters, setFilters] = useState<ListNotificationsParams>({});
  const [limit, setLimit] = useState(pageSize);
  const [selected, setSelected] = useState('');
  const { data, isError, isPending, isPlaceholderData, refetch } = useQuery<Delivery[]>({
    ...refresh, queryKey: ['admin', 'notifications', filters, limit],
    placeholderData: (previous, query) => query?.queryKey[2] === filters ? previous : undefined,
    queryFn: ({ signal }) => listNotifications({ ...filters, limit: Math.min(200, limit + 1) }, { signal }),
  });
  function change(next: ListNotificationsParams) {
    setFilters(next);
    setSelected('');
    setLimit(pageSize);
  }
  function filter(key: 'channel' | 'kind' | 'status' | 'date', value: string) {
    const next = { ...filters };
    if (!value) delete next[key];
    change(value ? { ...next, [key]: value } : next);
  }
  return <>
    <Heading title="Notification" accent="center" />
    <div className="adm-filters">
      {([['channel', 'channels', channelLabels], ['kind', 'types', kinds], ['status', 'statuses', statuses]] as const)
        .map(([key, plural, choices]) => (
          <select key={key} aria-label={'Filter by ' + key} value={filters[key] ?? ''}
            onChange={e => filter(key, e.target.value)}>
            <option value="">All {plural}</option>
            {Object.entries(choices).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        ))}
      <label>Created on <input type="date" aria-label="Created on (UTC)" value={filters.date ?? ''}
        onChange={e => filter('date', e.target.value)} /> UTC</label>
      {Object.keys(filters).length > 0 &&
        <button type="button" className="text-link" onClick={() => change({})}><X size={15} /> Clear filters</button>}
    </div>
    {isError || !data ? <Notice loading={isPending} retry={refetch}>Notification history unavailable.</Notice> :
      data.length ? <>
        <h2 className="tiny-label adm-feed-title">LATEST DELIVERIES · NEWEST FIRST</h2>
        <ul className="adm-deliveries">
          {data.slice(0, isPlaceholderData ? limit - pageSize : limit).map(row => (
            <DeliveryRow key={row.delivery_id} row={row} open={selected === row.delivery_id}
              toggle={() => setSelected(selected === row.delivery_id ? '' : row.delivery_id)} />
          ))}
        </ul>
        {(data.length > limit || isPlaceholderData) && <button className="pill-button"
          disabled={isPlaceholderData} onClick={() => setLimit(limit + pageSize)}>
          {isPlaceholderData ? 'Loading…' : 'Show more'}
        </button>}
        {data.length === 200 && limit === 200 && <p>Showing the latest 200 results. Choose a date to see older deliveries.</p>}
      </> : <div role="status" className="adm-empty">
        <Mail size={28} />
        <h2>{Object.keys(filters).length ? 'No matching deliveries' : 'No deliveries yet'}</h2>
        <p>{Object.keys(filters).length ? 'Try another date or clear the filters.' : 'New delivery records will appear here.'}</p>
      </div>}
  </>;
}
