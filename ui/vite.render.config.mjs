// The build of dist/hammerola-render.js, the Render button's picture, from
// src/render/render.js. It runs after vite.config.mjs, whose output it adds to,
// and apart from it: chunks of one build reach what they share through each
// other's minified export names, so a tab opened before a deploy would load the
// new chunk against its old entry.
import { defineConfig } from 'vite'

export default defineConfig({
  base: '/_v/',
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    rollupOptions: {
      input: 'src/render/render.js',
      // The page calls what this file exports.
      preserveEntrySignatures: 'strict',
      output: { entryFileNames: 'hammerola-render.js', inlineDynamicImports: true },
    },
  },
})
