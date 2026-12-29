// @vitest-environment node
//
// What a `.clip` file means to the page (ui/src/clip.js), against what it means
// to the script that renders it: fixtures/clip-cases.json is written from
// skills/hammerola/scripts/clip.py (fixtures/make_clip_cases.py), and
// tests/test_clip_cases.py holds the script to the same file.

import { describe, expect, it } from 'vitest'

import {
  camera, checkAgainst, extent, FIELD_OF_VIEW, frameAt, frameCount, inkOver, LABEL_FONT, LABEL_LINE, labels, placements,
  readClip, readScene, shotAt, standing, timesOf, viewOfClip,
} from '../src/clip.js'
import cases from './fixtures/clip-cases.json'

/** Millimetres and pixels: a thousandth of a millionth of the model, which is
 *  some 100 mm. */
const TOLERANCE = 1e-7

const scene = readScene(cases.view)
const read = (doc) => readClip(JSON.stringify(doc))

function same(value, expected, where) {
  if (typeof expected === 'number') {
    expect(Math.abs(value - expected), `${where}: ${value} is not ${expected}`).toBeLessThanOrEqual(TOLERANCE)
  } else if (Array.isArray(expected)) {
    expect(value, where).toHaveLength(expected.length)
    expected.forEach((one, i) => same(value[i], one, `${where}[${i}]`))
  } else if (expected && typeof expected === 'object') {
    for (const key of Object.keys(expected)) same(value[key], expected[key], `${where}.${key}`)
  } else {
    expect(value, where).toBe(expected)
  }
}

it('draws through the lens, in the sizes and in the ink of the video', () => {
  expect({ FIELD_OF_VIEW, LABEL_LINE, LABEL_FONT }).toEqual(cases.drawing)
  for (const [tag, ink] of Object.entries(cases.ink)) expect(inkOver(tag), tag).toBe(ink)
})

describe.each(cases.clips.map((one, i) => [i + 1, one]))('clip %i of the cases', (_, { clip: doc, frames, extents, moments }) => {
  const clip = read(doc)
  checkAgainst(clip, scene)

  it('has the frames of the video in every shot', () => {
    expect(clip.shots.map((shot) => frameCount(shot, clip.fps))).toEqual(frames)
  })

  it('goes round all a shot shows with the box of the video', () => {
    same(clip.shots.map((shot) => extent(scene, shot, clip.fps)), extents, 'extents')
  })

  it.each(moments.map((moment) => [moment.at, moment]))('at %d s', (at, moment) => {
    const [shot, t] = shotAt(clip, at)
    expect(clip.shots.indexOf(shot)).toBe(moment.shot)
    same(t, moment.t, 't')
    const stands = placements(scene, shot, t)
    same(Object.fromEntries(scene.leaves.map(({ path }, i) => [path, stands[i]])), moment.placements, 'placements')
    expect(scene.leaves).toHaveLength(Object.keys(moment.placements).length)
    same(camera(scene, shot, t, clip.size), moment.camera, 'camera')
    same(labels(scene, shot, t, clip.size), moment.labels, 'labels')
  })
})

it.each(cases.refused.map(({ clip, message }) => [message, clip]))('refuses with: %s', (message, doc) => {
  expect(() => checkAgainst(read(doc), scene)).toThrow(new Error(message))
})

it('refuses what is not JSON at all', () => {
  expect(() => readClip('{"shots": [}')).toThrow(/^the file is not valid JSON: ./)
})

it('takes the view the clip names, and refuses one the build lacks', () => {
  const clip = read({ ...cases.clips[0].clip, view: 'assembly' })
  const views = [{ id: 'print' }, { id: 'assembled' }]
  expect(() => viewOfClip(clip, views)).toThrow("'assembly' is no view of this build; near it: 'assembled'")
  expect(() => viewOfClip(clip, [])).toThrow("'assembly' is no view of this build; near it: it has none")
  expect(viewOfClip(read(cases.clips[0].clip), views)).toBe(views[1])
})

it('leaves a node nothing moves on the very numbers of its document', () => {
  // The viewer draws the parts it finds where they were in one batch, and any
  // other number, however near, takes a part out of it.
  const clip = read(cases.clips[0].clip)
  const { own } = standing(scene, clip.shots[1], 1)
  const moved = own.flatMap((place, i) => (place === scene.nodes[i].loc ? [] : [i]))
  expect(moved.map((i) => [...scene.paths].find(([, index]) => index === i)[0]))
    .toEqual(['arm', 'arm/door', 'arm/door/latch'])
})

it('plays the frames of the video, each held until the next one', () => {
  const clip = read(cases.clips[1].clip)
  expect(timesOf(clip)).toEqual([0, 2.5])
  const at = (seconds) => frameAt(clip, seconds)[1] * clip.fps
  expect([0, 0.019, 0.021, 1].map(at)).toEqual([0, 0, 1, 25])
  // 62 frames of 25 a second in 2.5 s: the last one is before the end of the shot.
  expect(at(2.5)).toBe(61)
})
