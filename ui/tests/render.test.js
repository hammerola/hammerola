// The Render button and its picture of the model: what of the viewer is handed
// to the tracer (`drawnModel`), when the button is in service and what takes the
// picture away again (chromeview.js, HammerolaViewer.jsx), and the layer the
// picture stands in (RenderPicture.jsx). The tracer needs a GPU and is doubled.

import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'

const { renderPicture } = vi.hoisted(() => ({ renderPicture: vi.fn() }))
vi.mock('../src/render/render.js', () => ({ renderPicture }))

import * as THREE from '../../static/_v/three.module.js'
import HammerolaViewer from '../src/HammerolaViewer.jsx'
import { RenderPicture } from '../src/RenderPicture.jsx'
import { css } from '../src/style.jsx'
import { drawnModel } from '../src/viewport/drawn.js'
import { makeComponent } from './component.js'
import { collect } from './eltree.js'

describe('what the picture is made of', () => {
  /** A part as the library holds it: its colour under `originalColor`, and on
   *  the face the tint of whatever is selected or hovered. */
  const part = (color, over = {}, face = {}) => {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]), 3))
    geometry.setAttribute('normal', new THREE.BufferAttribute(new Float32Array([0, 0, 1, 0, 0, 1, 0, 0, 1]), 3))
    geometry.setIndex([0, 1, 2])
    const front = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: '#53a0e3', ...face }))
    return { front, originalColor: new THREE.Color(color), surface: null,
      alpha: 1, opacity: 0.25, transparent: false, ...over }
  }
  const drawn = (groups) => {
    const canvas = document.createElement('canvas')
    canvas.getBoundingClientRect = () => ({ left: 6, top: 57, right: 806, bottom: 657 })
    const cam = new THREE.OrthographicCamera(-4, 4, 3, -3, 0.1, 100)
    return drawnModel({ nestedGroup: { groups }, cam, canvas }, { left: 0, top: 51, right: 810, bottom: 663 })
  }

  it('is every part on screen, in its own colour and where it stands', () => {
    const gone = part('#ff0000')
    gone.front.visible = false
    const moved = part('#c9a227')
    moved.front.position.set(10, 20, 30)
    const model = drawn({
      '/m': new THREE.Group(), '/m/moved': moved, '/m/gone': gone,
      '/m/off': part('#ff0000', {}, { visible: false }), '/m/ghost': part('#2e2e30', { transparent: true }),
    })
    expect(model.parts.map((one) => [one.surface.color, one.opacity, one.matrix.slice(12, 15)]))
      .toEqual([['#c9a227', 1, [10, 20, 30]], ['#2e2e30', 0.25, [0, 0, 0]]])
    expect(model.inset).toEqual({ left: 6, top: 6, right: 4, bottom: 6 })
    // the tracer sorts the triangles it is given, and the page still draws by its own
    model.parts[0].index.reverse()
    expect([...moved.front.geometry.getIndex().array]).toEqual([0, 1, 2])
  })

  it('takes a part with a surface by the surface, over the part\'s own colour', () => {
    const glass = { color: '#cce8f2', metalness: 0, roughness: 0, transmission: 0.9, ior: 1.52 }
    const plain = { metalness: 1, roughness: 0.35 }
    const { parts } = drawn({ '/m/pane': part('#c9a227', { surface: glass }), '/m/bar': part('#c9a227', { surface: plain }) })
    expect(parts.map((one) => one.surface)).toEqual([glass, { ...plain, color: '#c9a227' }])
  })

  it('takes the picture on a part as the browser\'s own image, with the UVs it is laid by', () => {
    const label = part('#ffffff', {}, { map: new THREE.Texture(new Image()) })
    label.front.geometry.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 0, 1, 0, 0, 1]), 2))
    const { parts } = drawn({ '/m/label': label, '/m/case': part('#c9a227') })
    expect(parts.map((one) => one.picture)).toEqual([label.front.material.map.image, undefined])
    expect([...parts[0].uv]).toEqual([0, 0, 1, 0, 0, 1])
    // nothing of the page's three crosses: every value is plain, or the browser's
    expect(Object.values(parts[0]).filter((value) => value.isTexture || value.isBufferAttribute)).toEqual([])
  })
})

describe('the Render button', () => {
  const DOC = { id: 'notes.md', name: 'notes.md', type: 'markdown', file: 'notes.md', bytes: 9 }
  const META = {
    project: 'fixture', commit: 'abc1234', built: '', parts: {}, documents: [DOC],
    views: [{ id: 'v0', name: 'assembled', file: 'v0.json', parts: [], gzip: 1000 },
            { id: 'v1', name: 'print', file: 'v1.json', parts: [], gzip: 1000 }],
  }
  /** The page, updated after every write of its state as React would do it. */
  const page = (state = {}) => makeComponent(HammerolaViewer, {
    sync: vi.fn(),
    setState: (c) => (patch, done) => {
      const before = c.state
      c.state = { ...before, ...patch }
      c.componentDidUpdate(c.props, before)
      if (done) done()
    },
    state: { meta: META, view: 'v0', picture: false, ...state },
  })
  const button = (c) => {
    const [found] = collect(c.render(), (el) => (
      [].concat(el.props.children).some((child) => child && child.props && child.props.children === 'Render')
        ? el : undefined))
    return { press: found.props.onClick, title: found.props.title,
      off: found.props.style.pointerEvents === 'none' || !found.props.onClick }
  }

  beforeEach(() => { Object.defineProperty(navigator, 'gpu', { configurable: true, value: {} }) })
  afterEach(() => { delete navigator.gpu })

  it('is in service over the model, and says what keeps it out of service', () => {
    const ready = button(page())
    expect([ready.off, ready.title]).toEqual([false, 'a photorealistic picture from this angle'])
    for (const section of [{ secOn: true }, { held: true }]) {
      const cut = button(page(section))
      expect([cut.off, cut.title]).toEqual([true, 'turn the section off to render'])
    }
    expect(button(page({ doc: DOC.id })).off).toBe(true)
    expect(button(page({ meta: { ...META, views: [] }, view: null })).off).toBe(true)
    delete navigator.gpu
    const old = button(page())
    expect([old.off, old.title]).toEqual([true, 'needs a browser with WebGPU'])
  })

  it('puts the picture over the model with the other tools out of service, and takes it away on a second press', () => {
    const c = page({ tool: 'measure' })
    const pictures = () => collect(c.render(), (el) => (el.type === RenderPicture ? el : undefined)).length
    button(c).press()
    expect([c.state.tool, pictures()]).toEqual([null, 1])
    const v = c.computed()
    expect(['measureBtnStyle', 'commentBtnStyle', 'proposalBtnStyle', 'fitBtnStyle', 'frameBtnStyle', 'settingsBtnStyle']
      .map((key) => css(v[key]).pointerEvents)).toEqual(Array(6).fill('none'))
    button(c).press()
    expect(pictures()).toBe(0)
  })

  it('loses the picture to a document, another view, a section, a part hidden or a tool, not to a row picked', () => {
    for (const change of [{ doc: DOC.id }, { view: 'v1' }, { secOn: true }, { hidden: ['/m/lid'] }, { tool: 'cut' }]) {
      const c = page({ picture: true })
      c.setState({ sel: '/m/lid' })
      expect(c.state.picture).toBe(true)
      c.setState(change)
      expect([change, c.state.picture]).toEqual([change, false])
    }
  })

  it('closes the picture on Escape, after what is open over it: a window, the header\'s menu, its own', () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const c = page({ picture: true, viewsOpen: true })
    const props = c.props
    Object.assign(c, { load: vi.fn(async () => {}), loadFeed: vi.fn(), loadProposal: vi.fn() })
    c.componentDidMount()
    onTestFinished(() => { c.componentWillUnmount(); vi.restoreAllMocks() })
    const escape = () => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
    escape()
    expect([c.state.viewsOpen, c.state.picture]).toEqual([false, true])
    // a window of BuildPage.jsx, which hears the key after the page does
    c.props = { ...props, windowOpen: true }
    escape()
    expect(c.state.picture).toBe(true)
    c.props = props
    // the header, which hears it before (Header.jsx)
    window.addEventListener('keydown', (event) => event.preventDefault(), { capture: true, once: true })
    escape()
    expect(c.state.picture).toBe(true)
    escape()
    expect(c.state.picture).toBe(false)
  })
})

describe('the picture over the model', () => {
  /** The layer on a page, its tracer's `picture` and what it told the page. */
  const mounted = async () => {
    const { act, createElement } = await import('react')
    const { createRoot } = await import('react-dom/client')
    globalThis.IS_REACT_ACT_ENVIRONMENT = true
    const picture = { canvas: document.createElement('canvas'), save: vi.fn(() => 'png'), close: vi.fn() }
    let tell = null
    renderPicture.mockReset().mockImplementation((model, hooks) => { tell = hooks; return picture })
    const props = { model: () => ({ inset: { left: 6 } }), onSave: vi.fn(), onClose: vi.fn(), onFail: vi.fn() }
    const layer = document.body.appendChild(document.createElement('div'))
    const root = createRoot(layer)
    const unmount = () => act(() => root.unmount())
    onTestFinished(() => {
      unmount()
      layer.remove()
      delete globalThis.IS_REACT_ACT_ENVIRONMENT
    })
    act(() => root.render(createElement(RenderPicture, props)))
    const started = () => act(() => vi.waitFor(() => expect(renderPicture).toHaveBeenCalled()))
    const press = (word) => act(() => [...layer.querySelectorAll('div')]
      .find((el) => !el.children.length && el.textContent === word).click())
    return { layer, picture, props, started, press, unmount, tell: (key, value) => act(() => tell[key](value)) }
  }

  it('lets the model show until there is a picture, saves it at any moment and drops the percent when it is done', async () => {
    const { layer, picture, props, started, press, tell } = await mounted()
    await started()
    const seen = () => [layer.textContent, getComputedStyle(picture.canvas.parentElement).visibility]
    expect(seen()).toEqual(['0%SaveClose', 'hidden'])
    press('Save')
    expect(props.onSave).not.toHaveBeenCalled()
    tell('onProgress', 37)
    expect(seen()).toEqual(['37%SaveClose', 'visible'])
    press('Save')
    expect(props.onSave.mock.calls).toEqual([['png']])
    tell('onProgress', 100)
    expect(seen()).toEqual(['SaveClose', 'visible'])
  })

  it('ends the render when it is taken off the page, and starts none where that came first', async () => {
    const one = await mounted()
    await one.started()
    one.unmount()
    expect(one.picture.close).toHaveBeenCalledTimes(1)
    const other = await mounted()
    other.unmount()
    await new Promise((done) => { setTimeout(done, 0) })
    expect(renderPicture).not.toHaveBeenCalled()
  })

  it('tells the page of a failure', async () => {
    const { props, started, tell } = await mounted()
    await started()
    const lost = new Error('the GPU was lost')
    tell('onError', lost)
    expect(props.onFail.mock.calls).toEqual([[lost]])
  })
})
