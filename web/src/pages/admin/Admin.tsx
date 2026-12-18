import { Navigate, Route, Routes } from 'react-router-dom';
import { Monitoring } from './Monitoring';
import { Notifications } from './Notifications';
import { Integrations } from './Integrations';
import './admin.css';

export default function Admin() {
  return (
    <div className="admin">
      <Routes>
        <Route index element={<Monitoring />} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="integrations" element={<Integrations />} />
        <Route path="*" element={<Navigate to="/admin" replace />} />
      </Routes>
    </div>
  );
}
