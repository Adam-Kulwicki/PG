import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// Domyślny adres backendu dla lokalnego proxy deweloperskiego.
const DEFAULT_BACKEND_ORIGIN = 'http://localhost:3000';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    host: true,
    proxy: {
      '/api': {
        target: DEFAULT_BACKEND_ORIGIN,
        changeOrigin: true,
      },
      '/health': {
        target: DEFAULT_BACKEND_ORIGIN,
        changeOrigin: true,
      },
      '/docs': {
        target: DEFAULT_BACKEND_ORIGIN,
        changeOrigin: true,
      },
      '/api-docs': {
        target: DEFAULT_BACKEND_ORIGIN,
        changeOrigin: true,
      },
      '/ws': {
        target: DEFAULT_BACKEND_ORIGIN,
        ws: true,
        changeOrigin: true,
      },
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          'vendor-react': ['react', 'react-dom', 'react-router-dom'],
          'vendor-query': ['@tanstack/react-query'],
          'vendor-charts': ['recharts'],
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
  },
});
