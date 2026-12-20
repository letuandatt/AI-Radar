import { createContext, useContext } from 'react';
import type { SessionView } from './api/generated';

// null is the Basic/legacy reader. Accounts always have a session, including guests.
export const Identity = createContext<SessionView | null>(null);

export const Rotation = createContext<(session: SessionView) => void>(() => {});
export function useAccess() {
  const session = useContext(Identity);
  return {
    rotate: useContext(Rotation),
    accounts: session !== null,
    viewer: session?.viewer,
    can: (permission: string) => session === null || !!session.viewer?.permissions.includes(permission),
  };
}
