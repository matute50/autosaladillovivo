'use client';

import { useEffect, useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { useNecrologicas } from '@/hooks/useNecrologicas';
import {
  ROTACION_MS,
  enVentana,
  formatearFechaArg,
  ordenarParaRotacion,
  siguienteIndice,
} from '@/lib/necrologicasRotation';

/**
 * Tarjeta "Velador" de la columna derecha: vela animada + nombre de los fallecidos
 * de los últimos 2 días, rotando con fade a negro cada ROTACION_MS.
 * Spec: docs/superpowers/specs/2026-12-09-necrologicas-velador-design.md
 * Tono: sobrio; sin promos, sin links a la nota (el duelo no es contenido).
 */
export default function NecrologicasVelador() {
  const { rows } = useNecrologicas();

  const vigentes = useMemo(
    () => ordenarParaRotacion(rows.filter((r) => enVentana(r.fecha_fallecimiento, new Date()))),
    [rows],
  );
  const [indice, setIndice] = useState(0);

  useEffect(() => {
    if (vigentes.length === 0) return;
    const timer = setInterval(() => {
      setIndice((i) => siguienteIndice(i, vigentes.length));
    }, ROTACION_MS);
    return () => clearInterval(timer);
  }, [vigentes.length]);

  if (vigentes.length === 0) return null;
  const persona = vigentes[Math.min(indice, vigentes.length - 1)];

  return (
    <section
      aria-label="Necrológicas"
      className="w-full rounded-lg bg-black p-4 text-white border border-neutral-900"
    >
      <div className="flex justify-center mb-2">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/assets/necrologicas/vela.gif"
          alt=""
          className="h-20 w-auto object-contain"
        />
      </div>
      <h3 className="text-xs uppercase tracking-widest text-neutral-400 text-center mb-2">
        Necrológicas
      </h3>
      <AnimatePresence mode="wait">
        <motion.div
          key={`${persona.nombre}-${persona.fecha_fallecimiento}`}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.8 }}
          className="text-center min-h-[72px] flex flex-col justify-center"
        >
          <p className="font-semibold leading-snug">{persona.nombre}</p>
          {persona.edad !== null && (
            <p className="text-sm text-neutral-300">de {persona.edad} años</p>
          )}
          <p className="text-sm text-neutral-400">{formatearFechaArg(persona.fecha_fallecimiento)}</p>
        </motion.div>
      </AnimatePresence>
    </section>
  );
}
