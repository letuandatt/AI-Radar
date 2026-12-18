import { Navigate, Route, Routes } from 'react-router-dom';
import { Monitoring } from './Monitoring';
import { Notifications } from './Notifications';
import { Integrations } from './Integrations';
import { useAccess } from '../../identity';
import { Accounts } from './Accounts';
import './admin.css';

export default function Admin() {
  const { accounts, can } = useAccess();
  return (
    <div className="admin">
      <Routes>
        {accounts && can('accounts.manage') && <Route path="accounts" element={<Accounts />} />}
        <Route index element={<Monitoring />} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="integrations" element={<Integrations />} />
        <Route path="*" element={<Navigate to="/admin" replace />} />
      </Routes>
    </div>
  );
}
