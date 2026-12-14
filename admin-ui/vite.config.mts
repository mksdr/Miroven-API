import { fileURLToPath } from 'node:url';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
  root: fileURLToPath(new URL('.', import.meta.url)),
  base: '/admin/',
  plugins: [tailwindcss(), svelte()],
  build: {
    outDir: fileURLToPath(new URL('../app/admin_dist', import.meta.url)),
    emptyOutDir: true,
    license: { fileName: 'assets/licenses.txt' },
    rolldownOptions: {
      output: { postBanner: '/* Bundled dependency licenses: /admin/assets/licenses.txt */' },
    },
  },
});
