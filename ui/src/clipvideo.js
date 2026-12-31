// The MP4 of an assembly clip, made by the browser itself: WebCodecs encodes the
// frames ClipView.jsx paints and the reader's music, mediabunny puts them in the
// file.

import {
  AudioBufferSource, BufferTarget, canEncodeVideo, CanvasSource, getFirstEncodableAudioCodec, Mp4OutputFormat, Output,
  Quality,
} from 'mediabunny';

// H.264 is what every player opens.
const CODEC = 'avc';

// AAC is what every player opens; Opus is all Firefox encodes.
const SOUND_CODECS = ['aac', 'opus'];
const CHANNELS = 2;
const RATE = 48000;

const encoding = () => ({ codec: CODEC, quality: new Quality('high') });
const soundCodec = () => getFirstEncodableAudioCodec(SOUND_CODECS,
  { numberOfChannels: CHANNELS, sampleRate: RATE, quality: new Quality('high') });

/** Whether this browser can make the file at `size`: WebCodecs is there on https
 *  and on localhost alone, and a browser may have no H.264 encoder. */
export const canMakeVideo = ([width, height]) => canEncodeVideo(CODEC, { width, height, quality: encoding().quality });

/** Whether the file can carry sound: a browser may have no audio encoder. */
export const canMakeSound = async () => await soundCodec() !== null;

/** The first `seconds` of `music`, an AudioBuffer of any rate and any channels, as
 *  the encoder takes it; silence past its end. */
function trimmed(music, seconds) {
  const offline = new OfflineAudioContext(CHANNELS, Math.ceil(seconds * RATE), RATE);
  const source = offline.createBufferSource();
  source.buffer = music;
  source.connect(offline.destination);
  source.start();
  return offline.startRendering();
}

/** The page's turn between two frames. A timer of a tab in the background fires
 *  once a second, a message at once. */
const pageTurn = () => new Promise((resolve) => {
  const { port1, port2 } = new MessageChannel();
  port1.onmessage = () => {
    port1.close();
    resolve();
  };
  port2.postMessage(0);
});

/**
 * The video as a blob, or null once `paint` says to stop.
 *
 * `music` is the AudioBuffer it plays to, or null. `paint(frame)` draws frame
 * `frame` of `count` over the whole of `canvas` and answers whether to go on.
 */
export async function makeVideo(canvas, fps, count, music, paint) {
  const output = new Output({ format: new Mp4OutputFormat(), target: new BufferTarget() });
  const source = new CanvasSource(canvas, encoding());
  output.addVideoTrack(source, { frameRate: fps });
  const sound = music && new AudioBufferSource({ codec: await soundCodec(), quality: new Quality('high') });
  if (sound) output.addAudioTrack(sound);
  await output.start();
  try {
    if (sound) await sound.add(await trimmed(music, count / fps));
    for (let frame = 0; frame < count; frame += 1) {
      await pageTurn();
      if (!paint(frame)) return null;
      await source.add(frame / fps, 1 / fps);
    }
    await output.finalize();
  } finally {
    if (output.state !== 'finalized') await output.cancel();
  }
  return new Blob([output.target.buffer], { type: 'video/mp4' });
}
