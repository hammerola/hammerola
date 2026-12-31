// An assembly clip (`clip` in render.DOCUMENT_TYPES), played on the model of the
// view it names: the draft of the video that `clip.py` of the skill renders from
// the same file in Blender. Same parts in the same places, same camera, same
// labels; none of the video's light, blur or depth of field.
//
// WHAT THE FILE MEANS is clip.js, where it is tested. This component fetches the
// file, stands the model in an `<hmr-viewport>` of its own as the file says
// (`setPose` in viewport/pose.js) and draws the labels over it. What clip.js
// refuses, the file itself or a part, a joint or a view this build lacks, stands
// as text in place of the picture.
//
// WHAT IS ON SCREEN is always a frame of the video (`frameAt`): the moment under
// the slider held at `fps` frames a second, so that a label or a part stands here
// where the video has it. Playing follows the clock: a frame the GPU has no time
// for is not drawn, and the clip does not get longer.
//
// THE LABELS are drawn here, on a canvas over the model at the screen's own
// pixels, by the rules of `draw_label` in clip.py: the rectangle's line and the
// letters are shares of the frame's width (`LABEL_LINE`, `LABEL_FONT`), so a
// small frame on the page and the full size look alike.
//
// Props:
//   doc, url    the document and where its file is served from
//   base, views the build's directory and its views, none of a build of
//               documents alone
//   onTools     told `{ frame }` once the model stands: the frame on screen at the
//               clip's own size, labels included; `frame(draft)`, the draft of a
//               comment on this clip given, is the frame of the draft's moment
//               with its point marked. No `fit`: the camera is the clip's
//               (DocumentView.jsx)
//   onReady     told once the clip is on screen or is refused (DocumentView.jsx)
//   windowOpen  a window of the page is open over this one, and the keys are its
//   comment     the page's comments (`docComment`, comments.jsx), where it has
//               them
//
// A COMMENT HERE is a point in a frame: its `moment` (`at`, seconds of the clip;
// `shot`, from 1; `t`, seconds within the shot; all of the frame drawn), the
// point as `area` `[x, y, 0, 0]` in the pixels of the clip's size, y down, and
// the tree path of the `part` under it, none on the background. With the Comment
// tool armed the clip is paused and a click on the picture takes one. Each
// comment on this file is a dot on the time strip, and a ring in the picture
// while paused on its very frame; one whose moment is past the clip's end has
// neither and is told lost (`onLost`).
//
// THE VIDEO the strip's button saves is the clip as it plays here, every frame
// of it at the clip's own size, as an MP4 the browser encodes (clipvideo.js). A
// browser that cannot encode one has no button.
//
// THE MUSIC is a file of the reader's own, read by the browser and sent nowhere:
// it plays with the clip from its first second, goes into the video, and is gone
// with the page. Its button is there where the video can carry sound.

import React from 'react';

import {
  camera, checkAgainst, extent, FIELD_OF_VIEW, frameAt, frameCount, inkOver, LABEL_FONT, LABEL_LINE, labels, readClip,
  readScene, rounded, standing, timesOf, viewOfClip,
} from './clip.js';
import { ERROR, MODEL, PROGRESS, UP_EVENTS, VIEWPORT_TAG } from './events.js';
import { DRAFT_MARK } from './KicadView.jsx';
import { fetchBody, loadBar } from './loadbar.jsx';
import { OFF } from './panelstyle.js';
import { css, MONO } from './style.jsx';
import { typingTarget } from './viewport/holdkey.js';
import { saveBlob } from './viewlist.jsx';

/** The slider's thumb, as wide as browsers draw it: the middle of it stands half
 *  of this inside either end of the track, and the marks with it. */
const THUMB_PX = 16;
/** A comment's ring in the picture, its border and the dot at its point, and its
 *  dot on the time strip. */
const RING_PX = 24;
const RING_LINE_PX = 2;
const POINT_PX = 4;
const DOT_PX = 10;

// The strip is a panel along the bottom, as wide as the area whatever the frame's
// shape, and the frame as large as what is left over it holds.
const SHELL = 'position:relative;height:100%;overflow:hidden;display:flex;flex-direction:column;'
  + 'container:hmr-clip/inline-size';
const STAGE = 'flex:1;min-height:0;display:flex;align-items:center;justify-content:center;container-type:size';
const frameWidth = ([width, height]) => `min(100cqw,100cqh*${width / height})`;
// `--studio-bg` is what the viewport paints Studio's canvas with.
const frameBox = ({ size, background }) => `position:relative;flex:none;overflow:hidden;width:${frameWidth(size)};`
  + `aspect-ratio:${size[0]}/${size[1]};background:${background};--studio-bg:${background}`;
const FILL = 'position:absolute;inset:0;width:100%;height:100%';
// While a video is made the model is drawn at the clip's own pixels, which is what
// makes a frame of it cheap (`paintPose` in viewport/pose.js), and shrunk into the
// frame, `across` CSS pixels wide. At one pixel ratio on every display, so that the
// video is the same: at 2, as both sides of a clip are even, and the shadows take
// a quarter of the work they do at 1 (viewer/src/rendering/studio-shadow.ts).
const VIDEO_DENSITY = 2;
const drawnInFull = ([width, height], across) => 'position:absolute;left:0;top:0;transform-origin:0 0;'
  + `width:${width / VIDEO_DENSITY}px;height:${height / VIDEO_DENSITY}px;`
  + `transform:scale(${(across * VIDEO_DENSITY) / width})`;
const OVER = 'position:absolute;left:0;top:0;pointer-events:none';
const NOTE = `padding:24px 28px;font:400 12.5px ${MONO};color:var(--text-muted);user-select:text`;
const STRIP = 'flex:none;display:flex;flex-wrap:wrap;align-items:center;column-gap:10px;margin:8px 12px 0;'
  + 'padding:0 12px 0 4px;color:var(--text-soft);background:var(--card-bg);border:1px solid var(--line);'
  + 'border-radius:9px';
const PLAY = 'flex:none;display:flex;padding:8px;cursor:pointer';
// The track has room over the slider for the comments' dots. On a phone it takes
// the strip's first line whole, and the buttons the second.
const TRACK_CLASS = 'hmr-clip-track';
const STRIP_CSS = `.${TRACK_CLASS}{position:relative;flex:1 1 0;min-width:0;display:flex;align-items:center;`
  + `padding:${DOT_PX + 2}px 0}`
  + `@container hmr-clip (max-width:600px){.${TRACK_CLASS}{order:-1;flex-basis:100%;margin-left:8px;`
  + 'padding-bottom:0}}';
const SLIDER = 'width:100%;margin:0;accent-color:var(--accent)';
const along = (share) => `left:calc(${THUMB_PX / 2}px + (100% - ${THUMB_PX}px)*${share})`;
const mark = (share) => `position:absolute;top:${DOT_PX + 2}px;height:${THUMB_PX}px;width:1px;`
  + 'background:var(--text-muted);pointer-events:none;'
  + along(share);
// Above the slider's track, clear of its thumb.
const dot = (share, active) => `position:absolute;top:1px;${along(share)};transform:translateX(-50%);`
  + `width:${DOT_PX}px;height:${DOT_PX}px;border-radius:50%;cursor:pointer;`
  + `background:var(${active ? '--accent-strong' : '--accent'})`;
// Over the rings too: a click with the tool armed takes a place beside one.
const PLACING = 'position:absolute;inset:0;cursor:crosshair';
// A point of the picture, whatever size it is shown at. The ring and the dot are
// outlined in `--card-bg`, so they read on any picture.
const centred = ([x, y], [width, height], across) => `position:absolute;left:${(100 * x) / width}%;`
  + `top:${(100 * y) / height}%;width:${across}px;height:${across}px;transform:translate(-50%,-50%);`
  + 'box-sizing:border-box;border-radius:50%';
const ring = (at, size, active) => `${centred(at, size, RING_PX)};cursor:pointer;`
  + `border:${RING_LINE_PX}px solid var(${active ? '--accent-strong' : '--accent'});`
  + 'box-shadow:0 0 0 1px var(--card-bg),inset 0 0 0 1px var(--card-bg)';
const point = (at, size, active) => `${centred(at, size, POINT_PX)};pointer-events:none;`
  + `background:var(${active ? '--accent-strong' : '--accent'});box-shadow:0 0 0 1px var(--card-bg)`;
const time = (characters) => `flex:none;width:${characters}ch;text-align:right;white-space:nowrap;`
  + `font:400 11.5px ${MONO}`;

const BUTTONS = 'display:flex;gap:14px;margin-left:auto;min-width:0';
const BUTTON = `flex:none;display:flex;align-items:center;gap:5px;padding:8px 0;cursor:pointer;font:400 11.5px ${MONO}`;
// As wide with the per cent as with the word: the slider beside it stays put.
const SAVE = `${BUTTON};width:58px`;
// A long name is cut before the buttons need a line of their own on a phone.
const MUSIC = `${BUTTON};max-width:min(180px,100cqw - 260px)`;
const CUT_SHORT = 'min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';

const icon = (path) => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" style={css('flex:none')}><path d={path} /></svg>
);
const PLAY_ICON = icon('M4 2l10 6-10 6z');
const PAUSE_ICON = icon('M3.5 2h3v12h-3zM9.5 2h3v12h-3z');
const SAVE_ICON = icon('M7 1.5h2v6.2l2.6-2.6L13 6.5l-5 5-5-5 1.4-1.4L7 7.7zM2 13h12v1.5H2z');
const MUSIC_ICON = icon('M6 2.5L14 1v9.6a2.4 2.1 0 1 1-1.5-1.95V4.6L7.5 5.55v6.85A2.4 2.1 0 1 1 6 10.45z');
const STOP_ICON = icon('M4.4 3L8 6.6 11.6 3 13 4.4 9.4 8l3.6 3.6-1.4 1.4L8 9.4 4.4 13 3 11.6 6.6 8 3 4.4z');

// The face Blender draws the labels in, then the ones other systems have in its
// place; Menlo is the same face under another name, letter for letter as wide.
const LETTERS = '"DejaVu Sans Mono",Menlo,Consolas,"Liberation Mono",monospace';

/** Draw the labels over the whole of `context`'s canvas, `shown` being where they
 *  are at its size: a thin rectangle, and on its top left corner a filled tag with
 *  the text, inside the frame where the rectangle leaves it. On whole pixels, so
 *  that both stay sharp. */
function drawLabels(context, shown) {
  const { width } = context.canvas;
  const line = Math.max(1, rounded(width * LABEL_LINE));
  const letters = Math.max(8, rounded(width * LABEL_FONT));
  const space = rounded(letters * 0.4);
  const tall = rounded(letters * 1.25);
  context.font = `${letters}px ${LETTERS}`;
  for (const { text, color, box } of shown) {
    const [left, top, right, bottom] = box.map(rounded);
    context.fillStyle = color;
    context.fillRect(left, top, right - left, line);
    context.fillRect(left, bottom - line, right - left, line);
    context.fillRect(left, top, line, bottom - top);
    context.fillRect(right - line, top, line, bottom - top);
    const wide = Math.ceil(context.measureText(text).width) + 2 * space;
    const x = Math.max(0, Math.min(left, width - wide));
    const y = Math.max(0, top - tall);
    context.fillRect(x, y, wide, tall);
    context.fillStyle = inkOver(color);
    context.fillText(text, x + space, y + tall - rounded(letters * 0.28));
  }
}

/** Draw a comment's ring and dot round `[x, y]` of `context`'s canvas, as the
 *  page shows them over a picture `scale` canvas pixels to the CSS one. */
function drawMark(context, [x, y], scale, accent, outline) {
  const circle = (radius) => {
    context.beginPath();
    context.arc(x, y, radius * scale, 0, 2 * Math.PI);
  };
  const stroke = (radius, width, color) => {
    circle(radius);
    context.lineWidth = width * scale;
    context.strokeStyle = color;
    context.stroke();
  };
  // A stroke is centred on its line, and the ring's border lies inside its size.
  const middle = (RING_PX - RING_LINE_PX) / 2;
  stroke(middle, RING_LINE_PX + 2, outline);
  stroke(middle, RING_LINE_PX, accent);
  stroke((POINT_PX + 1) / 2, 1, outline);
  circle(POINT_PX / 2);
  context.fillStyle = accent;
  context.fill();
}

export default class ClipView extends React.Component {
  constructor(props) {
    super(props);
    // `clip`: the file, read, once its view is found; `load`: what the viewport
    // has told of the model's file, null once the model stands; `at`: the
    // moment under the slider, in seconds of the clip; `savable`: this browser
    // can make a video, `sounding`: with sound; `saving`: the share of the video
    // made, null without one; `music`: `{ name, buffer }`, the file's name and
    // its sound, undefined while it is read and null where the browser cannot.
    this.state = {
      clip: null, error: '', load: null, ready: false, at: 0, playing: false, savable: false, sounding: false,
      saving: null, music: null,
    };
    this.shell = React.createRef();
    this.host = React.createRef();
    this.sheet = React.createRef();
    this.picker = React.createRef();
    // The model as clip.js reads it, once it stands, the nodes any shot moves,
    // and the height of the ground in each shot: under the lowest point of it.
    this.scene = null;
    this.moving = [];
    this.grounds = null;
    // The moment under the slider, ahead of `state.at` by a render of React's;
    // the frame drawn for it, `[shot, t]`, null when it has to be drawn again.
    this.at = 0;
    this.drawn = null;
    // Playing: when it started, less where in the clip; null when paused.
    this.started = null;
    // Whether the video being made is to go on: Stop clears it. That one is being
    // made at all is `state.saving`.
    this.making = false;
    // What the music plays through, and the node playing it, null in silence.
    this.audio = null;
    this.tune = null;
    // The page's focus last put on screen, and the ids last told lost.
    this.focused = null;
    this.lost = undefined;
    this.asked = 0;
    this.onKey = (event) => this.key(event);
    this.onFrame = () => this.frameCame();
    this.togglePlay = () => this.play(!this.state.playing);
    this.toggleSave = () => {
      if (this.state.saving === null) this.save();
      else this.making = false;
    };
    this.toggleMusic = () => {
      if (!this.state.music) {
        this.picker.current.click();
        return;
      }
      this.hush();
      this.setState({ music: null });
    };
    this.onPicked = (event) => {
      const [file] = event.target.files;
      // Or the same file picked again would be no change.
      event.target.value = '';
      if (file) this.loadMusic(file);
    };
    this.onSlider = (event) => this.seek(Number(event.target.value));
    // The viewport's events stop here: the page listens for its own on the window.
    this.heard = (event) => {
      event.stopPropagation();
      if (event.type === PROGRESS) this.setState({ load: event.detail });
      if (event.type === ERROR) this.refuse(`${this.props.doc.file}: the model did not load: ${event.detail.message}`);
      if (event.type === MODEL) this.modelStands();
    };
  }

  componentDidMount() {
    for (const name of UP_EVENTS) this.shell.current.addEventListener(name, this.heard);
    // In the capture phase: the model under the document may still have the focus,
    // and its viewer keeps Space from the window (viewport/holdkey.js).
    window.addEventListener('keydown', this.onKey, true);
    // The labels are drawn at the frame's size on screen, so again at each new
    // one; the viewport follows its own.
    this.observer = new ResizeObserver(() => this.letter());
    this.observer.observe(this.shell.current);
    this.load();
  }

  componentDidUpdate(prev, before) {
    this.comments(prev);
    if (before.clip || !this.state.clip) return;
    const { base, views } = this.props;
    // Without the view's beds, which the video does not show either.
    const { id, file, bytes, glb, glb_bytes } = viewOfClip(this.state.clip, views);
    this.host.current.setState({
      base, views: [{ id, file, bytes, glb, glb_bytes }], view: id, studio: true, perspective: true,
    });
  }

  componentWillUnmount() {
    this.gone = true;
    cancelAnimationFrame(this.asked);
    this.observer.disconnect();
    if (this.audio) this.audio.close();
    window.removeEventListener('keydown', this.onKey, true);
  }

  async load() {
    const { doc, url, views } = this.props;
    let text;
    try {
      text = await fetchBody(url, () => {}, true);
    } catch (error) {
      this.refuse(`${doc.file} did not load: ${error.message}`);
      return;
    }
    if (this.gone) return;
    try {
      const clip = readClip(text);
      viewOfClip(clip, views || []);
      this.setState({ clip });
    } catch (error) {
      this.refuse(`${doc.file}: ${error.message}`);
    }
  }

  /** `error` in place of the picture, for good: the viewport goes with it. */
  refuse(error) {
    if (this.gone) return;
    this.setState({ error, clip: null });
    this.props.onReady();
  }

  /** The viewport has drawn the clip's view: the first frame over it, in the same
   *  task, so the model is never seen from the viewport's own angle. */
  async modelStands() {
    const { clip } = this.state;
    const scene = readScene(this.host.current.payload);
    try {
      checkAgainst(clip, scene);
    } catch (error) {
      this.refuse(`${this.props.doc.file}: ${error.message}`);
      return;
    }
    this.scene = scene;
    const moved = new Set(clip.shots.flatMap((shot) => shot.move.map(({ part }) => scene.paths.get(part))));
    const jointed = ({ joint }) => joint && clip.shots.some((shot) => shot.joints.has(joint.id));
    this.moving = scene.nodes.flatMap((node, index) => (moved.has(index) || jointed(node) ? [index] : []));
    this.grounds = new Map(clip.shots.map((shot) => [shot, extent(scene, shot, clip.fps)[0][2]]));
    this.draw();
    this.setState({ load: null, ready: true });
    this.props.onTools({ frame: (draft) => this.picture(draft) });
    this.props.onReady();
    this.video = await import('./clipvideo.js');
    const savable = await this.video.canMakeVideo(clip.size);
    const sounding = savable && await this.video.canMakeSound();
    if (!this.gone) this.setState({ savable, sounding });
  }

  /** The frame of the moment under the slider, drawn: the model and its labels. */
  draw() {
    const { clip } = this.state;
    const [shot, t] = frameAt(clip, this.at);
    const hosted = this.host.current;
    if (!this.drawn || this.drawn[0] !== shot) {
      hosted.setState({ hidden: shot.hide.map((part) => this.scene.nodes[this.scene.paths.get(part)].id) });
    }
    const { own } = standing(this.scene, shot, t);
    hosted.setPose({
      nodes: this.moving.map((index) => [this.scene.nodes[index].id, own[index]]),
      camera: camera(this.scene, shot, t, clip.size),
      fieldOfView: FIELD_OF_VIEW,
      ground: this.grounds.get(shot),
    });
    this.drawn = [shot, t];
    this.letter();
  }

  /** The labels of the frame drawn, on the canvas over it. */
  letter() {
    if (!this.drawn || !this.sheet.current) return;
    const canvas = this.sheet.current;
    const { clientWidth, clientHeight } = canvas.parentElement;
    const ratio = window.devicePixelRatio || 1;
    // Setting the width clears the canvas as well. Its size on the page is in
    // whole pixels, as the model's canvas is, or the browser would scale it.
    canvas.width = Math.round(clientWidth * ratio);
    canvas.height = Math.round(clientHeight * ratio);
    canvas.style.width = `${clientWidth}px`;
    canvas.style.height = `${clientHeight}px`;
    drawLabels(canvas.getContext('2d'), labels(this.scene, ...this.drawn, [canvas.width, canvas.height]));
  }

  /** The frame on screen as a PNG of the clip's own size. With `draft`, a
   *  comment's on this clip, the clip is paused on the draft's moment, which the
   *  reader may have left while writing, and its point is marked. */
  picture(draft) {
    if (draft) {
      this.seek(draft.moment.at);
      this.draw();
    }
    const { size } = this.state.clip;
    const context = this.sized();
    const { canvas } = context;
    this.paint(context);
    if (draft) {
      const style = getComputedStyle(this.shell.current);
      const ink = (name) => style.getPropertyValue(name).trim();
      const scale = size[0] / this.sheet.current.parentElement.clientWidth;
      drawMark(context, draft.area, scale, ink('--accent-strong'), ink('--card-bg'));
    }
    return new Promise((resolve) => { canvas.toBlob(resolve, 'image/png'); });
  }

  /** The context of a new canvas of the clip's own size. */
  sized() {
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = this.state.clip.size;
    return canvas.getContext('2d');
  }

  /** The frame drawn, over the whole of `context`'s canvas. */
  paint(context) {
    const { size, background } = this.state.clip;
    context.fillStyle = background;
    context.fillRect(0, 0, ...size);
    this.host.current.paintPose(context);
    drawLabels(context, labels(this.scene, ...this.drawn, size));
  }

  /** The whole clip as an MP4, handed to the reader; the picture and the slider
   *  go along. */
  async save() {
    const { shots, fps } = this.state.clip;
    const starts = timesOf(this.state.clip);
    const moments = shots.flatMap((shot, index) => (
      Array.from({ length: frameCount(shot, fps) }, (_, frame) => starts[index] + frame / fps)));
    const context = this.sized();
    this.play(false);
    this.making = true;
    this.setState({ saving: 0 });
    this.host.current.setState({ density: VIDEO_DENSITY });
    try {
      const { music } = this.state;
      const video = await this.video.makeVideo(context.canvas, fps, moments.length, music && music.buffer, (frame) => {
        if (this.gone || !this.making) return false;
        this.go(moments[frame]);
        this.draw();
        this.paint(context);
        this.setState({ saving: frame / moments.length });
        return true;
      });
      if (video) saveBlob(video, `${this.props.doc.file.split('/').at(-1).replace(/\.[^.]*$/, '')}.mp4`);
    } finally {
      if (!this.gone) {
        this.host.current.setState({ density: null });
        this.setState({ saving: null });
      }
    }
  }

  /** `file` as the clip's music, heard at once while the clip plays. */
  async loadMusic(file) {
    this.audio = this.audio || new AudioContext();
    const picked = { name: file.name, buffer: undefined };
    this.setState({ music: picked });
    const buffer = await file.arrayBuffer().then((bytes) => this.audio.decodeAudioData(bytes)).catch(() => null);
    // Removed meanwhile.
    if (this.gone || this.state.music !== picked) return;
    this.setState({ music: { ...picked, buffer } }, () => {
      if (this.started !== null) this.sound();
    });
  }

  /** The music on from the moment under the slider, to the clip's end at most. */
  sound() {
    this.hush();
    const { music } = this.state;
    if (!music || !music.buffer) return;
    this.audio.resume();
    this.tune = this.audio.createBufferSource();
    this.tune.buffer = music.buffer;
    this.tune.connect(this.audio.destination);
    this.tune.start(0, this.at, this.end() - this.at);
  }

  hush() {
    if (this.tune) this.tune.stop();
    this.tune = null;
  }

  /** The clip's length in seconds. */
  end() {
    return timesOf(this.state.clip).at(-1);
  }

  /** Play from where the slider stands, from the start on the last frame. */
  play(on) {
    if (on) {
      const { clip } = this.state;
      const [shot, t] = frameAt(clip, this.at);
      const [last, end] = frameAt(clip, this.end());
      if (shot === last && t === end) this.at = 0;
      this.started = performance.now() / 1000 - this.at;
      this.sound();
      this.ask();
    } else {
      this.started = null;
      this.hush();
    }
    this.setState({ playing: on });
  }

  /** Pause on the moment `at`. */
  seek(at) {
    this.play(false);
    this.go(at);
  }

  /** Stand on the moment `at`, drawn on the next animation frame. */
  go(at) {
    this.at = at;
    this.setState({ at });
    this.ask();
  }

  ask() {
    if (!this.asked) this.asked = requestAnimationFrame(this.onFrame);
  }

  /** An animation frame: the clock moved on, and the frame of its moment drawn if
   *  it is another one and the GPU is done with the last; else on the next. */
  frameCame() {
    this.asked = 0;
    if (this.started !== null) {
      this.at = Math.min(performance.now() / 1000 - this.started, this.end());
      this.setState({ at: this.at });
      if (this.at === this.end()) this.play(false);
      else this.ask();
    }
    const [shot, t] = frameAt(this.state.clip, this.at);
    if (this.drawn[0] === shot && this.drawn[1] === t) return;
    if (this.host.current.isDrawing()) this.ask();
    else this.draw();
  }

  /** The open comments and the draft on this file (`comment.marks`). */
  marks() {
    const { comment, doc } = this.props;
    return ((comment && comment.marks) || [])
      .filter((one) => one.doc === doc.file && one.moment && Array.isArray(one.area));
  }

  /** The player in line with `comment`, `prev` being the props before: paused
   *  as the tool is armed, a focus on this file not yet shown gone to, and the
   *  comments past the end told lost as that list changes. */
  comments(prev) {
    const { comment, doc } = this.props;
    if (!comment) return;
    if (comment.on && !(prev.comment && prev.comment.on) && this.state.playing) this.play(false);
    if (!this.state.ready) return;
    const end = this.end();
    const lost = this.marks().filter((one) => one.id !== DRAFT_MARK && one.moment.at > end).map((one) => one.id);
    const told = JSON.stringify(lost);
    if (told !== this.lost) {
      this.lost = told;
      comment.onLost(doc.file, lost);
    }
    const { focus } = comment;
    if (focus && focus !== this.focused && focus.doc === doc.file && focus.moment) {
      this.focused = focus;
      if (focus.moment.at <= end) this.seek(focus.moment.at);
      comment.onFocused();
    }
  }

  /** A click on the picture with the Comment tool armed: a pause while playing,
   *  else the place of a comment on the frame drawn, handed to the page. */
  place(event) {
    if (this.state.playing) {
      this.play(false);
      return;
    }
    const { clip } = this.state;
    const { doc, comment } = this.props;
    const rect = event.currentTarget.getBoundingClientRect();
    const [left, top] = [event.clientX - rect.left, event.clientY - rect.top];
    const pixel = (share, side) => Math.min(side - 1, Math.max(0, Math.floor(share * side)));
    const [shot, t] = this.drawn;
    const index = clip.shots.indexOf(shot);
    const at = timesOf(clip)[index] + t;
    const id = this.host.current.partAt(left, top);
    const found = id && [...this.scene.paths].find(([, node]) => this.scene.nodes[node].id === id);
    this.go(at);
    comment.onArea(doc, {
      frame: 'clip',
      moment: { at, shot: index + 1, t },
      area: [pixel(left / rect.width, clip.size[0]), pixel(top / rect.height, clip.size[1]), 0, 0],
      part: found ? found[0] : undefined,
    });
  }

  /** Space plays and pauses, unless it is typed into something, presses a button
   *  that has the focus or belongs to a window over the page. */
  key(event) {
    if (event.key !== ' ' || event.repeat || event.defaultPrevented || !this.state.ready || this.state.saving !== null
        || this.props.windowOpen
        || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || typingTarget()
        || document.activeElement instanceof HTMLButtonElement) return;
    event.preventDefault();
    event.stopPropagation();
    this.togglePlay();
  }

  render() {
    const { clip, error } = this.state;
    return (
      <div ref={this.shell} style={css(error ? 'height:100%' : SHELL)}>
        {error && <div style={css(NOTE)}>{error}</div>}
        {clip && this.player(this.state)}
      </div>
    );
  }

  player({ clip, load, ready, at, playing, savable, sounding, saving, music }) {
    const times = timesOf(clip);
    const end = times.at(-1);
    const total = end.toFixed(1);
    const { comment } = this.props;
    const marks = ready ? this.marks().filter((one) => one.moment.at <= end) : [];
    // The ones on the very frame shown, while it stands.
    const [shot, t] = frameAt(clip, at);
    const here = playing ? [] : marks.filter((one) => {
      const [its, when] = frameAt(clip, one.moment.at);
      return its === shot && when === t;
    });
    // Out of service while a video is made.
    const still = (style) => css(saving === null ? style : `${style};${OFF}`);
    return (
      <>
        <style>{STRIP_CSS}</style>
        <div style={css(STAGE)}>
          <div style={css(frameBox(clip))}>
            {React.createElement(VIEWPORT_TAG, {
              ref: this.host, posed: '',
              style: css(saving === null ? FILL
                : drawnInFull(clip.size, this.sheet.current.parentElement.clientWidth)),
            })}
            <canvas ref={this.sheet} style={css(OVER)} />
            {here.map((one) => (
              <React.Fragment key={one.id}>
                <div data-mark={one.id} onClick={() => comment.onMarker(one.id)}
                     style={css(ring(one.area, clip.size, one.active))} />
                <div style={css(point(one.area, clip.size, one.active))} />
              </React.Fragment>
            ))}
            {ready && saving === null && comment && comment.on && (
              <div data-placing="" onClick={(event) => this.place(event)} style={css(PLACING)} />
            )}
            {load && loadBar(load.received, load.total, load.done)}
          </div>
        </div>
        <div style={css(ready ? STRIP : `${STRIP};${OFF}`)}>
          <div onClick={this.togglePlay} title={playing ? 'Pause' : 'Play'} style={still(PLAY)}>
            {playing ? PAUSE_ICON : PLAY_ICON}
          </div>
          <div className={TRACK_CLASS}>
            <input type="range" min={0} max={end} step="any" value={at} onChange={this.onSlider}
                   disabled={!ready || saving !== null} aria-label="Time" style={css(SLIDER)} />
            {times.slice(1, -1).map((cut) => <div key={cut} style={css(mark(cut / end))} />)}
            {marks.map((one) => (
              <div key={one.id} data-dot={one.id} title={`${one.moment.at.toFixed(1)} s`}
                   onClick={() => {
                     this.seek(one.moment.at);
                     comment.onMarker(one.id);
                   }}
                   style={css(dot(one.moment.at / end, one.active))} />
            ))}
          </div>
          <div style={css(time(2 * total.length + 5))}>{`${at.toFixed(1)} / ${total} s`}</div>
          <div style={css(BUTTONS)}>
            {sounding && (
              <div onClick={this.toggleMusic} style={still(MUSIC)}
                   title={music ? `Remove the music, ${music.name}` : 'Add music, a file from this computer'}>
                {music ? STOP_ICON : MUSIC_ICON}
                {music && music.buffer === null
                  ? <span style={css(`${CUT_SHORT};color:var(--danger)`)}>Cannot read {music.name}</span>
                  : <span style={css(CUT_SHORT)}>{music ? music.name : 'Music'}</span>}
                <input ref={this.picker} type="file" accept="audio/*" onChange={this.onPicked}
                       onClick={(event) => event.stopPropagation()} style={css('display:none')} />
              </div>
            )}
            {savable && (
              <div onClick={this.toggleSave} style={css(music && music.buffer === undefined ? `${SAVE};${OFF}` : SAVE)}
                   title={saving === null ? `Download the video, MP4 ${clip.size.join('×')}` : 'Stop'}>
                {saving === null ? SAVE_ICON : STOP_ICON}
                {saving === null ? 'Video' : `${Math.floor(100 * saving)} %`}
              </div>
            )}
          </div>
        </div>
      </>
    );
  }
}
