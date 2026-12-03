import { useCallback, useEffect, useRef, useState } from 'react';
import { supabase } from '@/lib/supabaseClient';
import { FarmaciaTurno } from '@/lib/types';
import { CACHE_KEY, cacheAction, makeEntry, parseEntry } from '@/lib/farmaciaCache';

const COLUMNAS = 'fecha,nombre,direccion,telefono,fuente,fuentes,discrepancia,stale,actualizado_at';

/**
 * Lee la fila vigente de `farmacia_turno` (la del dia resuelta por el pipeline).
 * La cache se ancla al corte de las 08:00, que es cuando cambia el turno:
 * mientras el dato sea del dia y no haya pasado el corte, se aprovecha y no se
 * vuelve a Supabase. La regla vive en `@/lib/farmaciaCache`, aca solo se lee,
 * se consulta y se guarda.
 */
export function useFarmaciaTurno() {
    const [farmacia, setFarmacia] = useState<FarmaciaTurno | null>(null);
    const [loading, setLoading] = useState<boolean>(true);
    const enCurso = useRef<boolean>(false);

    const refrescar = useCallback(async () => {
        const entrada = typeof window === 'undefined'
            ? null
            : parseEntry(window.localStorage.getItem(CACHE_KEY));

        if (entrada && cacheAction(entrada, new Date()) === 'use') {
            setFarmacia(entrada.data as FarmaciaTurno | null);
            setLoading(false);
            return;
        }

        // El efecto de montaje y un refrescar manual no pueden disparar dos queries.
        if (enCurso.current) return;
        enCurso.current = true;

        try {
            const { data, error } = await supabase
                .from('farmacia_turno')
                .select(COLUMNAS)
                .order('fecha', { ascending: false })
                .limit(1);

            if (error) {
                console.error('Farmacia Fetch Error:', error.message);
                // Lo cacheado sigue en pantalla: un dato viejo es mejor que ningun dato.
                if (entrada) setFarmacia(entrada.data as FarmaciaTurno | null);
                return;
            }

            const fila = (data && data[0]) ? data[0] as FarmaciaTurno : null;
            setFarmacia(fila);
            if (typeof window !== 'undefined') {
                window.localStorage.setItem(CACHE_KEY, JSON.stringify(makeEntry(fila, new Date())));
            }
        } catch (err) {
            console.error('Farmacia Fetch Error:', err);
            if (entrada) setFarmacia(entrada.data as FarmaciaTurno | null);
        } finally {
            enCurso.current = false;
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        refrescar();
    }, [refrescar]);

    return { farmacia, loading, refrescar: () => refrescar() };
}
