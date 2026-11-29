import {defineConfig} from 'vite';

export default defineConfig({
  base: '/ui/',
  publicDir: false,
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:18787',
      '/static': 'http://127.0.0.1:18787',
      '/uploads': 'http://127.0.0.1:18787',
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('/node_modules/')) return 'vendor';
        },
      },
    },
  },
});
