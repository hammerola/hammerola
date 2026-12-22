// Safari's pinch passed on to the views (ui/src/safaripinch.js). jsdom has no
// gesture events, so they are plain ones here with the fields WebKit gives.

import { afterEach, describe, expect, it, vi } from 'vitest'

import { wheelMove } from '../src/gerber.js'
import { passPinches } from '../src/safaripinch.js'

afterEach(() => vi.unstubAllGlobals())

/** A document whose one element, in a shadow tree as the KiCad viewer's, zooms
 *  on a pinch when `takes`, and the gesture over a point of it, answering
 *  whether it was kept from the browser. */
function pinchable(takes) {
  const doc = document.implementation.createHTMLDocument()
  const tree = doc.body.appendChild(doc.createElement('div')).attachShadow({ mode: 'open' })
  const view = tree.appendChild(doc.createElement('canvas'))
  const seen = { zoom: 1, at: null }
  view.addEventListener('wheel', (event) => {
    if (!takes) return
    event.preventDefault()
    seen.zoom *= wheelMove(event).factor
    seen.at = [event.clientX, event.clientY]
  })
  passPinches(doc)
  const gesture = (type, scale) => {
    const event = Object.assign(new Event(type, { bubbles: true, cancelable: true, composed: true }), { scale, clientX: 30, clientY: 40 })
    view.dispatchEvent(event)
    return event.defaultPrevented
  }
  return { gesture, seen }
}

describe('passPinches', () => {
  it('zooms a view by the scale of each gesture, about the pointer', () => {
    const { gesture, seen } = pinchable(true)
    // The second gesture counts its scale from 1 again.
    for (const [scales, zoom] of [[[1.2, 1.5, 2], 2], [[0.7, 0.5], 1]]) {
      expect(gesture('gesturestart', 1)).toBe(true)
      for (const scale of scales) expect(gesture('gesturechange', scale)).toBe(true)
      expect(seen.zoom).toBeCloseTo(zoom, 9)
    }
    expect(seen.at).toEqual([30, 40])
  })

  it('leaves the browser a pinch no view takes', () => {
    const { gesture } = pinchable(false)
    expect(gesture('gesturestart', 1)).toBe(false)
    expect(gesture('gesturechange', 1.2)).toBe(false)
  })

  it('passes nothing on from a touch screen, whose touches the views read themselves', () => {
    vi.stubGlobal('navigator', { maxTouchPoints: 5 })
    const { gesture, seen } = pinchable(true)
    expect(gesture('gesturestart', 1)).toBe(false)
    expect(gesture('gesturechange', 1.2)).toBe(false)
    expect(seen.zoom).toBe(1)
  })
})
