// A touchpad's pinch on a picture the browser draws (ui/src/pinchzoom.js). jsdom
// lays nothing out, so the picture and its box here are laid out by hand, as a
// browser does: the picture at the size its style names or, naming none, at the
// one it opens at, in the middle of the box while its margins are `auto`, else
// where they put it, and the box scrolling over the picture and its padding.

import { describe, expect, it } from 'vitest'

import { pinchZoom } from '../src/pinchzoom.js'

const VIEW = { width: 1000, height: 500 }
const OWN = { width: '', minWidth: '', height: '', minHeight: '', margin: 'auto', padding: '',
  backgroundClip: '', translate: '' }

/** A picture that opens at `width` by `height` in the middle of a box of
 *  `VIEW`, pinchable. */
function pictured(width, height, localName = 'img') {
  const style = { ...OWN }
  const scroll = { x: 0, y: 0 }
  /** One axis: where the picture starts, its size and how long the scroll is. */
  const axis = (named, opened, room, before, after) => {
    const size = parseFloat(named) || opened
    const start = before === undefined ? Math.max(0, (room - size) / 2) : before
    return { start, size, length: Math.max(room, start + size + (after || 0)) }
  }
  const laid = () => {
    const [north, , , west] = style.margin === 'auto' ? [] : style.margin.split(' ').map(parseFloat)
    const [, east, south] = style.padding.split(' ').map(parseFloat)
    return { x: axis(style.width, width, VIEW.width, west, east), y: axis(style.height, height, VIEW.height, north, south) }
  }
  /** Where the picture is on screen, the scroll kept within its length. */
  const rect = () => {
    const { x, y } = laid()
    scroll.x = Math.max(0, Math.min(x.length - VIEW.width, scroll.x))
    scroll.y = Math.max(0, Math.min(y.length - VIEW.height, scroll.y))
    return { left: x.start - scroll.x, top: y.start - scroll.y, width: x.size, height: y.size }
  }
  /** Its box as the browser gives it, the padding within. */
  const padded = () => {
    const [, east = 0, south = 0] = style.padding.split(' ').map((part) => parseFloat(part) || 0)
    const { left, top, width: across, height: down } = rect()
    return { left, top, width: across + east, height: down + south }
  }
  let listener
  const box = {
    clientWidth: VIEW.width,
    clientHeight: VIEW.height,
    get scrollWidth() { return laid().x.length },
    get scrollHeight() { return laid().y.length },
    getBoundingClientRect: () => ({ left: 0, top: 0 }),
    scrollBy(dx, dy) {
      scroll.x += dx
      scroll.y += dy
    },
    addEventListener(type, added, { passive }) {
      expect([type, passive]).toEqual(['wheel', false])
      listener = added
    },
  }
  const attributes = {}
  const picture = { localName, style, getBoundingClientRect: padded,
    hasAttribute: (name) => name in attributes, setAttribute: (name, value) => { attributes[name] = value } }
  pinchZoom(picture, box)
  /** A wheel event over the box; whether it was kept from the browser. */
  const wheel = (init) => {
    const event = new WheelEvent('wheel', { cancelable: true, ...init })
    listener(event)
    return event.defaultPrevented
  }
  /** The share of the picture across and down under the point `x`, `y`. */
  const under = (x, y) => {
    const { left, top, width: across, height: down } = rect()
    return [(x - left) / across, (y - top) / down]
  }
  return { wheel, under, rect, style, attributes }
}

describe('pinchZoom', () => {
  it.each([
    ['as large as the box', 1000, 500, 700, 200],
    ['smaller than the box, by its far corner', 400, 100, 690, 290],
    ['smaller than the box, by its near corner', 400, 100, 305, 205],
    ['larger than the box', 3000, 2000, 900, 40],
  ])('keeps the point under the pointer of a picture %s', (_, width, height, clientX, clientY) => {
    const one = pictured(width, height)
    const point = one.under(clientX, clientY)
    for (let i = 0; i < 8; i += 1) {
      expect(one.wheel({ clientX, clientY, deltaY: -30, ctrlKey: true })).toBe(true)
      one.under(clientX, clientY).forEach((share, k) => expect(share).toBeCloseTo(point[k], 6))
    }
    expect(one.rect().width).toBeCloseTo(width * Math.exp(2.4), 6)
  })

  it('leaves a two-finger swipe to the browser', () => {
    const one = pictured(400, 300)
    one.wheel({ deltaY: -30, ctrlKey: true })
    const zoomed = one.rect()
    expect(one.wheel({ deltaY: -30 })).toBe(false)
    expect(one.rect()).toEqual(zoomed)
  })

  it('zooms out to the look the picture opened with, its own styles back in place', () => {
    const one = pictured(400, 300)
    one.wheel({ clientX: 690, clientY: 380, deltaY: -30, ctrlKey: true })
    for (let i = 0; i < 5; i += 1) one.wheel({ clientX: 310, clientY: 110, deltaY: 40, ctrlKey: true })
    expect(one.style).toEqual(OWN)
  })

  it('zooms a picture larger than the box out until the box holds it whole, in the middle', () => {
    const one = pictured(2000, 2000)
    for (let i = 0; i < 9; i += 1) one.wheel({ clientX: 900, clientY: 400, deltaY: 40, ctrlKey: true })
    expect(one.rect()).toEqual({ left: 250, top: 0, width: 500, height: 500 })
  })

  it('gives an SVG with no viewBox the one of the size it opened at, once', () => {
    const one = pictured(300, 100, 'svg')
    one.wheel({ deltaY: -30, ctrlKey: true })
    one.wheel({ deltaY: -30, ctrlKey: true })
    expect(one.attributes).toEqual({ viewBox: '0 0 300 100' })
  })
})
