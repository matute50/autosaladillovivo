import { useCallback, useEffect, useRef, useState } from 'react';
import { supabase } from '@/lib/supabaseClient';
import type { Necrologica } from '@/lib/necrologicasRotation';

const COLUMNAS = 'nombre,edad,fecha_fallecimiento';
const REFRESH_MS = 15 * 60 * 1000; // 15 min: el parte cambia pocas veces por día
const VENTANA_QUERY_DIAS = 3; // algo más que la ventana de exhibición (2 días)

/**
 * Lee las necrológicas vigentes de la tabla `necrologicas` (necrologicas_agent.py).
 * Sin caché localStorage a propósito: son datos sensibles y cambian con cada parte;
 * la lectura es barata y la ventana de exhibición la filtra el cliente (enVentana).
 * Patrón de lectura análoga a useFarmaciaTurno, sin la cache de corte horario.
 */
export function useNecrologicas() {
    const [rows, setRows] = useState<Necrologica[]>([]);
    const enCurso = useRef<boolean>(false);

    const refrescar = useCallback(async () => {
        if (enCurso.current) return;
        enCurso.current = true;
        try {
            const desde = new Date(Date.now() - VENTANA_QUERY_DIAS * 86400000).toISOString();
            const { data, error } = await supabase
                .from('necrologicas')
                .select(COLUMNAS)
                .gte('publicado_at', desde)
                .order('fecha_fallecimiento', { ascending: false })
                .limit(10);

            if (error) {
                // Solo mensaje: la fila puede traer nombres de personas, no se vuelca.
                console.error('Necrologicas Fetch Error:', error.message);
                return;
            }
            setRows((data ?? []) as Necrologica[]);
        } catch (err) {
            console.error('Necrologicas Fetch Error:', err);
        } finally {
            enCurso.current = false;
        }
    }, []);

    useEffect(() => {
        refrescar();
        const timer = setInterval(refrescar, REFRESH_MS);
        return () => clearInterval(timer);
    }, [refrescar]);

    return { rows, refrescar: () => refrescar() };
}
