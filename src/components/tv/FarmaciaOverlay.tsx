'use client';

import { motion, AnimatePresence } from 'framer-motion';
import { Cross, ChevronUp, MapPin, Phone, AlertTriangle } from 'lucide-react';
import { useFarmaciaUIStore } from '@/store/useFarmaciaUIStore';
import { useFarmaciaTurno } from '@/hooks/useFarmaciaTurno';
import { useNewsStore } from '@/store/useNewsStore';
import { cn } from '@/lib/utils';

/**
 * Capa semi transparente sobre el reproductor con la farmacia de turno del dia.
 * Igual que WeatherOverlay: NO toca el player, el video sigue sonando y corriendo.
 */
const FarmaciaOverlay = () => {
    const { isFarmaciaOverlayOpen, closeFarmaciaOverlay } = useFarmaciaUIStore();
    const { farmacia, loading, refrescar } = useFarmaciaTurno();
    const isDarkTheme = useNewsStore(state => state.isDarkTheme);

    // "HOY" cuando la fila corresponde al dia actual, si no la fecha leida en es-AR.
    const fechaLegada = (fecha: string) => {
        const [year, month, day] = fecha.split('-').map(Number);
        const fechaObj = new Date(year, month - 1, day);
        const hoy = new Date();
        if (fechaObj.getFullYear() === hoy.getFullYear()
            && fechaObj.getMonth() === hoy.getMonth()
            && fechaObj.getDate() === hoy.getDate()) {
            return 'HOY';
        }
        return fechaObj.toLocaleDateString('es-AR', {
            weekday: 'long', day: '2-digit', month: '2-digit'
        }).toUpperCase();
    };

    const horaActualizacion = (actualizadoAt: string) => {
        const dt = new Date(actualizadoAt);
        if (Number.isNaN(dt.getTime())) return '';
        return dt.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' });
    };

    // El telefono llega con espacios y guiones: el enlace tel: va normalizado.
    const telEnlace = (telefono: string) => `tel:${telefono.replace(/[\s()]/g, '')}`;

    // "Hoy" en la zona horaria local, no en UTC.
    const esHoyLocal = (fecha: string) => {
        const [year, month, day] = fecha.split('-').map(Number);
        const hoy = new Date();
        return year === hoy.getFullYear() && month === hoy.getMonth() + 1 && day === hoy.getDate();
    };

    // Dato vigente = fila del dia de hoy, resuelta y con nombre. Una fila de otro dia
    // (pipeline caido) JAMAS se muestra como si fuera la farmacia de hoy.
    const datoDeHoy = !!farmacia && !!farmacia.nombre && !farmacia.stale && esHoyLocal(farmacia.fecha);
    const hayDatoViejo = !datoDeHoy && !!farmacia?.nombre;
    const enDesacuerdo = !!farmacia?.discrepancia && Object.keys(farmacia.discrepancia).length > 0;

    return (
        <AnimatePresence>
            {isFarmaciaOverlayOpen && (
                <motion.div
                    initial={{ y: "-100%" }}
                    animate={{ y: 0 }}
                    exit={{ y: "-100%" }}
                    transition={{ type: "spring", stiffness: 80, damping: 15 }}
                    className={cn(
                        "absolute top-0 left-0 w-full h-full z-[60] pointer-events-auto",
                        "backdrop-blur-sm border-b border-emerald-500/30",
                        isDarkTheme ? "bg-black/50" : "bg-white/50"
                    )}
                >
                    <div className="p-4 md:p-6 h-full flex flex-col">
                        {/* Barra superior */}
                        <div className="flex justify-between items-start">
                            <div className="flex items-center gap-3">
                                <Cross
                                    size={44}
                                    className="text-emerald-400 drop-shadow-[0_0_12px_rgba(52,211,153,0.55)]"
                                />
                                <div className="flex flex-col">
                                    <h2 className={cn("text-xl md:text-2xl font-black uppercase tracking-tight",
                                        isDarkTheme ? "text-white" : "text-black")}>
                                        Farmacia de turno
                                    </h2>
                                    {farmacia?.fecha && (
                                        <span className={cn("text-xs font-bold uppercase tracking-wider",
                                            isDarkTheme ? "text-emerald-300/80" : "text-emerald-700")}>
                                            {fechaLegada(farmacia.fecha)}
                                        </span>
                                    )}
                                </div>
                            </div>
                            <button
                                onClick={closeFarmaciaOverlay}
                                aria-label="Cerrar farmacia de turno"
                                className={cn("p-2 rounded-full transition-colors flex-shrink-0",
                                    isDarkTheme ? "hover:bg-white/10 text-white" : "hover:bg-black/10 text-black")}
                            >
                                <ChevronUp size={24} />
                            </button>
                        </div>

                        {/* Bloque central */}
                        <div className="flex-1 flex flex-col items-center justify-center gap-4 text-center overflow-hidden">
                            {loading && !farmacia && (
                                <span className={cn("text-sm font-medium", isDarkTheme ? "text-white/70" : "text-black/70")}>
                                    Consultando las fuentes de Saladillo...
                                </span>
                            )}

                            {datoDeHoy && farmacia && (
                                <motion.div
                                    initial={{ opacity: 0, scale: 0.95 }}
                                    animate={{ opacity: 1, scale: 1 }}
                                    className={cn(
                                        "px-6 py-4 rounded-2xl border",
                                        "border-emerald-500/30",
                                        isDarkTheme ? "bg-emerald-500/10" : "bg-emerald-500/5",
                                        "shadow-[0_0_30px_rgba(52,211,153,0.25)]"
                                    )}
                                >
                                    <span className={cn("text-4xl md:text-6xl font-black uppercase tracking-tighter",
                                        isDarkTheme ? "text-white" : "text-black")}>
                                        {farmacia.nombre}
                                    </span>
                                </motion.div>
                            )}

                            <div className="flex flex-col gap-2 items-center">
                                {datoDeHoy && farmacia?.direccion && (
                                    <div className={cn("flex items-center gap-2 text-base md:text-lg font-semibold",
                                        isDarkTheme ? "text-gray-200" : "text-gray-800")}>
                                        <MapPin size={20} className="text-emerald-400 flex-shrink-0" />
                                        <span>{farmacia.direccion}</span>
                                    </div>
                                )}

                                {datoDeHoy && farmacia?.telefono && (
                                    <a
                                        href={telEnlace(farmacia.telefono)}
                                        className={cn("flex items-center gap-2 text-xl md:text-2xl font-bold",
                                            "text-emerald-400 hover:text-emerald-300 transition-colors")}
                                    >
                                        <Phone size={22} className="flex-shrink-0" />
                                        <span>{farmacia.telefono}</span>
                                    </a>
                                )}
                            </div>

                            {(!datoDeHoy || enDesacuerdo) && (
                                <div className={cn("flex items-center gap-2 text-sm font-medium max-w-xl",
                                    isDarkTheme ? "text-gray-400" : "text-gray-600")}>
                                    <AlertTriangle size={18} className="flex-shrink-0" />
                                    <span>
                                        {!datoDeHoy
                                            ? 'Sin dato verificado para hoy'
                                            : 'Fuentes en desacuerdo: mostramos la fuente primaria'}
                                    </span>
                                </div>
                            )}

                            {hayDatoViejo && farmacia && (
                                <div className={cn("text-xs font-medium max-w-xl text-center",
                                    isDarkTheme ? "text-white/40" : "text-black/40")}>
                                    <span>
                                        Último dato verificado: {farmacia.nombre}
                                        {farmacia.direccion ? ` · ${farmacia.direccion}` : ''}
                                        {' '}({fechaLegada(farmacia.fecha)})
                                    </span>
                                </div>
                            )}
                        </div>

                        {/* Sello de frescura */}
                        <div className={cn("flex flex-wrap items-center justify-between gap-2 text-xs",
                            isDarkTheme ? "text-white/60" : "text-black/60")}>
                            <span className="flex items-center gap-3">
                                {farmacia?.actualizado_at && (
                                    <span>Actualizado {horaActualizacion(farmacia.actualizado_at)}</span>
                                )}
                                {farmacia?.fuente && <span>Fuente: {farmacia.fuente}</span>}
                            </span>
                            <button
                                onClick={refrescar}
                                className={cn("underline underline-offset-2",
                                    isDarkTheme ? "hover:text-white" : "hover:text-black")}
                            >
                                Actualizar
                            </button>
                        </div>
                    </div>
                </motion.div>
            )}
        </AnimatePresence>
    );
};

export default FarmaciaOverlay;
