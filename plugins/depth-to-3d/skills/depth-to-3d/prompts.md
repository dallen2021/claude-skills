# Map prompts

These are Google's dense-perception prompts from the Gemini cookbook (`Promptable_visual_perception.ipynb`).
Use them word for word: the script decodes exactly these colour codes. Pass the picture as the one
reference image, and ask for the same size as the picture.

## depth.png (and bgdepth.png)

```text
[TASK: MONOCULAR_METRIC_DEPTH] Produce a pixel-aligned metric depth map registered 1:1 to this image, using a continuous rainbow color gradient for true distance in meters: black at 0m, dark red at 0.38m, red at 0.80m, orange at 1.28m, yellow at 1.83m, yellow-green at 2.47m, green at 3.23m, aquamarine at 4.14m, cyan at 5.28m, sky blue at 6.73m, blue at 8.71m, violet at 11.6m, magenta at 16.5m, pink at 27.4m, pale pink at 50m, and white at infinity. Calibrate foreground ground distance to camera geometry (close-ups ~0.5-2m, indoor rooms ~1.5-8m, large halls ~2.5-20m, outdoor streets starting around ~5-7m cyan/sky blue at the bottom border and receding to 30-80m+ pale pink and white sky) with sharp silhouettes and smooth planar gradients, zero textures, original colors, or shadows.
```

## normals.png

```text
[TASK: SURFACE_NORMAL_ESTIMATION] Generate a camera-space 3D surface normal map aligned 1:1 with every pixel of this image (+x right, +y up, +z toward viewer; R = (1 - nx)/2 * 255, G = (1 + ny)/2 * 255, B = (1 + nz)/2 * 255): camera-facing (+Z) is light blue (128, 128, 255), left-facing (-X) is pinkish red (255, 128, 128), right-facing (+X) is teal (0, 128, 128), upward-facing (+Y) is light green (128, 255, 128), downward-facing (-Y) is purple (128, 0, 128), tilted up+camera is pale cyan (128, 218, 218), tilted down+camera is indigo-violet (128, 37, 218), tilted left+camera is orchid pink (218, 128, 218), and tilted right+camera is medium blue (37, 128, 218). Preserve flat planes, smooth curved surfaces, thin structures, and sharp orientation boundaries while stripping away all lighting, shadows, and textures.
```

## background.png (scenes only)

Name what to remove, so nothing is left half-erased:

```text
Edit this exact photo: remove every piece of furniture and every loose object (<list the main objects in the picture>) and show the completely empty room behind them. Keep the camera, framing, perspective, walls, floor, ceiling, windows, door frames and lighting exactly the same and pixel-aligned with the original, and fill the uncovered wall and floor naturally so it continues seamlessly.
```

Then make `bgdepth.png` from `background.png` with the depth prompt.

## Material pictures

Shoot materials straight on with even, soft light, and fill the frame with the surface. Leave out a
horizon, edges and objects, for example: "Texture photo shot perfectly straight on: a dry-stone wall of
rounded fieldstones, filling the whole frame, soft overcast light, no perspective."
