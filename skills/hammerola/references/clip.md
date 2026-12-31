# A video of the model: parts flying in, an exploded view, labels

Read when the person wants a clip of the product: parts dropping onto a board,
a case closing, an exploded view coming together, a promo reel, «ролик»,
«видео сборки», «анимация». One file describes the clip: the build's page plays
it as a draft, and a script renders it in Blender from a published build: soft
studio light, shadows, depth of field, motion blur, thin label boxes over the
parts.

The description is a `.clip` file beside `model.py`, in JSON. Millimetres,
seconds from the start of the shot, degrees:

```json
{"view": "assembled", "size": [1080, 1920], "fps": 30, "background": "#dfe8ea",
 "music": "ref/clip.mp3",
 "shots": [
   {"seconds": 2.5,
    "camera": [{"at": 0, "look": "board/U1", "angle": [35, -40], "width": 40},
               {"at": 2.5, "look": [0, 0, 5], "angle": [20, 10], "width": 90}],
    "blur": 0.4,
    "joints": {"explode": [[0, 0], [2, 100]]},
    "move": [{"part": "board/U1", "keys": [[0.3, [0, 0, 12]], [1.1, [0, 0, 0]]]}],
    "hide": ["case"],
    "labels": [{"part": "board/U1", "text": "U1 CHG", "at": [0.2, 2.5],
                "color": "#4cff4c"}]}]}
```

* **The clip**: `view` is the id of a view (default `assembled`), `size` the
  picture in pixels, both even (default 1080×1920, a phone held upright),
  `fps` a whole number (default 30), `background` the colour of the seamless
  paper (default `#dfe8ea`), `shots` the shots in order, cut one to the next.
* **`music`** is a sound file of the project, by its path from `model.py`'s
  directory. It starts with the clip and is cut at the clip's end; none without
  the key. Finding the track, cutting it to the clip with a fade at its end and
  publishing it is your work, not the person's: take one free to use, write its
  author, licence and address in `ref/`, and save it as MP3, which every browser
  reads.
* **A part is named by its path in the view's tree**, the names from the top
  down joined by `/`, as the page's tree shows them: `board/U1`. A group's path
  means everything in it. The box of a part goes round what the shot shows of
  it.
* **Between two keys a value eases in and out**; before the first key and after
  the last it holds. So a value comes to rest at every key: a movement that
  must not pause has only its two ends.
* **`camera`**, one key at least. `look` is a part, whose box's centre is taken
  where the part is at the key's time, or a point `[x, y, z]` in the view's
  frame. The camera does not follow the part after that: to watch it land, look
  at the seat. `angle` is `[ELEV, AZIM]`, the camera of `hammerola snapshot
  --angle ELEV,AZIM`; `width` is how many millimetres the frame's width covers
  at the looked-at point. Between keys the camera goes the shortest way round,
  on the great circle, with a level horizon. Two keys opposite each other, or a
  way straight over the model, are refused: put a key on the side it goes round.
* **`blur`**, 0 (default) to 1, is how strongly what lies before and behind the
  looked-at point goes out of focus.
* **`joints`** moves the view's sliders, in their own units and within their
  limits: a hinge in degrees, a slide in millimetres, an explosion in per cent
  (`references/model-py.md`). A joint not named stands at 0.
* **`move`** adds an offset `[dx, dy, dz]` to a part or a group, in the view's
  frame. It adds to the joints and to the moves of the groups the part is in.
* **`hide`** takes parts out of the shot.
* **`labels`**: a thin rectangle round the part with `text` on a filled tag at
  its top left corner, always sharp and on top. `at` is `[from, to]` (default
  the whole shot), `color` the colour of both (default `#4cff4c`).

An unknown key, part or joint, keys out of order and a value outside a joint's
limits are refused by the shot and the entry, with the near names.

## Writing the shots

* **Give the parts their materials first.** A part with a `material` in
  `parts()` (`references/model-py.md`) is rendered as that material, grain
  included; one without is satin plastic of its own colour.
* **One thing happens in a shot**: a part lands, a cover closes, everything
  comes together. 1.5 to 3 seconds each.
* **A landing**: the camera looks at the seat as a point, the part starts above
  the frame and lands within a second, the label turns up as it lands — or a
  white label while it falls and a green one from the landing on.
* **Close up, small and blurred; far off, sharp**: `blur` 0.4–0.6 with a
  `width` of a few parts, 0.1 for the whole product.
* **An exploded stack is framed by its height.** At 1080×1920 the frame covers
  1.8 times its `width` upwards: a stack 90 mm tall wants a `width` of 60.
* **The floor is under the lowest point of the shot.** A product that should
  stand in its shadow has nothing below it in that shot, neither a moving part
  nor a forgotten one: hide it. A camera that goes below that point in any frame
  leaves the whole shot without the floor and its shadows, lit from below.
* **A model made of a few large records has little to fly.** What moves on its
  own is what the tree lists; a board taken as one record per colour moves as
  one piece.

## The draft on the build's page

List the file in `documents` of `project.json` (`references/documents.md`), its
music beside it as `{"file": "ref/clip.mp3", "hidden": true}`, and publish: the
page plays it on the model of its `view`, with its music, a play button and a
slider. Every frame has the parts, the camera and the labels where the video has
them; the light and the shadows are the page's own, and nothing is blurred. Of a
clip that does not fit its build the page says what is wrong instead.

**The person sees the draft before the full render.** Push the commit, give them
its address with `?d=demo.clip` after it (`?d=` takes the path with `/` written
as `__`) and wait for their word on it: a movement or a label corrected in the
draft costs a push, in the video another render. They can answer on the draft
itself, by the page's Comment tool: a click on a spot in the frame, then the
text. `hammerola comments` prints it with the moment, the spot and the part
(`references/brief.md`). Then render that revision.

**The draft itself is a video too**: the «Video» button at the end of its time
strip saves the clip as the page shows it, an MP4 of the clip's size and `fps`,
encoded in their browser. A person who wants the clip without Blender's light
takes it there. It carries the music, as the video below does.

## Rendering

It needs Blender (`blender`) and `ffmpeg` on your machine, and a published
build:

```sh
python3 <skill>/scripts/clip.py PROJECT demo.clip demo.mp4 [--revision REV]
python3 <skill>/scripts/clip.py PROJECT demo.clip still.png --frame 1.5 --scale 0.5
```

`PROJECT` is the address of the project's page or its pid; the build is
`latest` unless the address or `--revision` names another (`dev` is one).
`--frame T` renders one picture, `T` seconds from the start of the clip.
`--scale 0.5` renders at half the size, `--samples 32` (default 128) faster and
rougher.

**Look at stills before rendering the clip**, for the light and the blur, which
the draft does not show: the start, the middle and the end of every shot, at
`--scale 0.5`, a few seconds each (`Read` shows a PNG). The moment of a cut is
the first frame of the shot after it: the end of a 2.5 s shot is `--frame 2.46`.
Then the whole at half size, then in full.

**Say how long it will take before starting the full one**: the script prints
the seconds a frame took and the minutes left. On a laptop with an M4 a frame
took 4 s at 540×960 and 13 s at 1080×1920, so eight seconds of full-size video
is fifty minutes. The first run on a machine first compiles Blender's code for
the graphics card, about four minutes with nothing printed.

The video shows the build it was rendered from: after a commit that changes a
part of it, render it again.
