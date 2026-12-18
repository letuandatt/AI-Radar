import { createContext, useContext } from 'react';
import type { SessionView } from './api/generated';

// null is the Basic/legacy reader. Accounts always have a session, including guests.
export const Identity = createContext<SessionView | null>(null);

export function useAccess() {
  const session = useContext(Identity);
  return {
    accounts: session !== null,
    viewer: session?.viewer,
    can: (permission: string) => session === null || !!session.viewer?.permissions.includes(permission),
  };
}
