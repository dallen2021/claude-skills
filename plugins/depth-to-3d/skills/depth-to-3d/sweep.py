# sweep.py: render a looping camera sweep of a .blend that depthstage.py wrote, to show its parallax.
#
#   blender -b NAME.blend --python sweep.py -- --mode material|scene --out DIR [options]
#
# material: the camera swings ±AMP degrees (default 32) around the parallax plane while its height bobs, so
#           the relief shifts and hides itself as real relief would.
# scene:    the camera sways ±AMP degrees (default 3) around the original view, cropped in by --zoom
#           (default 1.18) to hide the empty frame edges: the "parallax photo" effect.
# Writes DIR/f0000.png ... one PNG per frame. With --mp4 FILE and ffmpeg on PATH, it also encodes FILE (H.264).
# Options: --frames 150, --fps 30, --res 1280x720, --samples 16 (Eevee), --amp DEG, --zoom X (scene only).
import bpy, math, os, shutil, subprocess, sys
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
def arg(n, d=None): return argv[argv.index('--' + n) + 1] if '--' + n in argv else d
MODE = arg('mode'); OUT = arg('out')
if MODE not in ('material', 'scene') or not OUT:
    sys.exit('sweep: usage: blender -b NAME.blend --python sweep.py -- --mode material|scene --out DIR [--mp4 FILE]')
N = int(arg('frames', '150')); FPS = int(arg('fps', '30'))
RES = [int(v) for v in arg('res', '1280x720').split('x')]
AMP = float(arg('amp', '32' if MODE == 'material' else '3'))
ZOOM = float(arg('zoom', '1.18'))
MP4 = arg('mp4')
os.makedirs(OUT, exist_ok=True)

sc = bpy.context.scene
sc.render.resolution_x, sc.render.resolution_y = RES; sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
try: sc.eevee.taa_render_samples = int(arg('samples', '16'))
except AttributeError: pass

def look_quat(loc, target, up):
    z = (loc - target).normalized(); x = up.cross(z).normalized(); y = z.cross(x)
    return Matrix((x, y, z)).transposed().to_quaternion()

cd = bpy.data.cameras.new('Sweep'); cam = bpy.data.objects.new('Sweep', cd); sc.collection.objects.link(cam)
cd.sensor_fit = 'HORIZONTAL'; cd.clip_start = 0.01; cd.clip_end = 500; cam.rotation_mode = 'QUATERNION'
sc.camera = cam

if MODE == 'material':
    if 'ParallaxPlane' not in bpy.data.objects:
        sys.exit('sweep: no ParallaxPlane in this file: was it written by depthstage.py --mode material?')
    cd.lens = 50
    def pose(t):  # the plane is 2 m wide at the origin, facing +Z
        az = math.radians(AMP) * math.sin(2 * math.pi * t)
        el = math.radians(52 + 12 * math.cos(2 * math.pi * t))   # angle above the plane
        d = 2.7
        loc = Vector((d * math.cos(el) * math.sin(az), -d * math.cos(el) * math.cos(az), d * math.sin(el)))
        return loc, Vector((0, 0, 0)), Vector((0, 0, 1))
else:
    if 'front' not in bpy.data.objects or 'orbitL' not in bpy.data.objects:
        sys.exit('sweep: no front/orbitL cameras in this file: was it written by depthstage.py --mode scene?')
    fr = bpy.data.objects['front']; o = bpy.data.objects['orbitL']
    cd.angle = 2 * math.atan(math.tan(fr.data.angle / 2) / ZOOM)
    # depthstage's orbit cameras sit on a sphere of radius zc around the pivot (0, 0, -zc): recover zc
    x, y, z = o.location
    zc = -(x * x + y * y + z * z) / (2 * z)
    piv = Vector((0, 0, -zc))
    def pose(t):
        yaw = math.radians(AMP) * math.sin(2 * math.pi * t)
        pitch = math.radians(AMP * 0.3) * math.sin(4 * math.pi * t)
        v = Vector((zc * math.sin(yaw) * math.cos(pitch), zc * math.sin(pitch), zc * math.cos(yaw) * math.cos(pitch)))
        return piv + v, piv, Vector((0, 1, 0))

for i in range(N):
    loc, tgt, up = pose(i / N)
    cam.location = loc; cam.rotation_quaternion = look_quat(loc, tgt, up)
    sc.render.filepath = os.path.join(OUT, f'f{i:04d}.png')
    bpy.ops.render.render(write_still=True)
print(f'[sweep] rendered {N} frames to {OUT}', flush=True)

if MP4:
    ff = shutil.which('ffmpeg')
    if not ff:
        print('[sweep] ffmpeg not on PATH: frames only, no mp4', flush=True)
    else:
        subprocess.run([ff, '-loglevel', 'error', '-y', '-framerate', str(FPS), '-i', os.path.join(OUT, 'f%04d.png'),
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '20', '-movflags', '+faststart', MP4], check=True)
        print(f'[sweep] wrote {MP4}', flush=True)
