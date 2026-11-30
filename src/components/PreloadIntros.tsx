'use client';

import React, { useEffect, useState } from 'react';

const INTRO_VIDEOS = [
  '/videos_intro/intro1.mp4',
  // other intros omitted for brevity
];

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
        src="/videos_intro/intro1.mp4"
        preload="metadata"
        muted
        playsInline
        autoPlay={false}
      />
    </div>
  );
};

export default PreloadIntros;