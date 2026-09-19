import type {NextConfig} from 'next';

// Keep development and production artifacts separate. Running `next build`
// while `next dev` is active can otherwise replace the dev CSS manifest and
// make /_next/static/css/app/layout.css return 404 until the server restarts.
const config:NextConfig={
  output:'standalone',
  distDir:process.env.NEXT_DIST_DIR??'.next',
};

export default config;
