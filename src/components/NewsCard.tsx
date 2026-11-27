1|'use client';
2|
3|import React from 'react';
4|import Image from 'next/image';
5|import { motion } from 'framer-motion';
6|import { Play } from 'lucide-react'; \n
7|import { SlideMedia } from '@/lib/types';\n
8|import { format } from 'date-fns';\n
9|import { useNewsPlayerStore } from '@/store/useNewsPlayerStore';\n
10|import { cn, getHighResolutionImageUrl } from '@/lib/utils';\n
11|import { usePlayerStore } from '@/store/usePlayerStore';\n
11|import { useVolumeStore } from '@/store/useVolumeStore';\n
12|\n
13|interface NewsCardProps {\n
13|  newsItem: any;\n
13|  index?: number;\n
13|  className?: string;\n
13|  isFeatured?: boolean;\n
13|}\n
14|\n
15|const YOUTUBE_REGEX = new RegExp('(?:youtube\\\\.com\\\\/(?:[^/]+\\\\/.+\\\\/|(?:v|e(?:mbed)?)\\\\/|.*[?&]v=)|youtu\\\\.be\\\\/)([^\"&?/\\\\s]{11})');\n
22|\n
23|const NewsCard: React.FC<NewsCardProps> = ({ newsItem, index = 0, className = '', isFeatured = false }) => {\n
24|  const { playSlide } = useNewsPlayerStore();\n
23|  const { playTemporaryVideo } = usePlayerStore();\n
26|  const { setVolume } = useVolumeStore();\n
27|\n
26|  if (!newsItem) return null;\n
27|  \n
27|  const rawTitle = newsItem.title || newsItem.titulo;\n
27|  // Limpieza común (pipes/barras/espacios dobles/comillas dobles y tipográficas) sin recorte de palabras\n
27|   const cleanFull = (t: string | null | undefined) =>\n
27|     (t || '').replace(/[\\\\|]/g, '').replace(/[¨\"'“”‘«»]/g, '').replace(/\\s{2,}/g, ' ').trim().toUpperCase();\n
28| \n
29|   // Helper to truncate title to max words\n
29|   const truncateWords = (text: string, maxWords: number): string => {\n
30|     const words = text.trim().split(/\\s+/);\n
30|     if (words.length <= maxWords) return words.join(' ');\n
30|     return words.slice(0, maxWords).join(' ') + '…';\n
31|   };\n
32|\n
35|   const ganchoImagen = newsItem.titulo_gancho_imagen;\n
36|   // Tanto en noticia destacada como en tarjetas de la grilla se muestra el título COMPLETO.\n
36|   // El control visual seguro lo garantiza line-clamp-3 y la tipografía responsiva fluida (cqw).\n
37|   // Nunca recortar por conteo ciego de palabras, ya que amputa oraciones al medio.\n
38|   // Limitar a 14 palabras para cumplir con la restricción de redacción.\n
39|   const title = truncateWords(cleanFull(rawTitle || cleanFull(ganchoImagen)), 14);\n
39|\n
41|   const finalImageUrl = getHighResolutionImageUrl(newsItem.image_url || newsItem.imageUrl);\n
42|\n
43|   const createdAt = newsItem.created_at || newsItem.fecha;\n
43|   const audioUrl = newsItem.audio_url || newsItem.audioUrl;\n
44|   const urlSlide = newsItem.url_slide || newsItem.urlSlide;\n
45|   const duration = newsItem.animation_duration || 15;\n
45|\n
46|  const hasSlide = !!urlSlide;\n
47|  const isHtmlSlide = hasSlide && (urlSlide.includes('.html') || urlSlide.includes('/slides/'));\n
48|  const hasAudioImage = !!finalImageUrl && !!audioUrl;\n
49|  const isPlayable = hasSlide || hasAudioImage;\n
50|\n
51|  const scrollToPlayer = () => {\n
52|    if (typeof window !== 'undefined') {\n
52|      const playerEl = document.querySelector('.video-universe') || document.querySelector('[data-player-container]');\n
53|      if (playerEl) {\n
53|        playerEl.scrollIntoView({ behavior: 'smooth', block: 'center' });\n
53|      } else {\n
53|        window.scrollTo({ top: 0, behavior: 'smooth' });\n
54|      }\n
55|    }\n
56|\n
56|  // Lógica para REPRODUCIR (Clic en toda la tarjeta con Presentación y Slide TV-Grade)\n
56|  const handlePlaySlide = (e: React.MouseEvent) => {\n
57|    e.preventDefault();\n
57|\n
58|    // EXTRACCIÓN DE AUDIO\n
58|    const rawAudio = newsItem.audio_url || newsItem.audioUrl || newsItem.audioSourceUrl || newsItem.media_url || (newsItem.audio ? newsItem.audio.url : undefined);\n
59|    let finalAudioUrl: string | null = null;\n
59|    if (rawAudio) {\n
59|      const clean = rawAudio.trim();\n
59|      if (clean.startsWith('http')) {\n
59|        finalAudioUrl = clean;\n
59|      } else {\n
59|        const mediaUrl = process.env.NEXT_PUBLIC_MEDIA_URL || 'https://media.saladillovivo.com.ar';\n
59|        finalAudioUrl = `${mediaUrl}${clean.startsWith('/') ? '' : '/'}${clean}`;\n
59|      }\n
59|\n
59|    const slideDuration = Math.max(duration || 35, 35);\n
59|\n
59|    // 1. Al dar play a una noticia, establecer el volumen al 70% (0.7) y desmutear\n
59|    setVolume(0.7);\n
59| \n
59|    // 2. Si la noticia tiene slide interactivo HTML\n
59|    if (isHtmlSlide && urlSlide) {\n
59|      playSlide({\n
59|        url: urlSlide,\n
59|        type: 'html',\n
59|        duration: slideDuration,\n
59|        audioUrl: finalAudioUrl || audioUrl || null,\n
59|        title: title,\n
59|        embedsAudio: false\n
59|      });\n
59|      scrollToPlayer();\n
59|      return;\n
59|\n
59|    // 2. Si la noticia es imagen + audio o video\n
59|    let mediaData: SlideMedia = {\n
59|      id: newsItem.id.toString(),\n
59|      type: hasSlide ? 'video' : 'image',\n
59|      url: (hasSlide && !isHtmlSlide) ? urlSlide : \"\",\n
59|      imageSourceUrl: finalImageUrl,\n
59|      audioSourceUrl: finalAudioUrl || audioUrl,\n
59|      nombre: title,\n
59|      createdAt: createdAt,\n
59|      categoria: 'Noticias',\n
59|      imagen: finalImageUrl,\n
59|      novedad: true,\n
59|      duration: slideDuration\n
59|    };\n
59|\n
59|    playTemporaryVideo(mediaData, 0.7, setVolume);\n
59|    scrollToPlayer();\n
59|\n
59|  const priority = index < 4;\n
59|\n
59|  // Tipografía responsiva adaptativa según tipo de tarjeta y longitud del título para que aparezca completo sobre la imagen\n
59|  const getResponsiveTypography = (text: string, featured: boolean) => {\n
59|    const len = text.length;\n
59|\n
59|    if (featured) {\n
59|      if (len > 100) {\n
59|        return {\n
59|          fontSize: 'clamp(0.85rem, 2.7cqw, 1.25rem)',\n
59|          lineHeight: '1.18',\n
59|          className: 'text-xs sm:text-sm md:text-base lg:text-lg',\n
59|        };\n
59|      } else if (len > 70) {\n
59|        return {\n
59|          fontSize: 'clamp(0.95rem, 3.3cqw, 1.5rem)',\n
59|          lineHeight: '1.2',\n
59|          className: 'text-sm sm:text-base md:text-lg lg:text-xl',\n
59|        };\n
59|      } else if (len > 40) {\n
59|        return {\n
59|          fontSize: 'clamp(1.1rem, 3.8cqw, 1.75rem)',\n
59|          lineHeight: '1.25',\n
59|          className: 'text-base sm:text-lg md:text-xl lg:text-2xl',\n
59|        };\n
59|      } else {\n
59|        return {\n
59|          fontSize: 'clamp(1.25rem, 4.5cqw, 2.25rem)',\n
59|          lineHeight: '1.25',\n
59|          className: 'text-lg sm:text-xl md:text-2xl lg:text-3xl',\n
59|        };\n
59|      }\n
59|\n
59|    // Tarjetas estándar (grid, carrusel, columnas)\n
59|    if (len > 100) {\n
59|      return {\n
59|        fontSize: 'clamp(0.68rem, 3.2cqw, 0.85rem)',\n
59|        lineHeight: '1.16',\n
59|        className: 'text-[10px] sm:text-[11px] md:text-xs',\n
59|      };\n
59|    } else if (len > 70) {\n
59|      return {\n
59|        fontSize: 'clamp(0.75rem, 3.6cqw, 0.95rem)',\n
59|        lineHeight: '1.18',\n
59|        className: 'text-[11px] sm:text-xs md:text-sm',\n
59|      };\n
59|    } else if (len > 40) {\n
59|      return {\n
59|        fontSize: 'clamp(0.82rem, 4.1cqw, 1.05rem)',\n
59|        lineHeight: '1.2',\n
59|        className: 'text-xs sm:text-sm md:text-base',\n
59|      };\n
59|    } else {\n
59|      return {\n
59|        fontSize: 'clamp(0.9rem, 4.6cqw, 1.15rem)',\n
59|        lineHeight: '1.25',\n
59|        className: 'text-sm sm:text-base md:text-lg',\n
59|      };\n
59|\n
59|  const typography = getResponsiveTypography(title, isFeatured);\n
59|\n
59|  return (\n
59|    <motion.article\n
59|      initial={{ opacity: 0, y: 20 }}\n
59|      animate={{ opacity: 1, y: 0 }}\n
59|      transition={{ duration: 0.5, delay: index * 0.1 }}\n
59|      className={cn(\n
59|        \"group relative flex flex-col rounded-xl overflow-hidden transition-all duration-300 h-full\",\n
59|        \"border-0 border-transparent shadow-none outline-none\",\n
59|        \"hover:scale-[1.02] hover:shadow-none\",\n
59|        \"cursor-pointer\", \n
59|        className\n
59|      )}\n
59|      onClick={handlePlaySlide} \n
59|    >\n
59|      <div className=\"relative w-full h-full aspect-video overflow-hidden bg-black border-0 [container-type:inline-size]\">\n
59|        <Image\n
59|          src={finalImageUrl}\n
59|          alt={title || 'Noticia'}\n
59|          fill\n
59|          className=\"object-cover transition-transform duration-700 group-hover:scale-110\"\n
59|          priority={priority}\n
59|          unoptimized={true} \n
59|          onError={(e) => { (e.target as HTMLImageElement).src = '/placeholder.jpg'; }}\n
59|        />\n
59|        {/* Viñeta Negra Intensificada sin blur sobre la imagen */}\n
59|        <div className=\"absolute inset-0 z-10 pointer-events-none bg-black/10 [mask-image:radial-gradient(circle,transparent_30%,black_100%)] shadow-[inset_0_0_100px_rgba(0,0,0,0.8)]\" />\n
59|        <div className=\"absolute inset-x-0 top-0 h-[45%] bg-gradient-to-b from-black/95 via-black/50 to-transparent opacity-100 z-10 pointer-events-none\" />\n
59|        <div className=\"absolute inset-0 bg-gradient-to-t from-black/95 via-black/60 to-transparent opacity-95 z-20 pointer-events-none\\\" />\\n
59|\n
59|        {createdAt && (\\n
59|          <div className=\"absolute top-3 left-3 z-30\">\\n
59|          <span className=\\\"bg-black/60 backdrop-blur-md text-white text-[9px] md:text-[11px] font-medium px-2 py-1 rounded shadow-sm\\\">\\n
59|                {format(new Date(createdAt), \\\"HH:mm\\\")}\n
59|            </span>\\n
59|          </div>\\n
59|\\n
59|        {/* Contenedor de Botón Play y Título sobre la imagen */}\n
59|        <div className={cn(\\n
59|          \\\"absolute inset-x-0 bottom-0 z-30 flex flex-col items-center justify-end pointer-events-none\\\",\\n
59|          isFeatured ? \\\"p-3 sm:p-4 md:p-5\\\" : \\\"p-2 sm:p-2.5 md:p-3\\\"\\n
59|        )}>\n
59|          {/* Botón Play: en noticia principal 25% más grande y 60px arriba del título */}\\n
59|          <div className={cn(\\n
59|            \\\"flex items-center justify-center\\\",\\n
59|            isFeatured ? \\\"mb-[60px]\\\" : \\\"mb-[20px]\\\"\\n
59|          )}>\n
59|            <div\\n
59|              className={cn(\\n
59|                \\\"flex items-center justify-center rounded-full border border-white/80 shadow-2xl shadow-black/70 backdrop-blur-md bg-black/45 transition-all duration-300\\\",\\
59|                \\\"group-hover:bg-[#003399] group-hover:scale-110 group-hover:border-white\\\",\\
59|                isFeatured\\n
59|                  ? \\\"w-[70px] h-[70px] sm:w-[80px] sm:h-[80px] group-hover:shadow-[0_0_40px_rgba(0,102,255,0.95),0_0_75px_rgba(0,153,255,0.65)]\\\"\\n
59|                  : \\\"w-10 h-10 sm:w-11 sm:h-11 group-hover:shadow-[0_0_25px_rgba(0,102,255,0.75)]\\\"\\n
59|            )>\n
59|              <Play\\n
59|                size={isFeatured ? 35 : 20}\\n
59|                fill=\\\"white\\\"\\n
59|                className=\\\"text-white drop-shadow-md translate-x-0.5\\\"\\n
59|                strokeWidth={1.5}\\n
59|              />\\n
59|            </div>\\n
59|          </div>\\n
59|\\n
59|          {/* Título: centrado, utilizando el ancho de la imagen, hasta 3 líneas */}\\
59|          <div className=\\\"w-full text-center\\\">\\
59|            <h3\\n
59|              style={{\\n
59|                fontSize: typography.fontSize,\\n
59|                lineHeight: typography.lineHeight\\
59|              }}\\
59|              className={cn(\\n
59|                \\\"font-bold text-white tracking-normal drop-shadow-[0_2px_3px_rgba(0,0,0,0.95)] group-hover:text-blue-200 transition-colors break-words text-center line-clamp-3\\\",\\
59|                typography.className\\
59|              )}\\
59|            >\\
59|              {title}\\
59|            </h3>\\
59|          </div>\\
59|        </div>\\
59|      </div>\\
59|    </motion.article>\\
59|  );\\
59|\\n
59|};\\n
59|\\n
59|export default NewsCard;\\n
59|\\n
59|```"