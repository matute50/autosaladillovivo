// Lógica pura del velador de necrológicas (sin React ni Supabase).
// Spec: docs/superpowers/specs/2026-12-09-necrologicas-velador-design.md §3
export interface Necrologica {
  nombre: string;
  edad: number | null;
  fecha_fallecimiento: string; // YYYY-MM-DD
}

export const VENTANA_DIAS = 2;
export const ROTACION_MS = 15000;

function parseFechaLocal(fecha: string): Date | null {
  // Fecha como medianoche LOCAL: evita el off-by-one de parsear YYYY-MM-DD como UTC.
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec((fecha || '').trim());
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return Number.isNaN(d.getTime()) ? null : d;
}

function medianocheLocal(hoy: Date): number {
  return new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate()).getTime();
}

/** Exhibible si fallecimiento >= hoy - dias (ventana inclusiva del día de hoy). */
export function enVentana(fechaFallecimiento: string, hoy: Date, dias: number = VENTANA_DIAS): boolean {
  const fecha = parseFechaLocal(fechaFallecimiento);
  if (!fecha) return false;
  const corte = medianocheLocal(hoy) - dias * 86400000;
  return fecha.getTime() >= corte && fecha.getTime() <= medianocheLocal(hoy);
}

/** Orden determinista: fecha desc, nombre asc como desempate. No muta el input. */
export function ordenarParaRotacion(rows: Necrologica[]): Necrologica[] {
  return [...rows].sort((a, b) => {
    if (a.fecha_fallecimiento !== b.fecha_fallecimiento) {
      return a.fecha_fallecimiento < b.fecha_fallecimiento ? 1 : -1;
    }
    return a.nombre.localeCompare(b.nombre, 'es');
  });
}

export function siguienteIndice(actual: number, total: number): number {
  if (total <= 0) return 0;
  return (actual + 1) % total;
}

export function formatearFechaArg(fecha: string): string {
  const d = parseFechaLocal(fecha);
  if (!d) return '';
  return new Intl.DateTimeFormat('es-AR', { day: 'numeric', month: 'long' }).format(d);
}
