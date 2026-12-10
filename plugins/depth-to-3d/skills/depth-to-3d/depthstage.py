# depthstage.py: Nano Banana perception maps -> Blender, headless.
#
#   blender -b --factory-startup --python depthstage.py -- --maps DIR --out DIR --mode material|scene [options]
#
# --maps DIR   color.(png|jpg|webp), depth.png (Hilbert-rainbow metric depth), normals.png (camera space,
#              R = (1 - nx)/2). For scenes, optionally background.* + bgdepth.png (the emptied room and its depth).
# --out DIR    where the stills and NAME.blend go (made if missing).
# --mode       material: a one-face plane with a parallax-occlusion material (height from depth + normals).
#              scene:    the photo as a depth mesh (+ background layer), photo-lit, relit and as points.
# Options: --name NAME (file prefix, default depthstage), --label TEXT (stamped on every still),
#   --relief 0.05 (material: depth of the relief as a fraction of the plane's width), --steps 48 (material:
#   parallax steps), --fov 60 (scene: horizontal field of view of the photo), --detail 1280 (scene: mesh width
#   in vertices), --focus 0.5,0.65 (scene: close-up target as x,y fractions of the image), --orbit 3.0
#   (scene: farthest orbit pivot in metres), --res 1600x900, --shots front,grazing (render only these),
#   --offpath 0.5 (depth colours farther than this from the rainbow path count as unknown).
# Decoding follows Google's Gemini cookbook (Promptable_visual_perception.ipynb); scene geometry is ported
# to NumPy from playbanana3's maps.js (MIT, Shikhar Mishra; see LICENSE-playbanana3 beside this file).
import bpy, bmesh, math, os, sys, time
import numpy as np
from mathutils import Vector, Euler, Matrix

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
def arg(name, default=None):
    return argv[argv.index('--' + name) + 1] if '--' + name in argv else default
MAPS = arg('maps'); OUT = arg('out'); NAME = arg('name', 'depthstage'); MODE = arg('mode', 'scene')
LABEL = arg('label', ''); RELIEF = float(arg('relief', '0.05')); FOV = float(arg('fov', '60'))
DETAIL = int(arg('detail', '1280')); FOCUS = [float(v) for v in arg('focus', '0.5,0.65').split(',')]
SHOTS = arg('shots', '')  # comma list to limit renders
RES = [int(v) for v in arg('res', '1600x900').split('x')]
STEPS = int(arg('steps', '48'))
if not MAPS or not OUT or MODE not in ('material', 'scene'):
    sys.exit('depthstage: usage: blender -b --factory-startup --python depthstage.py -- --maps DIR --out DIR --mode material|scene')
for stem in ('color', 'depth', 'normals'):
    if not any(os.path.exists(os.path.join(MAPS, stem + e)) for e in ('.png', '.jpg', '.jpeg', '.webp')):
        sys.exit(f'depthstage: {stem} map missing in {MAPS}')
os.makedirs(OUT, exist_ok=True)
T0 = time.time()
def log(*a): print(f'[depthstage {time.time() - T0:6.1f}s]', *a, flush=True)

# ---------------------------------------------------------------- image io
def find(stem):
    for ext in ('.png', '.jpg', '.jpeg', '.webp'):
        p = os.path.join(MAPS, stem + ext)
        if os.path.exists(p): return p
    return None

def load(path):
    """HxWx3 float32 0..1, top row first, raw file values (no colour management)."""
    im = bpy.data.images.load(path, check_existing=False)
    im.colorspace_settings.name = 'Non-Color'
    w, h = im.size
    a = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(a)
    bpy.data.images.remove(im)
    return a.reshape(h, w, 4)[::-1, :, :3].copy()

def resize_nearest(a, w, h):
    H, W = a.shape[:2]
    ys = ((np.arange(h) + 0.5) * H / h).astype(int).clip(0, H - 1)
    xs = ((np.arange(w) + 0.5) * W / w).astype(int).clip(0, W - 1)
    return a[ys][:, xs]

def area_matrix(n_in, n_out):
    m = np.zeros((n_out, n_in), np.float32); s = n_in / n_out
    for o in range(n_out):
        a, b = o * s, (o + 1) * s
        i0, i1 = int(a), min(n_in, int(math.ceil(b)))
        for i in range(i0, i1):
            m[o, i] = min(b, i + 1) - max(a, i)
        m[o] /= m[o].sum()
    return m

def resize_area(a, w, h):
    H, W = a.shape[:2]
    if (H, W) == (h, w): return a
    if w > W or h > H:  # upsample: bilinear
        ys = np.clip((np.arange(h) + 0.5) * H / h - 0.5, 0, H - 1); xs = np.clip((np.arange(w) + 0.5) * W / w - 0.5, 0, W - 1)
        y0 = ys.astype(int); x0 = xs.astype(int); y1 = np.minimum(y0 + 1, H - 1); x1 = np.minimum(x0 + 1, W - 1)
        fy = (ys - y0)[:, None, None]; fx = (xs - x0)[None, :, None]
        return (a[y0][:, x0] * (1 - fy) * (1 - fx) + a[y0][:, x1] * (1 - fy) * fx + a[y1][:, x0] * fy * (1 - fx) + a[y1][:, x1] * fy * fx)
    My, Mx = area_matrix(H, h), area_matrix(W, w)
    return np.stack([My @ a[..., c] @ Mx.T for c in range(a.shape[2])], -1)

def srgb_to_linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)

def new_image(name, a, alpha=None, data=True, float_buf=True):
    """a: HxWx3 top-first."""
    h, w = a.shape[:2]
    im = bpy.data.images.new(name, w, h, alpha=False, float_buffer=float_buf)
    px = np.ones((h, w, 4), np.float32); px[..., :3] = a
    im.pixels.foreach_set(px[::-1].ravel())
    im.colorspace_settings.name = 'Non-Color' if data else ('Linear Rec.709' if float_buf else 'sRGB')
    return im

def save_png(a, path, bits=8):
    import zlib, struct
    h, w = a.shape[:2]
    mx = 65535 if bits == 16 else 255
    v = np.clip(np.round(a[..., :3] * mx), 0, mx).astype('>u2' if bits == 16 else np.uint8)
    raw = b''.join(b'\x00' + v[y].tobytes() for y in range(h))
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    with open(path, 'wb') as fh:
        fh.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, bits, 2, 0, 0, 0))
                 + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))

# ---------------------------------------------------------------- decoding
# Hilbert rainbow: 7 unit edges of the RGB cube, near -> far.
PATH = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 1, 1], [0, 0, 1], [1, 0, 1], [1, 1, 1]], np.float32)
def decode_hilbert(rgb, off_path=float(arg("offpath", "0.5")), sky_w=0.992):
    """-> w (0 near .. 1 infinity), NaN off-path, inf for sky. Nearest point on the colour path."""
    x = rgb.reshape(-1, 3)
    best = np.full(len(x), np.inf, np.float32); w = np.zeros(len(x), np.float32)
    for k in range(7):
        a0 = PATH[k]; d = PATH[k + 1] - a0
        t = np.clip((x - a0) @ d, 0, 1)
        e = x - a0 - t[:, None] * d
        d2 = (e * e).sum(1)
        m = d2 < best; best[m] = d2[m]; w[m] = (k + t[m]) / 7
    w = w.reshape(rgb.shape[:2]); best = best.reshape(rgb.shape[:2])
    out = w.copy(); out[best > off_path ** 2] = np.nan; out[w >= sky_w] = np.inf
    log(f'hilbert: {np.isnan(out).mean() * 100:.1f}% off-path, {np.isinf(out).mean() * 100:.1f}% sky')
    return out

def w_to_metres(w):  # inverse Barron power transform, scale 0.3, p -3
    return 10.0 * (np.power(1 - np.minimum(w, 0.9995), -0.5) - 1)

def shift(a, dy, dx, fill=np.nan):
    out = np.full_like(a, fill)
    H, W = a.shape
    ys, yd = (slice(0, H - dy), slice(dy, H)) if dy >= 0 else (slice(-dy, H), slice(0, H + dy))
    xs, xd = (slice(0, W - dx), slice(dx, W)) if dx >= 0 else (slice(-dx, W), slice(0, W + dx))
    out[yd, xd] = a[ys, xs]
    return out

def smooth_depth(u, passes=2, sigma=0.008):
    a = u.copy()
    for _ in range(passes):
        fin = np.isfinite(a); s = np.zeros_like(a); ws = np.zeros_like(a)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                q = shift(a, dy, dx)
                ok = np.isfinite(q) & fin
                wt = np.where(ok, np.exp(-(((np.where(ok, q, 0) - np.where(fin, a, 0)) / sigma) ** 2)), 0)
                s += np.where(ok, q, 0) * wt; ws += wt
        a = np.where(fin & (ws > 0), s / np.maximum(ws, 1e-9), a)
    return a

def decode_normals(rgb):
    """Camera space, x right, y up, z to viewer. NB encodes R = (1 - nx)/2."""
    n = rgb * 2 - 1; n[..., 0] *= -1
    return n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6)

def blur(a, sigma):
    """Gaussian via FFT on a reflect-padded copy (2D or HxWxC)."""
    if a.ndim == 3: return np.stack([blur(a[..., c], sigma) for c in range(a.shape[2])], -1)
    H, W = a.shape; r = int(min(3 * sigma + 1, H - 1, W - 1))
    ap = np.pad(np.nan_to_num(a), r, mode='reflect')
    fy = np.fft.fftfreq(ap.shape[0])[:, None]; fx = np.fft.fftfreq(ap.shape[1])[None, :]
    out = np.real(np.fft.ifft2(np.fft.fft2(ap) * np.exp(-2 * (np.pi * sigma) ** 2 * (fx ** 2 + fy ** 2))))
    return out[r:r + H, r:r + W].astype(np.float32)

def corr(a, b, m=None):
    a, b = a.ravel(), b.ravel()
    if m is not None: a, b = a[m.ravel()], b[m.ravel()]
    ok = np.isfinite(a) & np.isfinite(b)
    return float(np.corrcoef(a[ok], b[ok])[0, 1]) if ok.sum() > 100 else 0.0

def integrate_normals(n):
    """Frankot-Chellappa on mirrored extension. Height in pixel units, rows down."""
    nz = np.maximum(n[..., 2], 0.15)
    p = -n[..., 0] / nz          # dh/dx
    q = n[..., 1] / nz           # dh/drow (rows run down, y up)
    P = np.block([[p, -p[:, ::-1]], [p[::-1], -p[::-1, ::-1]]])
    Q = np.block([[q, q[:, ::-1]], [-q[::-1], -q[::-1, ::-1]]])
    H2, W2 = P.shape
    wx = np.fft.fftfreq(W2) * 2 * np.pi; wy = np.fft.fftfreq(H2) * 2 * np.pi
    WX, WY = np.meshgrid(wx, wy)
    den = WX ** 2 + WY ** 2; den[0, 0] = 1
    Z = (-1j * WX * np.fft.fft2(P) - 1j * WY * np.fft.fft2(Q)) / den; Z[0, 0] = 0
    h = np.real(np.fft.ifft2(Z))[:n.shape[0], :n.shape[1]]
    return h - h.mean()

# ---- scene geometry (playbanana3 maps.js ported) ----
def normal_gradients(n, f):
    H, W = n.shape[:2]
    xs = np.arange(W) + 0.5 - W / 2; ys = np.arange(H) + 0.5 - H / 2
    D = np.maximum(0.04 * f, n[..., 2] * f - n[..., 0] * xs[None, :] + n[..., 1] * ys[:, None])
    return n[..., 0] / D, -n[..., 1] / D

def find_breaks(L, g, T):
    gx, gy = g if g is not None else (None, None)
    dR = shift(L, 0, -1) - L; dD = shift(L, -1, 0) - L
    eR = (gx + shift(gx, 0, -1)) / 2 if gx is not None else 0
    eD = (gy + shift(gy, -1, 0)) / 2 if gy is not None else 0
    with np.errstate(invalid='ignore'):
        bR = ~((np.abs(dR - eR) <= T) & (np.abs(dR) < 1.2))
        bD = ~((np.abs(dD - eD) <= T) & (np.abs(dD) < 1.2))
    bR[:, -1] = True; bD[-1, :] = True
    return bR, bD

def refine_with_normals(L0, g, strength, T, iters=140):
    gx, gy = g
    bR, bD = find_breaks(L0, g, T)
    L = np.where(np.isnan(L0), 0, L0).astype(np.float64)
    lam = 0.5 * (1 - strength) ** 3 + 0.004; omega = 1.7
    valid = ~np.isnan(L0); L0z = np.where(valid, L0, 0)
    cR = ~bR; cL = shift(cR.astype(float), 0, 1, 0) > 0; cD = ~bD; cU = shift(cD.astype(float), 1, 0, 0) > 0
    eR = (gx + shift(gx, 0, -1, 0)) / 2; eL = shift(eR, 0, 1, 0); eD = (gy + shift(gy, -1, 0, 0)) / 2; eU = shift(eD, 1, 0, 0)
    ws = lam + cR + cL + cD + cU
    yy, xx = np.mgrid[0:L.shape[0], 0:L.shape[1]]
    colours = [((yy + xx) % 2 == 0) & valid, ((yy + xx) % 2 == 1) & valid]
    for _ in range(iters):
        for m in colours:
            s = lam * L0z
            s = s + np.where(cR, shift(L, 0, -1, 0) - eR, 0) + np.where(cL, shift(L, 0, 1, 0) + eL, 0)
            s = s + np.where(cD, shift(L, -1, 0, 0) - eD, 0) + np.where(cU, shift(L, 1, 0, 0) + eU, 0)
            L = np.where(m, L + omega * (s / ws - L), L)
    return np.where(valid, L, np.nan).astype(np.float32)

def estimate_shift(L, g, B=16):
    gx, gy = g; H, W = L.shape; cs = []
    for k in (0, 1):
        dL = (shift(L, 0, -1) - L) if k == 0 else (shift(L, -1, 0) - L)
        ge = ((gx + shift(gx, 0, -1)) / 2) if k == 0 else ((gy + shift(gy, -1, 0)) / 2)
        with np.errstate(invalid='ignore'):
            bad = ~(np.abs(dL) < 0.06)
        ax = 1 if k == 0 else 0
        cb = np.cumsum(np.nan_to_num(bad.astype(float)), axis=ax); ce = np.cumsum(np.nan_to_num(ge), axis=ax)
        ys, xs = np.mgrid[2:H - B - 1:3, 2:W - B - 1:3]
        if k == 0: ye, xe = ys, xs + B
        else: ye, xe = ys + B, xs
        # sums over [p, p+B) along the axis
        prevb = cb[ys, xs - 1] if k == 0 else cb[ys - 1, xs]; preve = ce[ys, xs - 1] if k == 0 else ce[ys - 1, xs]
        lastb = cb[ye - 1, xe - 1] if k == 0 else cb[ye - 1, xe]; laste = ce[ye - 1, xe - 1] if k == 0 else ce[ye - 1, xe]
        if k == 0: lastb, laste = cb[ys, xs + B - 1], ce[ys, xs + B - 1]
        else: lastb, laste = cb[ys + B - 1, xs], ce[ys + B - 1, xs]
        nb = lastb - prevb; e = laste - preve
        z0 = np.exp(L[ys, xs]); z1 = np.exp(L[ye, xe])
        ok = (nb == 0) & (np.abs(e) >= 0.05) & (z0 <= 30) & (z1 <= 30)
        r = np.exp(e[ok]); c = (z1[ok] - r * z0[ok]) / (r - 1)
        cs.append(c[np.isfinite(c)])
    cs = np.concatenate(cs)
    if len(cs) < 300: return None
    return float(np.median(cs)), len(cs)

def fit_background(L, Lb, col, colB):
    valid = ~np.isnan(L) & ~np.isnan(Lb)
    same = np.abs(col - colB).sum(-1) * 255 <= 45 if colB is not None else np.ones(L.shape, bool)
    m = valid & same
    a, b = Lb[m], L[m]
    s, o = 1.0, 0.0
    if m.sum() > 50:
        A = np.vstack([a, np.ones_like(a)]).T
        s, o = np.linalg.lstsq(A, b, rcond=None)[0]
    if not (0.3 < s < 3): s, o = 1.0, float(np.mean(b - a)) if len(a) else 0.0
    Lbg = s * Lb + o
    with np.errstate(invalid='ignore'):
        raw = ~np.isnan(Lbg) & (np.isnan(L) | (Lbg - L > 0.10))
    mask = raw.copy()
    for _ in range(3):
        grow = mask | shift(mask.astype(float), 0, 1, 0).astype(bool) | shift(mask.astype(float), 0, -1, 0).astype(bool) \
            | shift(mask.astype(float), 1, 0, 0).astype(bool) | shift(mask.astype(float), -1, 0, 0).astype(bool)
        mask = grow & ~np.isnan(Lbg)
    delta = np.where(~mask & ~np.isnan(L) & ~np.isnan(Lbg), L - Lbg, np.nan)
    for _ in range(400):  # diffuse the offset into the masked region (Jacobi)
        nb = np.stack([shift(delta, 0, 1), shift(delta, 0, -1), shift(delta, 1, 0), shift(delta, -1, 0)])
        cnt = (~np.isnan(nb)).sum(0); sm = np.nansum(nb, 0)
        upd = mask & (cnt > 0)
        delta = np.where(upd, sm / np.maximum(cnt, 1), delta)
    Lout = np.where(mask, Lbg + np.nan_to_num(delta), L)
    Lout = np.where(raw & ~np.isnan(L), np.maximum(Lout, L + 0.05), Lout)
    log(f'background: scale {s:.2f} offset {o:+.2f}, fills {mask.mean() * 100:.0f}% behind objects')
    return Lout.astype(np.float32), raw, mask

# ---------------------------------------------------------------- blender scene basics
def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    for eng in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
        try: sc.render.engine = eng; break
        except TypeError: pass
    sc.render.resolution_x, sc.render.resolution_y = RES; sc.render.resolution_percentage = 100
    try: sc.eevee.taa_render_samples = 48
    except AttributeError: pass
    sc.view_settings.view_transform = 'Standard'; sc.view_settings.look = 'None'
    sc.render.image_settings.file_format = 'PNG'
    r = sc.render
    if LABEL:
        r.use_stamp = True
        for k in dir(r):
            if k.startswith('use_stamp_') and k not in ('use_stamp_note', 'use_stamp_labels'):
                try: setattr(r, k, False)
                except Exception: pass
        r.use_stamp_note = True; r.stamp_note_text = LABEL
        r.stamp_font_size = 34
        try: r.use_stamp_labels = False
        except Exception: pass
        r.stamp_background = (0, 0, 0, 0.6)
    w = bpy.data.worlds.new('world'); sc.world = w
    w.use_nodes = True
    w.node_tree.nodes['Background'].inputs['Color'].default_value = (0.03, 0.035, 0.045, 1)
    return sc

def look_quat(loc, target, up):
    z = (loc - target).normalized(); x = up.cross(z).normalized(); y = z.cross(x)
    return Matrix((x, y, z)).transposed().to_quaternion()

def camera(name, loc, target=None, rot_identity=False, lens=None, fov=None, up=(0, 0, 1)):
    cd = bpy.data.cameras.new(name); cam = bpy.data.objects.new(name, cd)
    bpy.context.scene.collection.objects.link(cam)
    cd.sensor_fit = 'HORIZONTAL'; cd.clip_start = 0.01; cd.clip_end = 500
    if fov: cd.angle = math.radians(fov)
    if lens: cd.lens = lens
    cam.location = loc
    if not rot_identity:
        cam.rotation_mode = 'QUATERNION'
        cam.rotation_quaternion = look_quat(Vector(loc), Vector(target), Vector(up))
    return cam

def render(cam, fname):
    if SHOTS and fname.split('.')[0].split('_', 1)[-1] not in SHOTS.split(','): return
    sc = bpy.context.scene; sc.camera = cam
    sc.render.filepath = os.path.join(OUT, fname)
    t = time.time(); bpy.ops.render.render(write_still=True)
    log(f'rendered {fname} in {time.time() - t:.1f}s')

def node(nt, kind, x=0, y=0, **inputs):
    n = nt.nodes.new(kind); n.location = (x, y)
    for k, v in inputs.items(): setattr(n, k, v)
    return n

# ---------------------------------------------------------------- material mode
def material_mode():
    col = load(find('color')); H, W = col.shape[:2]
    dep = resize_nearest(load(find('depth')), W, H)
    nor = resize_nearest(load(find('normals')), W, H)
    u = smooth_depth(decode_hilbert(dep), passes=2)
    m = w_to_metres(np.where(np.isfinite(u), u, np.nan))
    med = np.nanmedian(m); m = np.where(np.isnan(m), med, m)
    # depth -> height (closer = higher), remove the plane (perspective slope), normalise 1..99 pct
    yy, xx = np.mgrid[0:H, 0:W] / max(H, W)
    A = np.stack([xx.ravel(), yy.ravel(), np.ones(H * W)], 1)
    coef = np.linalg.lstsq(A, m.ravel(), rcond=None)[0]
    hd = -(m - (A @ coef).reshape(H, W))
    n = decode_normals(nor)
    # Nano Banana 2.1 does not always follow the prompt's x convention: test both against the depth's slopes
    hs = blur(hd, 3); hx = np.gradient(hs, axis=1); hr = np.gradient(hs, axis=0)
    nz = np.maximum(n[..., 2], 0.15); px = blur(-n[..., 0] / nz, 3); qr = blur(n[..., 1] / nz, 3)
    cx, cy = corr(hx, px), corr(hr, qr)
    if cx < 0: n[..., 0] *= -1
    if cy < 0: n[..., 1] *= -1
    log(f'normals vs depth slopes: x {cx:+.2f}, y {cy:+.2f} -> {"flipped x " if cx < 0 else ""}{"flipped y" if cy < 0 else ""}{"as prompted" if cx >= 0 and cy >= 0 else ""}')
    # remove the normals' large-scale tilt (perspective, roof pitch) so the material lies flat
    nt = n - blur(n, max(H, W) / 6) + np.array([0, 0, 1.0], np.float32)
    nt /= np.linalg.norm(nt, axis=-1, keepdims=True)
    hn = integrate_normals(nt)
    hn_hp = hn - blur(hn, 24)
    hd_lp = blur(hd, 2)
    hd_hp = hd_lp - blur(hd_lp, 24)
    k = np.std(hd_hp) / max(np.std(hn_hp), 1e-9)
    h = hd_lp + 0.6 * k * hn_hp            # depth carries shape, normals add crisp detail
    lo, hi = np.percentile(h, [1, 99.5]); h = np.clip((h - lo) / (hi - lo), 0, 1).astype(np.float32)
    cdet = corr(hd_hp, hn_hp)
    log(f'material {W}x{H}: depth range {np.percentile(m, 1):.2f}-{np.percentile(m, 99):.2f} m, integrated-normals vs depth detail corr {cdet:.2f}')
    mapsdir = os.path.join(OUT, NAME + '_maps'); os.makedirs(mapsdir, exist_ok=True)
    tn = nt * 0.5 + 0.5  # OpenGL tangent-space normal map (x right, y up)

    sc = reset_scene()
    save_png(np.repeat(h[..., None], 3, -1), os.path.join(mapsdir, 'height.png'), bits=16)
    save_png(tn, os.path.join(mapsdir, 'normal_ts.png'))
    imC = bpy.data.images.load(find('color')); imC.colorspace_settings.name = 'sRGB'
    imH = new_image(NAME + '_height', np.repeat(h[..., None], 3, -1)); imH.pack()
    imN = new_image(NAME + '_normal', tn.astype(np.float32)); imN.pack()

    # one face, 2 m x 2 m*(H/W), facing +Z, uv = position
    sx, sy = 2.0, 2.0 * H / W
    me = bpy.data.meshes.new('plane')
    me.from_pydata([(-sx / 2, -sy / 2, 0), (sx / 2, -sy / 2, 0), (sx / 2, sy / 2, 0), (-sx / 2, sy / 2, 0)], [], [(0, 1, 2, 3)])
    uvl = me.uv_layers.new(name='UVMap')
    for li, uv in zip(range(4), [(0, 0), (1, 0), (1, 1), (0, 1)]): uvl.data[li].uv = uv
    ob = bpy.data.objects.new('ParallaxPlane', me); sc.collection.objects.link(ob)
    mat = bpy.data.materials.new('Parallax_' + NAME); mat.use_nodes = True; ob.data.materials.append(mat)
    build_pom(mat, imC, imH, imN, RELIEF, sx, sy)
    log(f'plane has {len(me.polygons)} face, material {len(mat.node_tree.nodes)} nodes')

    sun = bpy.data.lights.new('Sun', 'SUN'); sun.energy = 3.2; sun.angle = math.radians(2)
    so = bpy.data.objects.new('Sun', sun); sc.collection.objects.link(so)
    so.rotation_euler = (math.radians(55), 0, math.radians(-60))
    fill = bpy.data.lights.new('Fill', 'AREA'); fill.energy = 120; fill.size = 4
    fo = bpy.data.objects.new('Fill', fill); sc.collection.objects.link(fo); fo.location = (2, -3, 4)
    fo.rotation_mode = 'QUATERNION'; fo.rotation_quaternion = (Vector((0, 0, 0)) - fo.location).to_track_quat('-Z', 'Y')
    sc.world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.12, 0.13, 0.15, 1)

    cams = [camera('front', (0, 0, 4.9), (0, 0, 0), lens=50),
            camera('grazing', (0.15, -1.75, 0.24), (0, 0.35, 0), lens=30),
            camera('closeup', (0.55, -0.55, 0.62), (0.15, 0.05, 0), lens=45)]
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, NAME + '.blend'))
    for c in cams: render(c, f'{NAME}_{c.name}.png')

def build_pom(mat, imC, imH, imN, relief_frac, sx, sy):
    """Parallax occlusion mapping, unrolled: STEPS linear steps + interpolation between the last two."""
    nt = mat.node_tree; nt.nodes.clear()
    out = node(nt, 'ShaderNodeOutputMaterial', 2400 + STEPS * 40, 0)
    tc = node(nt, 'ShaderNodeTexCoord', -1400, 0)
    geo = node(nt, 'ShaderNodeNewGeometry', -1400, -300)
    # object space view vector (plane is unrotated, so world = tangent space: x=u, y=v, z=normal)
    sep = node(nt, 'ShaderNodeSeparateXYZ', -1200, -300); nt.links.new(geo.outputs['Incoming'], sep.inputs[0])
    vz = node(nt, 'ShaderNodeMath', -1000, -400, operation='MAXIMUM'); vz.inputs[1].default_value = 0.06
    nt.links.new(sep.outputs['Z'], vz.inputs[0])
    relief = sx * relief_frac  # metres
    # P = -(Vx/Vz * relief/sx, Vy/Vz * relief/sy)
    px = node(nt, 'ShaderNodeMath', -800, -250, operation='DIVIDE'); nt.links.new(sep.outputs['X'], px.inputs[0]); nt.links.new(vz.outputs[0], px.inputs[1])
    py = node(nt, 'ShaderNodeMath', -800, -400, operation='DIVIDE'); nt.links.new(sep.outputs['Y'], py.inputs[0]); nt.links.new(vz.outputs[0], py.inputs[1])
    comb = node(nt, 'ShaderNodeCombineXYZ', -600, -300); nt.links.new(px.outputs[0], comb.inputs[0]); nt.links.new(py.outputs[0], comb.inputs[1])
    P = node(nt, 'ShaderNodeVectorMath', -400, -300, operation='MULTIPLY'); nt.links.new(comb.outputs[0], P.inputs[0])
    P.inputs[1].default_value = (-relief / sx, -relief / sy, 0)
    uv0 = tc.outputs['UV']

    def tex(img, x, y, uv, interp='Linear'):
        t = node(nt, 'ShaderNodeTexImage', x, y); t.image = img; t.interpolation = interp; t.extension = 'EXTEND'
        nt.links.new(uv, t.inputs['Vector']); return t

    def math(op, a, b, x, y, c=None):
        n = node(nt, 'ShaderNodeMath', x, y, operation=op)
        for i, v in enumerate((a, b, c)):
            if v is None: continue
            if isinstance(v, (int, float)): n.inputs[i].default_value = v
            else: nt.links.new(v, n.inputs[i])
        return n.outputs[0]

    # step 0 at the surface
    t0 = tex(imH, -200, 400, uv0)
    depth_prev = math('SUBTRACT', 1.0, t0.outputs['Color'], 0, 400)         # depth below top at layer 0
    found = math('LESS_THAN', depth_prev, 0.0005, 150, 400)                   # already on top
    acc = math('MULTIPLY', found, 0.0, 300, 400)                              # hit layer * hit flag
    layer_prev = 0.0
    for i in range(1, STEPS + 1):
        X = 200 + i * 260; layer = i / STEPS
        off = node(nt, 'ShaderNodeVectorMath', X, 200, operation='SCALE'); nt.links.new(P.outputs[0], off.inputs[0]); off.inputs['Scale'].default_value = layer
        uv = node(nt, 'ShaderNodeVectorMath', X, 100, operation='ADD'); nt.links.new(uv0, uv.inputs[0]); nt.links.new(off.outputs[0], uv.inputs[1])
        t = tex(imH, X, 0, uv.outputs[0])
        d = math('SUBTRACT', 1.0, t.outputs['Color'], X, -200)                  # surface depth here
        b = math('SUBTRACT', layer, d, X, -260)                                  # >= 0: ray is below the surface
        hit = math('GREATER_THAN', b, -1e-6, X, -320)
        newhit = math('MULTIPLY', hit, math('SUBTRACT', 1.0, found, X, -380), X, -440)
        a = math('SUBTRACT', depth_prev, layer_prev, X, -500)                   # > 0: previous sample above surface
        ab = math('MAXIMUM', math('ADD', a, b, X, -560), 1e-5, X, -620)
        tt = math('DIVIDE', a, ab, X, -680)
        lh = math('MULTIPLY_ADD', tt, 1.0 / STEPS, X, -740, c=layer_prev)        # interpolated hit layer
        acc = math('MULTIPLY_ADD', newhit, lh, X, -800, c=acc)
        found = math('ADD', found, newhit, X, -860)
        depth_prev, layer_prev = d, layer
    Xe = 200 + (STEPS + 1) * 260
    lf = math('MULTIPLY_ADD', math('SUBTRACT', 1.0, found, Xe, -300), 1.0, Xe, -360, c=acc)   # no hit -> bottom
    offf = node(nt, 'ShaderNodeVectorMath', Xe + 200, 200, operation='SCALE'); nt.links.new(P.outputs[0], offf.inputs[0]); nt.links.new(lf, offf.inputs['Scale'])
    uvf = node(nt, 'ShaderNodeVectorMath', Xe + 400, 200, operation='ADD'); nt.links.new(uv0, uvf.inputs[0]); nt.links.new(offf.outputs[0], uvf.inputs[1])
    tC = tex(imC, Xe + 600, 400, uvf.outputs[0])
    tN = tex(imN, Xe + 600, 0, uvf.outputs[0])
    nm = node(nt, 'ShaderNodeNormalMap', Xe + 900, 0, space='TANGENT', uv_map='UVMap'); nm.inputs['Strength'].default_value = 1.0
    nt.links.new(tN.outputs['Color'], nm.inputs['Color'])
    bsdf = node(nt, 'ShaderNodeBsdfPrincipled', Xe + 1200, 200)
    bsdf.inputs['Roughness'].default_value = 0.75
    nt.links.new(tC.outputs['Color'], bsdf.inputs['Base Color']); nt.links.new(nm.outputs[0], bsdf.inputs['Normal'])
    # rays that leave the texture see nothing (as in game POM): clip them instead of smearing the edge
    su = node(nt, 'ShaderNodeSeparateXYZ', Xe + 600, -400); nt.links.new(uvf.outputs[0], su.inputs[0])
    ins = 1.0
    for k, axis in enumerate(('X', 'Y')):
        lo = math('GREATER_THAN', su.outputs[axis], -0.0005, Xe + 800, -400 - k * 120)
        hi = math('LESS_THAN', su.outputs[axis], 1.0005, Xe + 800, -460 - k * 120)
        inside = math('MULTIPLY', lo, hi, Xe + 950, -430 - k * 120)
        ins = inside if ins == 1.0 else math('MULTIPLY', ins, inside, Xe + 1100, -480)
    tr = node(nt, 'ShaderNodeBsdfTransparent', Xe + 1200, -200)
    mx = node(nt, 'ShaderNodeMixShader', Xe + 1450, 100)
    nt.links.new(ins, mx.inputs[0]); nt.links.new(tr.outputs[0], mx.inputs[1]); nt.links.new(bsdf.outputs[0], mx.inputs[2])
    out.location = (Xe + 1700, 200)
    nt.links.new(mx.outputs[0], out.inputs['Surface'])
    try: mat.surface_render_method = 'DITHERED'
    except Exception: pass

# ---------------------------------------------------------------- scene mode
def scene_mode():
    colP = find('color'); col_full = srgb_to_linear(load(colP))
    iH, iW = col_full.shape[:2]
    W = min(DETAIL, iW); H = round(iH * W / iW)
    col = resize_area(col_full, W, H).astype(np.float32)
    dep = resize_nearest(load(find('depth')), W, H)
    nor = resize_nearest(load(find('normals')), W, H)
    f = (W / 2) / math.tan(math.radians(FOV) / 2)
    T = math.log(1.08)
    def to_log(rgb):
        u = smooth_depth(decode_hilbert(rgb), 2)
        uMax = np.nanmax(np.where(np.isfinite(u), u, np.nan))
        skyL = math.log(max(0.05, float(w_to_metres(uMax))) * 1.4)
        with np.errstate(invalid='ignore'):
            L = np.where(np.isinf(u), skyL, np.log(np.maximum(0.05, w_to_metres(np.where(np.isfinite(u), u, 0))))).astype(np.float32)
        L[np.isnan(u)] = np.nan
        return L
    L = to_log(dep)
    n = decode_normals(nor)
    Ls = blur(L, 2); lx = np.gradient(Ls, axis=1); ly = np.gradient(Ls, axis=0)
    flat = (np.abs(lx) < 0.05) & (np.abs(ly) < 0.05)
    best = None
    for fx in (1, -1):
        nn = n.copy(); nn[..., 0] *= fx
        gx, gy = normal_gradients(nn, f)
        c = (corr(lx, blur(gx, 2), flat), corr(ly, blur(gy, 2), flat))
        log(f'normals vs depth slopes, x {"as prompted" if fx == 1 else "flipped"}: x {c[0]:+.2f}, y {c[1]:+.2f}')
        if best is None or sum(c) > sum(best[0]): best = (c, fx)
    n[..., 0] *= best[1]
    use_g = min(best[0]) > 0.2
    g = normal_gradients(n, f) if use_g else None
    if not use_g: log('normals disagree with depth: geometry from depth alone (normals used for shading only)')
    sh = estimate_shift(L, g) if use_g else None; s = 0.0
    if sh:
        zmin = np.exp(np.nanmin(L))
        s = max(0.1 - zmin, min(10, sh[0]))
        L = np.log(np.exp(L) + s)
        log(f'depth offset {s:+.2f} m from normals ({sh[1]} runs)')
    if use_g: t = time.time(); L = refine_with_normals(L, g, 0.7, T); log(f'refined with normals in {time.time() - t:.1f}s')
    log(f'depth range {np.exp(np.nanpercentile(L, 1)):.2f}-{np.exp(np.nanpercentile(L, 99)):.2f} m')

    layers = []
    bgP, bdP = find('background'), find('bgdepth')
    if bgP and bdP:
        bcol = resize_area(srgb_to_linear(load(bgP)), W, H).astype(np.float32)
        Lb = to_log(resize_nearest(load(bdP), W, H))
        Lb = np.log(np.maximum(0.05, np.exp(Lb) + s))
        Lbg, raw, mask = fit_background(L, Lb, col, bcol)
        gb = (np.where(mask, 0, g[0]), np.where(mask, 0, g[1])) if use_g else None
        layers.append(('Background', Lbg, None, np.where(mask[..., None], bcol, col), mask, find_breaks(Lbg, gb, T)))
        layers.append(('Foreground', L, raw, col, None, find_breaks(L, g, T)))
    else:
        layers.append(('Surface', L, None, col, None, find_breaks(L, g, T)))

    sc = reset_scene()
    mat = scene_material()
    objs = []
    for name, LL, include, cc, alt, br in layers:
        ob = make_layer(name, LL, include, cc, n, alt, br, f)
        ob.data.materials.append(mat); objs.append(ob)
    # points version of every layer, hidden until its shot
    pts = []
    for ob in objs:
        po = ob.copy(); po.data = ob.data; po.name = ob.name + '_points'; sc.collection.objects.link(po)
        mod = po.modifiers.new('ToPoints', 'NODES'); mod.node_group = points_group(mat)
        po.hide_render = True; pts.append(po)

    # cameras: the original one, and moves around a pivot at the subject's depth
    zc = float(np.exp(np.nanmedian(L[H // 3:2 * H // 3, W // 3:2 * W // 3])))
    # orbit a short way round the original camera: a single view has nothing behind or beside what it saw
    zc = min(zc, float(arg('orbit', '3.0')))
    piv = Vector((0, 0, -zc))
    def side_yaw(right, most=12.0):
        # keep the sideways move inside the walls the photo saw on that side
        cols = L[:, int(W * 0.85):] if right else L[:, :int(W * 0.15)]
        dn = float(np.exp(np.nanpercentile(cols, 40)))
        lat = max(0.12, 0.6 * dn * math.tan(math.radians(FOV) / 2))
        yaw = math.degrees(math.asin(min(1.0, lat / zc)))
        log(f'orbit {"right" if right else "left"}: nearest wall {dn:.2f} m -> {min(most, yaw):.1f} deg')
        return max(6.0, min(most, yaw))
    def orbit(name, yaw, pitch, dist_scale=1.0, target=None):
        target = Vector(target) if target else piv
        v = Vector((0, 0, zc * dist_scale))
        v.rotate(Euler((math.radians(-pitch), math.radians(yaw), 0), 'XYZ'))
        return camera(name, target + v, target, fov=FOV, up=(0, 1, 0))
    fx, fy = int(FOCUS[0] * W), int(FOCUS[1] * H)
    zf = float(np.exp(np.nanmedian(L[max(0, fy - 4):fy + 5, max(0, fx - 4):fx + 5])))
    fp = Vector(((fx + 0.5 - W / 2) / f * zf, -(fy + 0.5 - H / 2) / f * zf, -zf))
    cams = {
        'front': camera('front', (0, 0, 0), rot_identity=True, fov=FOV),
        'orbitL': orbit('orbitL', -side_yaw(0), 4),
        'orbitR': orbit('orbitR', side_yaw(1), 3),
        'grazing': orbit('grazing', 35, 8),
        'closeup': camera('closeup', fp * 0.45 + Vector((0.12 * zf, 0.08 * zf, 0)), fp, fov=FOV, up=(0, 1, 0)),
    }
    # lights for the relit shot (off in the photo-lit shots)
    ld = bpy.data.lights.new('Relight', 'AREA'); ld.energy = 40 * zc * zc; ld.size = 0.6 * zc; ld.color = (1.0, 0.82, 0.62)
    lo = bpy.data.objects.new('Relight', ld); sc.collection.objects.link(lo)
    lo.location = piv + Vector((-0.55 * zc, 0.35 * zc, 0.25 * zc))
    lo.rotation_mode = 'QUATERNION'; lo.rotation_quaternion = (piv + Vector((0.3 * zc, -0.3 * zc, -0.4 * zc)) - lo.location).to_track_quat('-Z', 'Y')
    mix = mat.node_tree.nodes['RelitMix']
    def look(relit, points):
        mix.inputs[0].default_value = 1.0 if relit else 0.0
        lo.hide_render = not relit
        sc.world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.4 if relit else 1.0
        for o in objs: o.hide_render = points
        for o in pts: o.hide_render = not points
    look(False, False)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, NAME + '.blend'))
    for k in ('front', 'grazing', 'closeup', 'orbitL', 'orbitR'):
        render(cams[k], f'{NAME}_{k}.png')
    look(True, False); render(cams['orbitL'], f'{NAME}_relit.png')
    look(False, True); render(cams['orbitR'], f'{NAME}_points.png')
    look(False, False)

def make_layer(name, L, include, col, n, alt, breaks, f):
    H, W = L.shape; bR, bD = breaks
    ok = ~np.isnan(L)
    if include is not None: ok &= include
    cutX = bR & np.concatenate([np.ones((H, 1), bool), bR[:, :-1]], 1)
    cutY = bD & np.concatenate([np.ones((1, W), bool), bD[:-1]], 0)
    xx = np.arange(W)[None, :]; yy = np.arange(H)[:, None]
    stray = (cutX & (xx > 0) & (xx < W - 1)) | (cutY & (yy > 0) & (yy < H - 1))
    ok &= ~stray
    idx = np.full(H * W, -1, np.int64); idx[ok.ravel()] = np.arange(ok.sum())
    d = np.exp(L)
    X = (np.arange(W) + 0.5 - W / 2)[None, :] / f * d; Y = -(np.arange(H) + 0.5 - H / 2)[:, None] / f * d
    pos = np.stack([X, Y, -d], -1).reshape(-1, 3)[ok.ravel()].astype(np.float32)
    a = np.arange(H * W).reshape(H, W)[:-1, :-1].ravel(); b = a + 1; c = a + W; dd = c + 1
    ia, ib, ic, idd = idx[a], idx[b], idx[c], idx[dd]
    bRf, bDf = bR.ravel(), bD.ravel()
    t1 = (ia >= 0) & (ib >= 0) & (ic >= 0) & ~bRf[a] & ~bDf[a]
    t2 = (ib >= 0) & (ic >= 0) & (idd >= 0) & ~bRf[c] & ~bDf[b]
    tris = np.concatenate([np.stack([ia, ib, ic], 1)[t1], np.stack([ib, idd, ic], 1)[t2]]).astype(np.int32)
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(pos)); me.vertices.foreach_set('co', pos.ravel())
    me.loops.add(len(tris) * 3); me.loops.foreach_set('vertex_index', tris.ravel())
    me.polygons.add(len(tris)); me.polygons.foreach_set('loop_start', np.arange(len(tris), dtype=np.int32) * 3)
    me.update(calc_edges=True); me.validate(verbose=False)
    cA = me.attributes.new('col', 'FLOAT_COLOR', 'POINT')
    rgba = np.ones((ok.sum(), 4), np.float32); rgba[:, :3] = col.reshape(-1, 3)[ok.ravel()]
    cA.data.foreach_set('color', rgba.ravel())
    nA = me.attributes.new('nrm', 'FLOAT_VECTOR', 'POINT'); nA.data.foreach_set('vector', n.reshape(-1, 3)[ok.ravel()].astype(np.float32).ravel())
    aA = me.attributes.new('alt', 'FLOAT', 'POINT')
    aA.data.foreach_set('value', (alt.ravel()[ok.ravel()] if alt is not None else np.zeros(ok.sum())).astype(np.float32))
    rA = me.attributes.new('rad', 'FLOAT', 'POINT'); rA.data.foreach_set('value', (d.ravel()[ok.ravel()] / f * 0.75).astype(np.float32))
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    log(f'{name}: {len(pos):,} vertices, {len(tris):,} triangles')
    return ob

def scene_material():
    mat = bpy.data.materials.new('DepthStage'); mat.use_nodes = True; nt = mat.node_tree; nt.nodes.clear()
    out = node(nt, 'ShaderNodeOutputMaterial', 900, 0)
    ca = node(nt, 'ShaderNodeAttribute', -600, 200, attribute_name='col')
    na = node(nt, 'ShaderNodeAttribute', -600, -100, attribute_name='nrm')
    aa = node(nt, 'ShaderNodeAttribute', -600, -300, attribute_name='alt')
    geo = node(nt, 'ShaderNodeNewGeometry', -600, -500)
    nmix = node(nt, 'ShaderNodeMix', -300, -200, data_type='VECTOR')
    nt.links.new(aa.outputs['Fac'], nmix.inputs['Factor']); nt.links.new(na.outputs['Vector'], nmix.inputs[4]); nt.links.new(geo.outputs['Normal'], nmix.inputs[5])
    em = node(nt, 'ShaderNodeEmission', 0, 300); nt.links.new(ca.outputs['Color'], em.inputs['Color'])
    bsdf = node(nt, 'ShaderNodeBsdfPrincipled', 0, 0)
    bsdf.inputs['Roughness'].default_value = 0.6
    nt.links.new(ca.outputs['Color'], bsdf.inputs['Base Color']); nt.links.new(nmix.outputs[1], bsdf.inputs['Normal'])
    mix = node(nt, 'ShaderNodeMixShader', 500, 100); mix.name = 'RelitMix'
    nt.links.new(em.outputs[0], mix.inputs[1]); nt.links.new(bsdf.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs['Surface'])
    return mat

def points_group(mat):
    g = bpy.data.node_groups.new('ToPoints', 'GeometryNodeTree')
    g.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    g.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    gi = g.nodes.new('NodeGroupInput'); go = g.nodes.new('NodeGroupOutput')
    m2p = g.nodes.new('GeometryNodeMeshToPoints')
    ra = g.nodes.new('GeometryNodeInputNamedAttribute'); ra.data_type = 'FLOAT'; ra.inputs['Name'].default_value = 'rad'
    sm = g.nodes.new('GeometryNodeSetMaterial'); sm.inputs['Material'].default_value = mat
    g.links.new(gi.outputs[0], m2p.inputs['Mesh']); g.links.new(ra.outputs['Attribute'], m2p.inputs['Radius'])
    g.links.new(m2p.outputs[0], sm.inputs[0]); g.links.new(sm.outputs[0], go.inputs[0])
    return g

if MODE == 'material': material_mode()
else: scene_mode()
log('done')
