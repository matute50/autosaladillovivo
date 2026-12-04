'use client';

import React, { useEffect, useState } from 'react';
import { INTRO_ASSET_PATHS, introUrl } from '@/lib/introAssets';

const PreloadIntros: React.FC = () => {
  const [shouldLoad, setShouldLoad] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => {
      setShouldLoad(true);
    }, 2500);
    return () => clearTimeout(timer);
  }, []);

  if (!shouldLoad) {
    return null;
  }

  return (
    <div
      style={{
        display: 'none',
        visibility: 'hidden',
        position: 'absolute',
        width: 0,
        height: 0,
        overflow: 'hidden',
      }}
      aria-hidden="true"
    >
      <video
        key="intro1"
        src={introUrl(INTRO_ASSET_PATHS[0])}
        preload="metadata"
        muted
        playsInline
        autoPlay={false}
      />
    </div>
  );
};

export default PreloadIntros;