'use client';

import React from 'react';
import { Cross } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useNewsStore } from '@/store/useNewsStore';
import { useFarmaciaUIStore } from '@/store/useFarmaciaUIStore';
import { useFarmaciaTurno } from '@/hooks/useFarmaciaTurno';

// "Hoy" en la zona horaria local de quien mira la pantalla, no en UTC.
const esHoyLocal = (fecha: string) => {
    const [year, month, day] = fecha.split('-').map(Number);
    const hoy = new Date();
    return year === hoy.getFullYear() && month === hoy.getMonth() + 1 && day === hoy.getDate();
};

/**
 * Cruz verde del header: abre/cierra el overlay de farmacia de turno.
 * El boton siempre esta visible, incluso sin dato: el overlay explica la falta.
 */
const FarmaciaWidget = () => {
    const { toggleFarmaciaOverlay, isFarmaciaOverlayOpen } = useFarmaciaUIStore();
    const { farmacia } = useFarmaciaTurno();
    const isDarkTheme = useNewsStore(state => state.isDarkTheme);

    // Punto verde solo cuando hay dato verificado para el dia de hoy.
    const tieneDatoDeHoy = !!farmacia && !farmacia.stale && !!farmacia.nombre
        && esHoyLocal(farmacia.fecha);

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
            <Cross size={22} className="text-emerald-500" />
            {tieneDatoDeHoy && (
                <span className="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.8)]" />
            )}
        </Button>
    );
};

export default FarmaciaWidget;
