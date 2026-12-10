---
name: depth-to-3d
description: Turn one image plus its Nano Banana depth and surface-normal maps into Blender, headless. Material mode builds a one-face plane with a parallax-occlusion material (stone or brick walls, roof tiles, carved panels). Scene mode builds a 2.5D depth mesh of a room or street that holds up only within about ±5° of the original camera. Use when an agent needs a parallax material or a small camera move from a single generated or photographed image. Not for full 3D models, turntables or anything seen from the side or behind.
---

# Depth to 3D

`depthstage.py` (beside this file) reads a picture plus its depth and normal maps and builds a Blender
scene from them, then saves `NAME.blend` and Eevee stills. It runs inside Blender (5.x tested; it needs
only Blender's own Python and NumPy) and takes 15 to 45 s per subject.

## When it fits

- **Materials (`--mode material`):** a flat, repeating surface shot straight on, such as a stone or
  brick wall, roof tiles, a carved panel or cobbles. It holds up head-on and up close, where the relief
  occludes and shadows itself. At a steep grazing angle the outline stays a flat plane, as with any
  parallax material.
- **Scenes (`--mode scene`):** a room or street to nudge the camera around, within about ±5° of the
  original view. Farther out it smears and shows holes behind objects, because one picture has nothing
  behind or beside what it saw. It is no use for a walkthrough or a turntable.

## Get the maps

Use Clearboard's `generate` (`kind: "image"`, `route: "gemini"`, `reference: true`, `style: false`),
passing the picture in `refs` and asking for the **same size as the picture**. Make the picture first
(or use a real one), then one call per map. The exact prompts are in `prompts.md` beside this file.

| File in `--maps` | What it is | Needed for |
|---|---|---|
| `color.png` (or `.jpg`, `.webp`) | the picture | both |
| `depth.png` | metric depth as the Hilbert rainbow (prompt in `prompts.md`) | both |
| `normals.png` | camera-space normals, `R = (1 - nx)/2` (prompt in `prompts.md`) | both |
| `background.png` | the same picture with every object removed (the emptied room) | scene, optional |
| `bgdepth.png` | depth of `background.png`, same depth prompt | scene, with `background` |

Depth plus normals is the pair it needs. For a scene, also make the emptied background and its depth.
Without them, the holes behind objects stay empty.

Which model makes the maps matters:
- **Nano Banana 2.1 is fine for materials.** Its depth is only relative and overdoes the relief, but the
  script removes the overall tilt, normalises the height and sets the relief from `--relief`.
- **Scenes need Nano Banana 3.** 2.1's normals disagree with its depth (the script logs "normals
  disagree with depth" and builds geometry from depth alone), and its depth range runs wild, so any move
  off the original camera tears. Nano Banana 3's depth and normals agree, so the script can correct the
  depth from the normals and the room reads as real 3D.
- **The flipped x on normals is handled.** Nano Banana does not always follow the prompt's x convention.
  The script tests the normals both ways against the depth's slopes and flips x (or y) when needed. The
  log says which (`-> flipped x`).

## Run it

Find Blender first: `blender` on PATH, `/Applications/Blender.app/Contents/MacOS/Blender` on a Mac, or
`C:\Program Files\Blender Foundation\Blender <version>\blender.exe` on Windows.

```sh
blender -b --factory-startup --python "<skill dir>/depthstage.py" -- \
  --maps <folder with the maps> --out <output folder> --name wall --mode material --relief 0.05

blender -b --factory-startup --python "<skill dir>/depthstage.py" -- \
  --maps <folder with the maps> --out <output folder> --name room --mode scene --focus 0.4,0.7
```

Time-limit the run (10 minutes is plenty). Lines starting `[depthstage` are its log. Filter on them,
since Blender prints a lot besides.

Useful options (all are listed at the top of the script):
- `--relief 0.04..0.06` (material): relief depth as a fraction of the plane's width.
- `--fov 60` (scene): the picture's horizontal field of view. Nano Banana pictures are close to 60°.
- `--focus x,y` (scene): what the close-up looks at, as fractions of the image (0,0 is top left).
- `--label TEXT`: stamps the text on every still, for example which model made the maps.
- `--shots front,closeup`: render only those stills (the `.blend` is always saved).
- `--res 1600x900`: still size.

## What each mode writes

**Material:** `NAME.blend` with a single-face plane (2 m wide) and the parallax material. Rays that leave
the texture are clipped, so the edges stay clean. It also writes:
- `NAME_maps/height.png` (16-bit height) and `NAME_maps/normal_ts.png` (OpenGL tangent-space normal
  map), ready for a game engine's parallax or displacement material;
- stills `NAME_front.png`, `NAME_grazing.png` and `NAME_closeup.png`.

**Scene:** `NAME.blend` with the picture as a depth mesh. With a background, it has a `Background` layer
filling in behind a `Foreground` layer; without one, a single `Surface` layer. Colour sits on the
vertices, the material mixes photo-lit and relit, and a points version hides behind a modifier. Stills:
- `NAME_front.png`: the original camera;
- `NAME_orbitL.png` and `NAME_orbitR.png`: small orbits of 6° to 12°, smaller when the photo saw a wall
  close on that side (logged as `orbit left: nearest wall … -> … deg`);
- `NAME_grazing.png` (35°) and `NAME_closeup.png`: these show where the reconstruction breaks;
- `NAME_relit.png`: the scene lit by its own light, not the photo's;
- `NAME_points.png`: the point cloud.

## Show the parallax (sweep video)

Stills can't show parallax, so `sweep.py` (beside this file) renders a looping camera sweep of a `.blend`
that `depthstage.py` wrote:

```sh
blender -b <output folder>/wall.blend --python "<skill dir>/sweep.py" -- \
  --mode material --out <frames folder> --mp4 <output folder>/wall_parallax.mp4

blender -b <output folder>/room.blend --python "<skill dir>/sweep.py" -- \
  --mode scene --out <frames folder> --mp4 <output folder>/room_parallax.mp4
```

- **Materials** swing ±30° around the plane (`--amp 32` by default) while the camera's height bobs, so
  the relief shifts and hides itself. Only the plane's outer edge stays flat.
- **Scenes** sway ±3° around the original view (`--amp 3`), cropped in a little (`--zoom 1.18`) so the
  empty frame edges stay out of shot. This gives the "parallax photo" effect. Much past 3°, gaps open
  at the edges and behind near objects.
- It writes one PNG per frame to `--out`, 150 frames at 30 fps (5 s) and 1280x720 by default
  (`--frames`, `--fps`, `--res`, `--samples`). With `--mp4` and `ffmpeg` on PATH, it also encodes an
  H.264 MP4; without ffmpeg, you get the frames only. Rendering takes about 1 s per frame.

## Reading the log

- `hilbert: X% off-path`: colours that don't sit on the depth rainbow. Above a few percent, the depth
  map is poor: regenerate it.
- `normals vs depth slopes …`: positive numbers mean the normals agree with the depth. In scene mode,
  below 0.2 the normals are used for shading only.
- `depth offset … from normals`: the scene's depth was corrected from the normals (a good sign).
- `background: scale … fills N% behind objects`: how much of the foreground the emptied room covers.

## Credits

Depth and normal decoding follows Google's Gemini cookbook notebook
`Promptable_visual_perception.ipynb`. Scene geometry is ported to NumPy from
[playbanana3](https://github.com/xikhar/playbanana3)'s `maps.js` (MIT, Shikhar Mishra; its licence is
in `LICENSE-playbanana3`).
