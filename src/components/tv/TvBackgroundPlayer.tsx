'use client';

import { useEffect, useRef } from 'react';
import { usePlayerStore } from '@/store/usePlayerStore';
import VideoPlayer from '@/components/VideoPlayer';
import Image from 'next/image';
import { useVolumeStore } from '@/store/useVolumeStore';
import { motion, AnimatePresence } from 'framer-motion';

const IntroLayer = ({ video, onFinish }: { video: any; onFinish: () => void }) => {
  const onFinishRef = useRef(onFinish);
  useEffect(() => {
    onFinishRef.current = onFinish;
  }, [onFinish]);

  useEffect(() => {
    const timer = setTimeout(() => {
      if (onFinishRef.current) {
        onFinishRef.current();
      }
    }, 4100);
    return () => clearTimeout(timer);
  }, []);

  if (!video) return null;

  return (
    <div className="absolute inset-0 z-30 bg-black pointer-events-none">
      <video
        src={video.url}
        autoPlay
        playsInline
        muted
        className="w-full h-full object-contain"
        onError={(e) => console.error("Intro Error (Ignored):", e)}
      />
    </div>
  );
};

const TvBackgroundPlayer = () => {
  const {
    currentVideo,
    handleOnEnded,
    isPlaying,
    isPreRollOverlayActive,
    overlayIntroVideo,
    isContentPlaying,
    finishIntro,
  } = usePlayerStore();

  const { volume, isMuted, setVolume } = useVolumeStore();

  const handleIntroFinish = () => {
    finishIntro();
  };

  if (!currentVideo) {
    return (
      <div className="absolute inset-0 z-0">
        <Image
          src="/FONDO_OSCURO.webp"
          alt="Background"
          fill
          className="object-cover"
          priority
        />
        <div className="absolute inset-0 bg-black/40" />
      </div>
    );
  }

  return (
    <div className="absolute inset-0 z-0 bg-black">
      {/* CAPA SUPERIOR: Intro Overlay (Zero-Branding) */}
      <AnimatePresence>
        {isPreRollOverlayActive && overlayIntroVideo && (
          <IntroLayer
            key={overlayIntroVideo.id}
            video={overlayIntroVideo}
            onFinish={handleIntroFinish}
          />
        )}
      </AnimatePresence>

      {/* CAPA INFERIOR: Video principal (Content) */}
      {currentVideo && (
        <div className="absolute inset-0 z-20">
          <VideoPlayer
            key={currentVideo.id}
            videoUrl={currentVideo.url}
            autoplay={isPlaying && isContentPlaying}
            onClose={() => handleOnEnded(setVolume)}
            imageUrl={currentVideo.imagen}
            audioUrl={currentVideo.audioSourceUrl}
            id={currentVideo.id}
            playerVolume={isMuted || isPreRollOverlayActive || !isContentPlaying ? 0 : volume}
            muted={isPreRollOverlayActive || !isContentPlaying}
            startAt={currentVideo.startAt}
          />
        </div>
      )}

      <div className="absolute inset-0 bg-black/20 pointer-events-none z-40" />
      <AnimatePresence>
        {!isPlaying && (
          <>
            <motion.div
              key="tv-top-bar"
              className="absolute top-0 left-0 w-full h-[12%] bg-black z-50 pointer-events-none"
              initial={{ y: "-100%" }}
              animate={{ y: "0%" }}
              exit={{ y: "-100%" }}
              transition={{ duration: 0.5, ease: "easeInOut" }}
            />
            <motion.div
              key="tv-bottom-bar"
              className="absolute bottom-0 left-0 w-full h-[12%] bg-black z-50 pointer-events-none"
              initial={{ y: "100%" }}
              animate={{ y: "0%" }}
              exit={{ y: "100%" }}
              transition={{ duration: 0.5, ease: "easeInOut" }}
            />
          </>
        )}
      </AnimatePresence>
    </div>
  );
};

export default TvBackgroundPlayer;