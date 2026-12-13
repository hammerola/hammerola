// ui/src/viewport/library.js: the viewer library's three files are asked for
// together, by `modulepreload` links, rather than one after another as the
// import chain finds them. The import itself fails here, where the hub's
// `/_v/` is not served; the links are what is checked.

import { describe, expect, it } from 'vitest'

import { THREE_MODULE_URLS, VIEWER_MODULE_URL, loadViewerLibrary } from '../src/viewport/library.js'

const preloads = () => [...document.head.querySelectorAll('link[rel="modulepreload"]')]
  .map((link) => link.getAttribute('href'))

describe('loading the viewer library', () => {
  it('asks for all three of its files at once, once', async () => {
    await expect(loadViewerLibrary()).rejects.toThrow()
    await expect(loadViewerLibrary()).rejects.toThrow()
    expect(preloads()).toEqual([VIEWER_MODULE_URL, ...THREE_MODULE_URLS])
  })
})
