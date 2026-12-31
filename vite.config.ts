import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Server-rendered app: Vite builds only the React enhancement bundle
// (dist/enhance.js, served as /static/enhance.js) and copies the legacy
// static/ assets verbatim into dist/ via publicDir, so every existing
// /static/<name> URL serves byte-identical content. Legacy classic
// scripts are deliberately NOT bundled: bundling would change their
// global/top-level semantics and break inline handler references.
export default defineConfig({
  plugins: [react()],
  publicDir: 'static',
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
  },
  resolve: {
    alias: {
      // @firm/run-ui ships src/ since 926b472 (dist/ is not tracked in
      // git), so alias the package name to its TypeScript source entry.
      '@firm/run-ui': fileURLToPath(
        new URL('./node_modules/@firm/run-ui/src/index.ts', import.meta.url),
      ),
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
    lib: {
      entry: 'src/enhance.tsx',
      formats: ['iife'],
      name: 'RepoExplorerEnhance',
      fileName: () => 'enhance.js',
    },
  },
});
