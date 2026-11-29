import localFont from 'next/font/local';

const centuryGothic = localFont({
  src: [
    {
      path: '/home/matias/saladillo-vivo-pro/public/fonts/CenturyGothic-Bold.woff2',
      weight: '400',
      style: 'normal',
    },
    {
      path: '/home/matias/saladillo-vivo-pro/public/fonts/CenturyGothic-Bold.woff2',
      weight: '700',
      style: 'normal',
    },
  ],
  variable: '--font-century-gothic',
  display: 'swap',
  preload: true,
});