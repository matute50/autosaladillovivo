export interface Article {
  id: string;
  titulo: string;
  slug: string;
  description: string;
  resumen: string;
  contenido: string;
  fecha: string;
  created_at: string;
  updatedAt: string;
  autor: string;
  categoria: string | null;
  imageUrl: string;
  featureStatus: 'featured' | 'secondary' | 'tertiary' | null;
  meta_title?: string;
  meta_description?: string;
  meta_keywords?: string;
  audio_url?: string | null;
  url_slide?: string | null;
  animation_duration?: number; // <--- Agregado para corregir el error de build
  titulo_gancho_imagen?: string | null; // Gancho único que se muestra sobre la foto
}

export interface SupabaseArticle {
  id: string;
  title: string;
  text: string;
  image_url: string;
  featureStatus: 'featured' | 'secondary' | 'tertiary' | null;
  created_at: string;
  updatedAt: string;
  slug: string;
  description: string;
  meta_title?: string;
  meta_description?: string;
  meta_keywords?: string;
  audio_url?: string;
  url_slide?: string;
  animation_duration?: number; // <--- Agregado para consistencia
  titulo_gancho_imagen?: string; // Gancho único generado por el rewriter
}

export interface Video {
  id: string;
  nombre: string;
  url: string;
  createdAt: string;
  categoria: string;
  imagen: string;
  novedad: boolean;
  isLiveThumbnail?: boolean;
  isEvent?: boolean;
  forzar_video?: boolean;
  type?: 'video' | 'stream' | 'image' | 'html';
  title?: string;
  duration?: number;
  volumen_extra?: number;
}

export interface SlideMedia extends Video {
  imageSourceUrl?: string;
  audioSourceUrl?: string;
  url_slide?: string;
  resumen?: string;
  startAt?: number;
}

export interface Interview {
  id: string;
  nombre: string;
  url: string;
  createdAt: string;
  updatedAt: string;
  categoria: string;
  imagen: string;
}

export interface Banner {
  id: string;
  imageUrl: string;
  nombre: string;
  isActive: boolean;
}

export interface Ad {
  id: string;
  imageUrl: string;
  name: string;
  isActive: boolean;
  linkUrl?: string;
}

export interface CalendarEvent {
  nombre: string;
  fecha: string;
  hora: string;
}

export interface FarmaciaTurno {
  fecha: string;
  nombre: string | null;
  direccion: string | null;
  telefono: string | null;
  fuente: string;
  fuentes: string[];
  discrepancia: Record<string, string> | null;
  stale: boolean;
  actualizado_at: string;
}

export interface TickerText {
  text: string;
  isActive: boolean;
}

export interface ExclusiveVideoCarouselProps {
  videos: Video[];
  isLoading: boolean;
  carouselId: string;
  isLive?: boolean;
  onVideoClick?: (video: Video) => void;
  loop?: boolean;
}

// Main data structure for the home page
export interface PageData {
  articles: {
    featuredNews: Article | null;
    secondaryNews: Article[];
    tertiaryNews: Article[];
    otherNews: Article[];
    allNews: Article[];
  };
  videos: {
    featuredVideo: Video | null;
    recentVideos: Video[];
    allVideos: Video[];
    videoCategories: string[];
  };
  tickerTexts: string[];
  interviews: Interview[];
  banners: Banner[];
  ads: Ad[];
  events: CalendarEvent[];
}