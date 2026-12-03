'use client';

import React from 'react';
import { Cross } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useNewsStore } from '@/store/useNewsStore';
import { useFarmaciaUIStore } from '@/store/useFarmaciaUIStore';

/**
 * Cruz verde del header: abre/cierra el overlay de farmacia de turno.
 * El boton siempre esta visible, incluso sin dato: el overlay explica la falta.
 */
const FarmaciaWidget = () => {
    const { toggleFarmaciaOverlay, isFarmaciaOverlayOpen } = useFarmaciaUIStore();
    const isDarkTheme = useNewsStore(state => state.isDarkTheme);

    return (
        <Button
            variant="ghost"
            size="icon"
            onClick={toggleFarmaciaOverlay}
            aria-label="Farmacia de turno de hoy"
            title="Farmacia de turno de hoy"
            className={cn(
                "relative text-black dark:text-white hover:bg-black/10 dark:hover:bg-white/10",
                isFarmaciaOverlayOpen && (isDarkTheme ? "bg-white/10" : "bg-black/10")
            )}
        >
            <Cross size={33} className="text-emerald-500 farmacia-cross-anim" />
        </Button>
    );
};

export default FarmaciaWidget;
