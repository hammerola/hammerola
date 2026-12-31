// The files the page loads only when it needs them, each a build of its own:
//
//     vite build --config vite.apart.config.mjs --mode render
//         dist/hammerola-render.js     -- the Render button's picture, from
//                                         src/render/render.js
//     vite build --config vite.apart.config.mjs --mode clipvideo
//         dist/hammerola-clipvideo.js  -- the MP4 of an assembly clip, from
//                                         src/clipvideo.js
//
// They run after vite.config.mjs, whose output they add to, and apart from it:
// chunks of one build reach what they share through each other's minified export
// names, so a tab opened before a deploy would load the new chunk against its old
// entry.
import { defineConfig } from 'vite'

/** By the mode that builds it: the module, and the specifier the page's sources
 *  import it by, which that build turns into the address of the file. */
export const APART = {
  render: { input: 'src/render/render.js', imported: './render/render.js' },
  clipvideo: { input: 'src/clipvideo.js', imported: './clipvideo.js' },
}

export const fileOf = (mode) => `hammerola-${mode}.js`

export default defineConfig(({ mode }) => ({
  base: '/_v/',
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    rollupOptions: {
      input: APART[mode].input,
      // The page calls what this file exports.
      preserveEntrySignatures: 'strict',
      output: { entryFileNames: fileOf(mode), inlineDynamicImports: true },
    },
  },
}))
