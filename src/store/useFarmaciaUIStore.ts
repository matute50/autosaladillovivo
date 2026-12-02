import { create } from 'zustand';

interface FarmaciaUIState {
    isFarmaciaOverlayOpen: boolean;
    toggleFarmaciaOverlay: () => void;
    closeFarmaciaOverlay: () => void;
}

export const useFarmaciaUIStore = create<FarmaciaUIState>((set) => ({
    isFarmaciaOverlayOpen: false,
    toggleFarmaciaOverlay: () => set((state) => ({
        isFarmaciaOverlayOpen: !state.isFarmaciaOverlayOpen
    })),
    closeFarmaciaOverlay: () => set({ isFarmaciaOverlayOpen: false }),
}));
