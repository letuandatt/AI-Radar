import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ArrowUpRight, FileText, Mail, MessageCircle, type LucideIcon } from 'lucide-react';
import { Link } from 'react-router-dom';
import { setChannelPause, type IntegrationState } from '../../api/generated';
import { Heading, Notice, channelLabels, integrationsKey, useIntegrations, type Channel } from './shared';

const channels: [Channel, LucideIcon, string][] = [
  ['email', Mail, 'Daily digests for active email subscribers via Brevo.'],
  ['zalo', MessageCircle, 'Outbound messages to the authorized recipient, subject to OA policy.'],
  ['log', FileText, 'Record notification events locally without sending a message.'],
];
type Change = { channel: Channel; paused: boolean };

function DeliverySettings({ data }: { data: IntegrationState }) {
  const client = useQueryClient();
  const [pending, setPending] = useState<Change | null>(null);
  const update = useMutation({
    mutationFn: ({ channel, paused }: Change) => setChannelPause(channel, { paused }, {
      mode: 'same-origin',
    }),
    onMutate: () => client.cancelQueries({ queryKey: integrationsKey }),
    onSuccess: state => {
      client.setQueryData(integrationsKey, state);
      setPending(null);
    },
    onSettled: () => client.invalidateQueries({ queryKey: integrationsKey }),
  });
  return <section>
    <h2>Notification channels</h2>
    <p>Changes apply to the next notification job. They won’t interrupt a send in progress or change webhook replies.</p>
    {!data.history_available ? <p role="alert">Notification storage is unavailable.</p> :
      !data.can_edit && <p>Read only. Enable web authentication on the server to manage channels.</p>}
    {data.history_available && channels.map(([channel, Icon, description]) => {
      const enabled = data.enabled_channels.includes(channel);
      const paused = data.paused_channels.includes(channel);
      const ready = channel === 'log' || (channel === 'email' ? data.email_configured : data.zalo_configured);
      const intent = paused ? 'Resume' : 'Pause';
      return <div className="adm-channel" key={channel}>
        <div>
          <div className="adm-symbol"><Icon size={19} /></div>
          <div>
            <h3>{channelLabels[channel]}</h3>
            <p>{description}</p>
            <span className={'adm-state ' + (enabled && !paused && ready ? 'accepted' : '')}>
              {!enabled ? 'Off on server' : paused ? 'Paused' : ready ? 'Configured' : 'Setup incomplete'}
            </span>
          </div>
          {enabled && data.can_edit && pending?.channel !== channel &&
            <button className="adm-control" type="button" disabled={Boolean(pending) || (!ready && paused)}
              aria-label={intent + ' ' + channelLabels[channel]}
              onClick={() => { update.reset(); setPending({ channel, paused: !paused }); }}>{intent}</button>}
        </div>
        {pending?.channel === channel && <div className="adm-confirm">
          <p>{pending.paused ? 'Pause' : 'Resume'} {channelLabels[channel]} for future jobs?</p>
          <div className="adm-actions">
            <button type="button" className="pill-button" disabled={update.isPending || !data.can_edit || !enabled}
              onClick={() => update.mutate(pending)}>{update.isPending ? 'Saving…' : 'Confirm'}</button>
            <button className="text-link" disabled={update.isPending}
              onClick={() => { setPending(null); update.reset(); }}>Cancel</button>
          </div>
          {update.isError && <p role="alert">Couldn’t confirm the change. Refresh and check the current setting.</p>}
        </div>}
      </div>;
    })}
    {update.isSuccess && <p role="status">{channelLabels[update.variables.channel]} {update.variables.paused ? 'paused' : 'resumed'}.</p>}
    <Link className="text-link" to="/admin/notifications">View delivery history <ArrowUpRight size={16} /></Link>
  </section>;
}

export function Integrations() {
  const { data, isError, isPending, refetch } = useIntegrations();
  return <>
    <Heading title="Integration" accent="settings" />
    {!data || isError ? <Notice loading={isPending} retry={refetch}>Integration settings unavailable.</Notice> :
      <div className="adm-columns adm-settings">
        <DeliverySettings data={data} />
        <aside>
          <h2>Server configuration</h2>
          <p>Settings at web startup. These flags don’t check network connections or provider permissions.</p>
          <dl className="adm-pairs">
            {([
              ['Manual Add · Groq', data.manual_add], ['Email callbacks', data.email_callbacks],
              ['Zalo webhook', data.zalo_webhook], ['External API', data.external_api],
              ['MCP server flag', data.mcp_enabled],
            ] as const).map(([name, enabled]) => <div key={name}>
              <dt>{name}</dt><dd className={'adm-state ' + (enabled ? 'accepted' : '')}>{enabled ? 'Enabled' : 'Off'}</dd>
            </div>)}
          </dl>
          <small>Manage credentials and allowed channels on the server. Restart the web process after editing its configuration.</small>
        </aside>
      </div>}
  </>;
}
