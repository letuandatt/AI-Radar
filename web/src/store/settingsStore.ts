import { create } from 'zustand';
import { persist } from 'zustand/middleware';

interface SettingsState {
  itemsPerPage: number;
  autoRefreshInterval: number;
  chatStreaming: boolean;
  setChatStreaming(value: boolean): void;
}

export const useSettingsStore = create<SettingsState>()(persist(set => ({
  itemsPerPage: 20,
  autoRefreshInterval: 60,
  chatStreaming: true,
  setChatStreaming: chatStreaming => set({ chatStreaming }),
}), { name: 'ai-radar-settings' }));
