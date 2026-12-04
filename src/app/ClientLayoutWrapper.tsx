'use client';

import React, { useEffect } from 'react';
import Header from '@/components/Header';
import Footer from '@/components/Footer';
import dynamic from 'next/dynamic';
import { usePlayerStore } from '@/store/usePlayerStore';
import StreamListener from '@/components/StreamListener';

interface ClientLayoutWrapperProps {
  children: React.ReactNode;
}

export default function ClientLayoutWrapper({ children }: ClientLayoutWrapperProps) {
  useEffect(() => {
    // Spec 2026-12-04 §9: la primera interaccion habilita la intro (gate por carga).
    const markInteracted = () => usePlayerStore.getState().markUserInteracted();
    window.addEventListener('pointerdown', markInteracted, { once: true });
    return () => window.removeEventListener('pointerdown', markInteracted);
  }, []);

  const viewMode = usePlayerStore(state => state.viewMode);

  // Carga diferida del componente de precarga
  const PreloadIntros = dynamic(() => import('@/components/PreloadIntros'), {
    ssr: false,
  });

  return (
    <>
      <PreloadIntros />
      <StreamListener />
      {viewMode === 'diario' && <Header />}
      {children}
      {viewMode === 'diario' && <Footer />}
    </>
  );
}