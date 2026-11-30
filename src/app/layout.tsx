import localFont from 'next/font/local';

const centuryGothic = localFont({
  src: [
    {
      path: "../../public/fonts/CenturyGothic-Bold.woff2",
      weight: '400',
      style: 'normal',
    },
    {
      path: "../../public/fonts/CenturyGothic-Bold.woff2",
      weight: '700',
      style: 'normal',
    },
  ],
  variable: '--font-century-gothic',
  display: 'swap',
  preload: true,
});
