import { http, HttpResponse } from 'msw';
import { setupWorker } from 'msw/browser';
import { handlers } from './handlers';
import { authPreview } from './auth';

const accountPreview = ['/login', '/register', '/verify-email', '/forgot-password', '/reset-password'].includes(location.pathname);
const session = http.get('*/api/v1/auth/session', () => new HttpResponse(null, { status: 204 }));
export const worker = setupWorker(...(accountPreview ? authPreview() : [session]), ...handlers);
