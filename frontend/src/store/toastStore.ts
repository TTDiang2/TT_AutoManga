import { create } from 'zustand';

interface ToastState {
  message: string;
  visible: boolean;
  showToast: (message: string) => void;
  hideToast: () => void;
}

/**
 * Global toast state (audit round-2 UIX-015). Replaces the remaining native
 * `alert()` success popups so success and failure feedback speak the same
 * in-page, non-blocking language (failure uses inline error bars).
 */
export const useToastStore = create<ToastState>()((set) => ({
  message: '',
  visible: false,
  showToast: (message) => set({ message, visible: true }),
  hideToast: () => set({ visible: false }),
}));

/** Imperative helper — callable outside React components (fetch handlers). */
export function toast(message: string) {
  useToastStore.getState().showToast(message);
}
