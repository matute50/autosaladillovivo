import { useCallback, useEffect, useState } from 'react';
import { supabase } from '@/lib/supabaseClient';
import { FarmaciaTurno } from '@/lib/types';

const FARMACIA_CACHE_KEY = 'saladillovivo_farmacia_turno_cache_v1';
const CACHE_DURATION = 10 * 60 * 1000; // 10 minutos: la farmacia cambia una vez por dia

/**
 * Lee la fila vigente de `farmacia_turno` (la del dia resuelta por el pipeline).
 * Cache en memoria + localStorage con TTL, mismo espiritu que useWeather:
 * el overlay vive dentro del reproductor y no debe recargar la pagina.
 */
export function useFarmaciaTurno() {
    const [farmacia, setFarmacia] = useState<FarmaciaTurno | null>(null);
    const [loading, setLoading] = useState<boolean>(true);

    const refrescar = useCallback(async (forzado: boolean = false) => {
        if (!forzado && typeof window !== 'undefined') {
            const cached = window.localStorage.getItem(FARMACIA_CACHE_KEY);
            if (cached) {
                try {
                    const { data, timestamp } = JSON.parse(cached);
                    if (Date.now() - timestamp < CACHE_DURATION) {
                        setFarmacia(data);
                        setLoading(false);
                        return;
                    }
                } catch {
                    window.localStorage.removeItem(FARMACIA_CACHE_KEY);
                }
            }
        }

        try {
            const { data, error } = await supabase
                .from('farmacia_turno')
                .select('fecha,nombre,direccion,telefono,fuente,fuentes,discrepancia,stale,actualizado_at')
                .order('fecha', { ascending: false })
                .limit(1);

            if (error) {
                console.error('Farmacia Fetch Error:', error.message);
                setLoading(false);
                return;
            }

            const fila = (data && data[0]) ? data[0] as FarmaciaTurno : null;
            setFarmacia(fila);
            if (fila && typeof window !== 'undefined') {
                window.localStorage.setItem(FARMACIA_CACHE_KEY, JSON.stringify({
                    data: fila,
                    timestamp: Date.now(),
                }));
            }
        } catch (err) {
            console.error('Farmacia Fetch Error:', err);
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        refrescar();
    }, [refrescar]);

    return { farmacia, loading, refrescar: () => refrescar(true) };
}
