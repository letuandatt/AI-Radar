import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import { SessionGate, takeVerificationToken } from './pages/auth/SessionGate';

import '@fontsource/inter/400.css';
import '@fontsource/inter/600.css';
import '@fontsource/jetbrains-mono/400.css';
import './styles.css';

const Reader = React.lazy(() => import("./App").then(({ App }) => ({ default: App })));

async function start() {
  const verification = takeVerificationToken();
  if (import.meta.env.DEV && import.meta.env.MODE === 'mock') {
    const { worker } = await import('./mocks/browser');
    await worker.start({ onUnhandledFrame: 'bypass' });
  }

  const client = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 30000,
        refetchOnWindowFocus: false,
      },
    },
  });

  ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode>
      <QueryClientProvider client={client}>
        <BrowserRouter>
          <SessionGate verification={verification}>
              <React.Suspense fallback={<p role="status">Loading the feed…</p>}>
                <Reader />
              </React.Suspense>
            </SessionGate>
        </BrowserRouter>
      </QueryClientProvider>
    </React.StrictMode>,
  );
}

start().catch(() => {
  document.getElementById('root')!.textContent =
    'Unable to start the application. Reload to retry.';
});