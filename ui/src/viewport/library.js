// Getting hold of three-cad-viewer, and meshopt's decoder, without putting
// either in this bundle.
//
// The library is our own build: its source is the fork in viewer/, and
// `make viewer` writes static/_v/three-cad-viewer.esm.js and copies three's two
// files beside it, all committed (static/_v/PROVENANCE.md). three is external
// to that build, so the bundle imports it by URL
// (`import * as THREE from '/_v/three.module.js'`, with three.core.js behind it)
// rather than as a bare `three` resolved by an import map: the map would be an
// inline script, which the hub's CSP (`default-src 'self'`, no
// `'unsafe-inline'`) drops silently. The hub serves all of it at those URLs, so
// bundling a copy would fetch the bytes twice. The decoder is three's vendored
// copy, which `glbview.js` reads a view's GLB with.
//
// Hence a runtime import of a URL. Three things make it survive the build:
//   * the specifier is a variable, not a literal: vite resolves a literal
//     `import("/_v/...")` against the project root at build time;
//   * `/* @vite-ignore */` marks the unanalysable dynamic import as deliberate;
//   * the URL is absolute with exactly one path component under `/_v/`:
//     `_serve_asset()` in src/app.py serves `/_v/<one component>` and
//     `_safe_name()` rejects a slash, so a deeper path 404s.
//
// No tool can check this dependency, so `tests/test_viewport_adapter.py` checks
// that every URL here names a file in static/_v/ and that nothing imports the
// library statically.

/** Where the hub serves the vendored library. Also read by the Python tests. */
export const VIEWER_MODULE_URL = "/_v/three-cad-viewer.esm.js";
/** three's two files, which the library imports by these URLs. */
export const THREE_MODULE_URLS = ["/_v/three.module.js", "/_v/three.core.js"];
/** three's copy of meshopt's decoder (static/_v/PROVENANCE.md). */
export const MESHOPT_DECODER_URL = "/_v/meshopt_decoder.module.js";

/**
 * `import()` of `url`, once per page however many callers ask.
 *
 * The memo is dropped on failure: a rejected module promise is permanent in the
 * browser's module map, but the failure is as likely a hub restart mid-deploy as
 * a missing file, so the page retries when the reader switches views.
 */
function once(url, first = () => {}) {
  let pending = null;
  return () => {
    if (!pending) {
      first();
      pending = import(/* @vite-ignore */ url).catch((error) => {
        pending = null;
        throw error;
      });
    }
    return pending;
  };
}

/** All three files of the library asked for at once. Imported, the library is
 *  a chain — its bundle names three.module.js, which names three.core.js, each
 *  fetched after the one before it has arrived — and a `modulepreload` link
 *  starts each now; the import then finds them in the module map. A link added
 *  from script passes the CSP as `script-src 'self'`. */
let preloaded = false;
function preload() {
  if (preloaded) return;
  preloaded = true;
  for (const href of [VIEWER_MODULE_URL, ...THREE_MODULE_URLS]) {
    const link = document.createElement("link");
    link.rel = "modulepreload";
    link.href = href;
    document.head.appendChild(link);
  }
}

/**
 * The library's module namespace: `Viewer`, `Display`, and `THREE` (three's
 * namespace re-exported by the fork), which the scene widgets are built from
 * (`scene3d.js`).
 */
export const loadViewerLibrary = once(VIEWER_MODULE_URL, preload);

/** The decoder's module namespace; `MeshoptDecoder` is what `glbview.js` takes. */
export const loadMeshoptDecoder = once(MESHOPT_DECODER_URL);
