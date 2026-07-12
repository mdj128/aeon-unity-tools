# hp_to_lp_bake.py — Convert AI-generated high-poly meshes to game-ready low-poly.
#
# Pipeline (developed on the WhiteOrchard stone church, ~1.9M tris -> 39k):
#   1. Copy the source, voxel-remesh it to fuse the messy overlapping shells
#      (AI meshes are full of thin flaps and interpenetrating pieces that
#      decimate badly on their own).
#   2. Drop tiny loose debris shells.
#   3. Decimate to a prepass count, delete faces no ray from outside can see
#      (AI meshes carry sealed interior geometry that wastes budget), then
#      decimate to the target triangle count. Optional Quadriflow retopo.
#   4. Weld/dissolve cleanup, uniform smooth shading (hard/split normals
#      corrupt cage baking at edges).
#   5. Smart UV Project + tight pack. (Seam-based unwrap FAILS on remeshed
#      surfaces - the solver collapses large non-developable islands.)
#   6. Bake color + tangent normal from the original, selected-to-active:
#      a tight-ray pass for accuracy, then a long-ray fallback pass, and
#      missed texels (black) are filled from the fallback via numpy.
#      Optional AO bake multiplied into the base color.
#   7. Build a _LOD0.._LODn chain (decimated copies of the LP; UVs survive
#      collapse decimation, so every LOD shares the same baked textures).
#      Unity auto-builds a LODGroup from the name suffixes.
#   8. Optional GLB export with textures downscaled at export time (the
#      full-res bake stays packed in the .blend).
#
# Modes:
#   - Default: each selected mesh becomes its own LP + LODs + material.
#   - ATLAS_MODE: ALL selected meshes share one UV layout, one material and
#     one texture set (and one GLB) - fewer materials/draw calls in engine.
#     TARGET_TRIS still applies PER OBJECT; lower it for prop atlases.
#   - QUAD_MODE: Quadriflow retopo instead of triangle decimation. Cleaner
#     topology for editing/deforming, but loses sharp features; off for
#     static buildings.
#
# Usage: open in Blender's Text Editor, select one or more high-poly mesh
# objects, Run Script. Each source gets a "<name>" root empty parenting
# "<name>_LOD0..n" meshes with a baked material (Unity builds a LODGroup
# from this on import); the source is hidden (not deleted). Save the .blend
# afterwards - baked images are packed into the file.
#
# Hard-won gotchas encoded below:
#   - Do NOT separate/join the source before remeshing (breaks the remesher's
#     signed-distance field; ground/base sheets also help seal the volume).
#   - The copied object inherits hide_render; baking fails on a
#     render-disabled target.
#   - The image node to bake into must be selected AND active in the LP
#     material's node tree.
#   - In ATLAS_MODE bakes accumulate with use_clear=False; the bake margin
#     is kept smaller than the UV pack margin so one object's margin
#     dilation cannot stomp another object's islands.

import bpy
import bmesh
import math
import os
import re
import time
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# ---------------------------------------------------------------- config ---
TARGET_TRIS = 39000        # triangle budget for each low-poly (per object)
TEX_COLOR = 8192           # baked base-color resolution
TEX_NORMAL = 8192          # baked normal-map resolution
VOXEL_REL = 0.0015         # remesh voxel size as fraction of max dimension
MIN_SHELL_FACES = 500      # post-remesh loose shells below this are debris
BAKE_SAMPLES = 4           # color/normal bakes need very few samples
SMOOTH_ANGLE_UV = 66       # smart-project angle limit (degrees)
# Ray distances as fractions of the object's max dimension. Tight pass hits
# the true outer surface; far pass is the fallback for deep recesses.
EXT_TIGHT, RAY_TIGHT = 0.013, 0.029
EXT_FAR, RAY_FAR = 0.020, 0.092

# --- LOD chain (improvement: in-engine performance at distance) -------------
LOD_TARGETS = [15000, 5000, 1500]   # LOD1..n tri budgets; [] = single _LP only

# --- hidden-surface removal (improvement: spend budget on visible faces) ----
REMOVE_HIDDEN = True
HIDDEN_PREPASS_TRIS = 120000  # cull at this density, then decimate to target
HIDDEN_RAYS = 32              # escape-ray directions tested per face
HIDDEN_GROW = 2               # dilate the visible set N rings (safety)
HIDDEN_MAX_FRAC = 0.6         # abort cull if it wants more than this

# --- post-decimate cleanup (improvement: kill slivers/degenerates) ----------
CLEANUP_PASS = True
CLEAN_DISSOLVE_DEG = 1.0      # limited-dissolve angle for coplanar slivers

# --- ambient occlusion (improvement: grounded look without extra texture) ---
BAKE_AO = True
AO_STRENGTH = 0.5             # 0..1 multiply into base color
AO_SAMPLES = 16
TEX_AO = 2048                 # AO is low-frequency; baked small, upscaled
AO_DIST_REL = 0.10            # AO ray distance as fraction of max dimension

# --- topology / texture-sharing modes ---------------------------------------
QUAD_MODE = False             # Quadriflow retopo (see header notes)
ATLAS_MODE = False            # all selected objects share one texture set
ATLAS_NAME = "Atlas"          # group name for images/material/GLB in atlas

# --- GLB export (improvement: engine-ready files, sane sizes) ---------------
EXPORT_DIR = None             # e.g. r"C:\Users\mdj12\Downloads\lowpoly"; None = skip
EXPORT_TEX_COLOR = 4096       # export-time downscale; None keeps bake size
EXPORT_TEX_NORMAL = 4096
EXPORT_COLOR_JPEG = True      # JPEG base color inside the GLB (normal stays PNG)
JPEG_QUALITY = 92
# ----------------------------------------------------------------------------

SKIP_RE = re.compile(r"_(LP|LOD\d+)(\.\d+)?$")


def log(msg):
    print(f"[hp_to_lp] {msg}")


def tri_count(obj):
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


def enable_cycles_gpu(scene):
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = BAKE_SAMPLES
    try:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        for backend in ('OPTIX', 'CUDA', 'HIP', 'METAL', 'ONEAPI'):
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                if any(d.type != 'CPU' for d in prefs.devices):
                    for d in prefs.devices:
                        d.use = True
                    scene.cycles.device = 'GPU'
                    log(f"GPU baking via {backend}")
                    return
            except Exception:
                continue
    except Exception:
        pass
    scene.cycles.device = 'CPU'
    log("no GPU backend found, baking on CPU (slow)")


def solo_select(*objs, active=None):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = active or objs[0]


def new_image(name, size, colorspace):
    old = bpy.data.images.get(name)
    if old:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(name, size, size, alpha=False)
    img.colorspace_settings.name = colorspace
    return img


def make_lp_material(group, col_img, nrm_img):
    mat = bpy.data.materials.get(group + "_Mat")
    if mat:
        bpy.data.materials.remove(mat)
    mat = bpy.data.materials.new(group + "_Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs['Roughness'].default_value = 0.9
    tex_col = nt.nodes.new('ShaderNodeTexImage')
    tex_col.image = col_img
    tex_col.location = (-500, 300)
    nt.links.new(tex_col.outputs['Color'], bsdf.inputs['Base Color'])
    tex_nrm = nt.nodes.new('ShaderNodeTexImage')
    tex_nrm.image = nrm_img
    tex_nrm.location = (-700, -100)
    nmap = nt.nodes.new('ShaderNodeNormalMap')
    nmap.location = (-350, -100)
    nt.links.new(tex_nrm.outputs['Color'], nmap.inputs['Color'])
    nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    return mat, tex_col, tex_nrm


def bake_into(nt, node, bake_type, ext, ray):
    for n in nt.nodes:
        n.select = False
    node.select = True
    nt.nodes.active = node
    # use_clear=False everywhere: images start black, and in ATLAS_MODE
    # successive objects must accumulate into the shared image.
    kwargs = dict(use_selected_to_active=True, cage_extrusion=ext,
                  max_ray_distance=ray, use_clear=False)
    if bake_type == 'DIFFUSE':
        bpy.ops.object.bake(type='DIFFUSE', pass_filter={'COLOR'}, **kwargs)
    elif bake_type == 'NORMAL':
        bpy.ops.object.bake(type='NORMAL', normal_space='TANGENT', **kwargs)
    else:
        bpy.ops.object.bake(type='AO', **kwargs)


def composite_misses(main_img, fallback_img, is_normal, fill=None):
    """Fill texels the tight bake missed (left black) from the fallback bake;
    texels missed by both get `fill` (if given)."""
    w, h = main_img.size
    a = np.empty(w * h * 4, dtype=np.float32)
    b = np.empty(w * h * 4, dtype=np.float32)
    main_img.pixels.foreach_get(a)
    fallback_img.pixels.foreach_get(b)
    a4, b4 = a.reshape(-1, 4), b.reshape(-1, 4)
    if is_normal:
        miss = a4[:, 2] < 0.1           # valid tangent normals have blue >= ~0.2
        a4[miss] = b4[miss]
        still = miss & (b4[:, 2] < 0.1)
    else:
        miss = np.all(a4[:, :3] < 0.004, axis=1)
        a4[miss] = b4[miss]
        still = miss & np.all(b4[:, :3] < 0.004, axis=1)
    if fill is not None:
        a4[still] = fill
    main_img.pixels.foreach_set(a)
    return int(miss.sum())


def apply_ao(col_img, ao_img, strength):
    """Multiply baked AO into the base color (lerp toward occluded)."""
    if ao_img.size[0] != col_img.size[0]:
        ao_img.scale(col_img.size[0], col_img.size[1])
    n = col_img.size[0] * col_img.size[1] * 4
    a = np.empty(n, dtype=np.float32)
    o = np.empty(n, dtype=np.float32)
    col_img.pixels.foreach_get(a)
    ao_img.pixels.foreach_get(o)
    a4, o4 = a.reshape(-1, 4), o.reshape(-1, 4)
    a4[:, :3] *= (1.0 - strength) + strength * o4[:, :1]
    col_img.pixels.foreach_set(a)


def _sphere_dirs(n):
    """Fibonacci-distributed unit directions."""
    ga = math.pi * (3.0 - math.sqrt(5.0))
    dirs = []
    for i in range(n):
        z = 1.0 - 2.0 * (i + 0.5) / n
        r = math.sqrt(max(0.0, 1.0 - z * z))
        dirs.append(Vector((r * math.cos(ga * i), r * math.sin(ga * i), z)))
    return dirs


def remove_hidden_faces(lp, max_dim, voxel_size):
    """Delete faces no ray can escape from (sealed interiors, enclosed
    volumes). Conservative: any single escaping ray keeps a face, and the
    visible set is dilated HIDDEN_GROW rings so recesses keep their rims."""
    t0 = time.time()
    bm = bmesh.new()
    bm.from_mesh(lp.data)
    bm.faces.ensure_lookup_table()
    tree = BVHTree.FromBMesh(bm)
    eps = 0.3 * voxel_size          # stay inside the thinnest remeshed wall
    reach = 4.0 * max_dim
    dirs = _sphere_dirs(HIDDEN_RAYS)
    vis = [False] * len(bm.faces)
    for f in bm.faces:
        nrm = f.normal
        if nrm.length_squared < 0.5:
            vis[f.index] = True
            continue
        origin = f.calc_center_median() + nrm * eps
        for d in dirs:
            if nrm.dot(d) < 0.15:   # skip grazing rays (self-hits)
                continue
            if tree.ray_cast(origin, d, reach)[0] is None:
                vis[f.index] = True
                break
    for _ in range(HIDDEN_GROW):
        grown = list(vis)
        for f in bm.faces:
            if not vis[f.index]:
                for v in f.verts:
                    if any(vis[g.index] for g in v.link_faces):
                        grown[f.index] = True
                        break
        vis = grown
    hidden = [f for f in bm.faces if not vis[f.index]]
    frac = len(hidden) / max(1, len(bm.faces))
    if hidden and frac <= HIDDEN_MAX_FRAC:
        bmesh.ops.delete(bm, geom=hidden, context='FACES')
        bm.to_mesh(lp.data)
        lp.data.update()
        log(f"hidden-surface cull removed {len(hidden)} faces "
            f"({frac:.0%}) in {time.time() - t0:.0f}s")
    elif frac > HIDDEN_MAX_FRAC:
        log(f"hidden cull wanted {frac:.0%} of faces - skipped as unsafe")
    else:
        log("hidden cull found nothing to remove")
    bm.free()


def cleanup_mesh(lp, max_dim):
    """Weld coincident verts, drop degenerates, dissolve coplanar slivers."""
    before = tri_count(lp)
    bm = bmesh.new()
    bm.from_mesh(lp.data)
    weld = 1e-5 * max_dim
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=weld)
    bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(CLEAN_DISSOLVE_DEG),
                             verts=bm.verts, edges=bm.edges)
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if ngons:                       # dissolve ngons can be concave; retriangulate
        bmesh.ops.triangulate(bm, faces=ngons)
    bm.to_mesh(lp.data)
    lp.data.update()
    bm.free()
    log(f"cleanup pass: {before} -> {tri_count(lp)} tris")


def decimate_to(obj, target):
    tris = tri_count(obj)
    if tris <= target:
        return
    solo_select(obj)
    mod = obj.modifiers.new("Decimate", 'DECIMATE')
    mod.ratio = target / tris
    bpy.ops.object.modifier_apply(modifier=mod.name)


def build_lp_geometry(src):
    """Copy + remesh + cull + decimate + cleanup + smooth + per-object UVs.
    Returns (lp, base, max_dim). UV islands are NOT packed here - packing
    happens per group so ATLAS_MODE can pack across objects."""
    scene = bpy.context.scene
    base = src.name[:40]
    max_dim = max(src.dimensions)
    log(f"=== {src.name}: {len(src.data.polygons)} faces, max_dim {max_dim:.2f}m ===")

    # --- copy + voxel remesh (fuses shells into one clean surface) ----------
    lp = src.copy()
    lp.data = src.data.copy()
    lp.name = base + "_LP"
    lp.data.name = base + "_LP"
    lp.hide_render = False          # copies inherit this; baking needs it off
    lp.hide_set(False)
    scene.collection.objects.link(lp)
    solo_select(lp)
    mod = lp.modifiers.new("Remesh", 'REMESH')
    mod.mode = 'VOXEL'
    voxel = max(0.0008, VOXEL_REL * max_dim)
    mod.voxel_size = voxel
    bpy.ops.object.modifier_apply(modifier=mod.name)
    log(f"remeshed to {len(lp.data.polygons)} faces")

    # --- drop tiny loose debris shells ---------------------------------------
    pre = set(scene.objects)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.separate(type='LOOSE')
    bpy.ops.object.mode_set(mode='OBJECT')
    shells = [o for o in scene.objects if o not in pre] + [lp]
    keep = [o for o in shells if len(o.data.polygons) >= MIN_SHELL_FACES]
    for o in shells:
        if o not in keep:
            bpy.data.objects.remove(o, do_unlink=True)
    lp = lp if lp in keep else max(keep, key=lambda o: len(o.data.polygons))
    lp.name = base + "_LP"
    lp.data.name = base + "_LP"
    if len(keep) > 1:
        solo_select(*keep, active=lp)
        bpy.ops.object.join()       # joining REMESHED shells is safe
    log(f"kept {len(keep)} shell(s), {len(lp.data.polygons)} faces")

    # --- topology: prepass -> (quadriflow) -> hidden cull -> final budget ----
    if QUAD_MODE:
        decimate_to(lp, HIDDEN_PREPASS_TRIS)
        try:
            solo_select(lp)
            bpy.ops.object.quadriflow_remesh(target_faces=TARGET_TRIS // 2,
                                             use_mesh_symmetry=False,
                                             mode='FACES')
            log(f"quadriflow retopo -> {len(lp.data.polygons)} quads")
        except Exception as e:
            log(f"quadriflow failed ({e}); falling back to decimate")
            decimate_to(lp, TARGET_TRIS)
        if REMOVE_HIDDEN:
            remove_hidden_faces(lp, max_dim, voxel)
    else:
        if REMOVE_HIDDEN:
            decimate_to(lp, HIDDEN_PREPASS_TRIS)
            remove_hidden_faces(lp, max_dim, voxel)
        decimate_to(lp, TARGET_TRIS)
        if CLEANUP_PASS:
            cleanup_mesh(lp, max_dim)
    log(f"final geometry: {tri_count(lp)} tris")

    # --- uniform smooth shading (bake-safe normals) --------------------------
    for p in lp.data.polygons:
        p.use_smooth = True
    for e in lp.data.edges:
        e.use_edge_sharp = False
        e.use_seam = False

    # --- fresh UVs: smart project (packed later, per group) ------------------
    solo_select(lp)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(SMOOTH_ANGLE_UV),
                             island_margin=0.0003)
    bpy.ops.object.mode_set(mode='OBJECT')
    return lp, base, max_dim


def pack_uvs(lps, margin):
    """Pack islands into 0-1 across ALL given objects (multi-object edit)."""
    solo_select(*lps, active=lps[0])
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.select_all(action='SELECT')
    bpy.ops.uv.pack_islands(rotate=True, margin=margin)
    bpy.ops.object.mode_set(mode='OBJECT')


def make_lods(lp, base):
    """Rename lp to _LOD0 and build decimated _LOD1.. copies. Collapse
    decimation preserves the UV layout, so all LODs share the baked maps."""
    if not LOD_TARGETS:
        return [lp]
    scene = bpy.context.scene
    lp.name = base + "_LOD0"
    lp.data.name = base + "_LOD0"
    lods = [lp]
    tris0 = tri_count(lp)
    for i, target in enumerate(
            [t for t in LOD_TARGETS if t < tris0], start=1):
        d = lp.copy()
        d.data = lp.data.copy()
        d.name = f"{base}_LOD{i}"
        d.data.name = d.name
        scene.collection.objects.link(d)
        decimate_to(d, target)
        lods.append(d)
    log("LOD chain: " + ", ".join(f"{o.name.rsplit('_', 1)[1]}={tri_count(o)}"
                                  for o in lods))
    return lods


def _export_image(img, size, fmt, path, quality=0):
    """Save a (possibly downscaled) copy to disk and load it back as a
    FILE-source image, so the glTF exporter embeds those exact bytes."""
    c = img.copy()
    if size and 0 < size < c.size[0]:
        c.scale(size, size)
    c.file_format = fmt
    c.save(filepath=path, quality=quality)
    bpy.data.images.remove(c)
    out = bpy.data.images.load(path, check_existing=False)
    out.colorspace_settings.name = img.colorspace_settings.name
    return out


def export_glb(group, lods, tex_col, tex_nrm):
    os.makedirs(EXPORT_DIR, exist_ok=True)
    tmp = bpy.app.tempdir or EXPORT_DIR
    col, nrm = tex_col.image, tex_nrm.image
    col_ext = ".jpg" if EXPORT_COLOR_JPEG else ".png"
    col_e = _export_image(col, EXPORT_TEX_COLOR,
                          'JPEG' if EXPORT_COLOR_JPEG else 'PNG',
                          os.path.join(tmp, group + "_col_exp" + col_ext),
                          JPEG_QUALITY)
    nrm_e = _export_image(nrm, EXPORT_TEX_NORMAL, 'PNG',
                          os.path.join(tmp, group + "_nrm_exp.png"))
    tex_col.image, tex_nrm.image = col_e, nrm_e
    try:
        solo_select(*lods)
        path = os.path.join(EXPORT_DIR, group + ".glb")
        bpy.ops.export_scene.gltf(filepath=path, export_format='GLB',
                                  use_selection=True,
                                  export_image_format='AUTO')
        log(f"exported {path} ({os.path.getsize(path) / 1e6:.1f} MB)")
    finally:
        tex_col.image, tex_nrm.image = col, nrm
        bpy.data.images.remove(col_e)
        bpy.data.images.remove(nrm_e)


def process_group(sources, group):
    """Build LPs for all sources and bake them into ONE texture set named
    after `group`. A single source is just a group of one."""
    t_start = time.time()
    scene = bpy.context.scene
    pairs = [build_lp_geometry(src) for src in sources]   # (lp, base, dim)
    atlas = len(pairs) > 1
    pack_uvs([lp for lp, _, _ in pairs], margin=0.003 if atlas else 0.001)

    # --- shared material + images -------------------------------------------
    col_img = new_image(group + "_BaseColor", TEX_COLOR, 'sRGB')
    nrm_img = new_image(group + "_Normal", TEX_NORMAL, 'Non-Color')
    mat, tex_col, tex_nrm = make_lp_material(group, col_img, nrm_img)
    for lp, _, _ in pairs:
        lp.data.materials.clear()
        lp.data.materials.append(mat)
    nt = mat.node_tree

    # margin must stay below the pack margin in atlas mode (see header)
    scene.render.bake.margin = TEX_COLOR // (512 if atlas else 256)
    try:
        scene.render.bake.margin_type = 'ADJACENT_FACES'
    except Exception:
        pass

    saved_vis = [(src.hide_get(), src.hide_render) for src in sources]
    for src in sources:
        src.hide_set(False)
        src.hide_render = False

    # --- bake: tight pass, then long-ray fallback, composite the misses ------
    fb_col = new_image("_fb_col", TEX_COLOR, 'sRGB')
    fb_nrm = new_image("_fb_nrm", TEX_NORMAL, 'Non-Color')
    scratch = nt.nodes.new('ShaderNodeTexImage')
    t0 = time.time()
    for (lp, _, dim), src in zip(pairs, sources):
        solo_select(src, lp, active=lp)
        bake_into(nt, tex_col, 'DIFFUSE', EXT_TIGHT * dim, RAY_TIGHT * dim)
        bake_into(nt, tex_nrm, 'NORMAL', EXT_TIGHT * dim, RAY_TIGHT * dim)
    log(f"tight bakes done in {time.time() - t0:.0f}s")
    t0 = time.time()
    for (lp, _, dim), src in zip(pairs, sources):
        solo_select(src, lp, active=lp)
        scratch.image = fb_col
        bake_into(nt, scratch, 'DIFFUSE', EXT_FAR * dim, RAY_FAR * dim)
        scratch.image = fb_nrm
        bake_into(nt, scratch, 'NORMAL', EXT_FAR * dim, RAY_FAR * dim)
    filled_c = composite_misses(col_img, fb_col, is_normal=False)
    filled_n = composite_misses(nrm_img, fb_nrm, is_normal=True,
                                fill=[0.5, 0.5, 1.0, 1.0])  # neutral, not black
    bpy.data.images.remove(fb_col)
    bpy.data.images.remove(fb_nrm)
    log(f"fallback bakes + composite in {time.time() - t0:.0f}s "
        f"(filled {filled_c} color / {filled_n} normal texels)")

    # --- AO baked small, upscaled, multiplied into base color ----------------
    if BAKE_AO and AO_STRENGTH > 0:
        t0 = time.time()
        ao_img = new_image("_ao", TEX_AO, 'Non-Color')
        fb_ao = new_image("_fb_ao", TEX_AO, 'Non-Color')
        scene.cycles.samples = AO_SAMPLES
        for (lp, _, dim), src in zip(pairs, sources):
            try:
                scene.world.light_settings.distance = AO_DIST_REL * dim
            except Exception:
                pass
            solo_select(src, lp, active=lp)
            scratch.image = ao_img
            bake_into(nt, scratch, 'AO', EXT_TIGHT * dim, RAY_TIGHT * dim)
            scratch.image = fb_ao
            bake_into(nt, scratch, 'AO', EXT_FAR * dim, RAY_FAR * dim)
        scene.cycles.samples = BAKE_SAMPLES
        composite_misses(ao_img, fb_ao, is_normal=False, fill=[1, 1, 1, 1])
        apply_ao(col_img, ao_img, AO_STRENGTH)
        bpy.data.images.remove(ao_img)
        bpy.data.images.remove(fb_ao)
        log(f"AO baked + applied in {time.time() - t0:.0f}s")

    nt.nodes.remove(scratch)
    col_img.pack()
    nrm_img.pack()

    # --- tidy sources, build LODs, export ------------------------------------
    for src, (was_hidden, was_norender) in zip(sources, saved_vis):
        src.hide_render = was_norender
        src.hide_set(True)          # keep the high-poly, hidden
    roots, all_lods = [], []
    for lp, base, _ in pairs:
        lods = make_lods(lp, base)
        # root empty per building: Unity's importer turns <base> with
        # <base>_LOD0..n children into a prefab with an automatic LODGroup
        root = bpy.data.objects.new(base, None)
        root.empty_display_size = 0.3
        scene.collection.objects.link(root)
        for o in lods:
            o.parent = root
        roots.append(root)
        all_lods += lods
    if EXPORT_DIR:
        export_glb(group, roots + all_lods, tex_col, tex_nrm)
    solo_select(*all_lods, active=all_lods[0])
    log(f"=== {group} finished in {time.time() - t_start:.0f}s ===")
    return all_lods


def main():
    sources = [o for o in bpy.context.selected_objects
               if o.type == 'MESH' and not SKIP_RE.search(o.name)]
    if not sources:
        log("select at least one high-poly mesh object first")
        return
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    enable_cycles_gpu(bpy.context.scene)
    if ATLAS_MODE and len(sources) > 1:
        done = [o.name for o in process_group(sources, ATLAS_NAME)]
    else:
        done = []
        for src in sources:
            done += [o.name for o in process_group([src], src.name[:40])]
    log(f"all done: {done}  -- save the .blend to keep the packed textures!")


main()
