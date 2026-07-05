# hp_to_lp_bake.py — Convert AI-generated high-poly meshes to game-ready low-poly.
#
# Pipeline (developed on the WhiteOrchard stone church, ~1.9M tris -> 39k):
#   1. Copy the source, voxel-remesh it to fuse the messy overlapping shells
#      (AI meshes are full of thin flaps and interpenetrating pieces that
#      decimate badly on their own).
#   2. Drop tiny loose debris shells.
#   3. Decimate to the target triangle count.
#   4. Uniform smooth shading (hard/split normals corrupt cage baking at edges).
#   5. Smart UV Project + tight pack. (Seam-based unwrap FAILS on remeshed
#      surfaces - the solver collapses large non-developable islands.)
#   6. Bake color + tangent normal from the original, selected-to-active:
#      a tight-ray pass for accuracy, then a long-ray fallback pass, and
#      missed texels (black) are filled from the fallback via numpy.
#
# Usage: open in Blender's Text Editor, select one or more high-poly mesh
# objects, Run Script. Each source gets a "<name>_LP" sibling with a baked
# material; the source is hidden (not deleted). Save the .blend afterwards -
# baked images are packed into the file.
#
# Hard-won gotchas encoded below:
#   - Do NOT separate/join the source before remeshing (breaks the remesher's
#     signed-distance field; ground/base sheets also help seal the volume).
#   - The copied object inherits hide_render; baking fails on a
#     render-disabled target.
#   - The image node to bake into must be selected AND active in the LP
#     material's node tree.

import bpy
import time
import math
import numpy as np

# ---------------------------------------------------------------- config ---
TARGET_TRIS = 39000        # triangle budget for each low-poly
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
# ----------------------------------------------------------------------------


def log(msg):
    print(f"[hp_to_lp] {msg}")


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


def make_lp_material(base_name, col_img, nrm_img):
    mat = bpy.data.materials.get(base_name + "_LP_Mat")
    if mat:
        bpy.data.materials.remove(mat)
    mat = bpy.data.materials.new(base_name + "_LP_Mat")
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
    kwargs = dict(use_selected_to_active=True, cage_extrusion=ext,
                  max_ray_distance=ray, use_clear=True)
    if bake_type == 'DIFFUSE':
        bpy.ops.object.bake(type='DIFFUSE', pass_filter={'COLOR'}, **kwargs)
    else:
        bpy.ops.object.bake(type='NORMAL', normal_space='TANGENT', **kwargs)


def composite_misses(main_img, fallback_img, is_normal):
    """Fill texels the tight bake missed (left black) from the fallback bake."""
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
        a4[still] = [0.5, 0.5, 1.0, 1.0]  # neutral normal, not black
    else:
        miss = np.all(a4[:, :3] < 0.004, axis=1)
        a4[miss] = b4[miss]
    main_img.pixels.foreach_set(a)
    return int(miss.sum())


def process(src):
    t_start = time.time()
    scene = bpy.context.scene
    base = src.name[:40]
    max_dim = max(src.dimensions)
    log(f"=== {src.name}: {len(src.data.polygons)} faces, max_dim {max_dim:.2f}m ===")

    # --- 1. copy + voxel remesh (fuses shells into one clean surface) -------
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
    mod.voxel_size = max(0.0008, VOXEL_REL * max_dim)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    log(f"remeshed to {len(lp.data.polygons)} faces")

    # --- 2. drop tiny loose debris shells -----------------------------------
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.separate(type='LOOSE')
    bpy.ops.object.mode_set(mode='OBJECT')
    shells = [o for o in scene.objects if o.name.startswith(lp.name)]
    keep = [o for o in shells if len(o.data.polygons) >= MIN_SHELL_FACES]
    for o in shells:
        if o not in keep:
            bpy.data.objects.remove(o, do_unlink=True)
    lp = bpy.data.objects[base + "_LP"] if (base + "_LP") in bpy.data.objects \
        else max(keep, key=lambda o: len(o.data.polygons))
    if len(keep) > 1:
        solo_select(*keep, active=lp)
        bpy.ops.object.join()       # joining REMESHED shells is safe
    log(f"kept {len(keep)} shell(s), {len(lp.data.polygons)} faces")

    # --- 3. decimate to budget ----------------------------------------------
    tris = sum(len(p.vertices) - 2 for p in lp.data.polygons)
    if tris > TARGET_TRIS:
        solo_select(lp)
        mod = lp.modifiers.new("Decimate", 'DECIMATE')
        mod.ratio = TARGET_TRIS / tris
        bpy.ops.object.modifier_apply(modifier=mod.name)
    log(f"decimated to {sum(len(p.vertices) - 2 for p in lp.data.polygons)} tris")

    # --- 4. uniform smooth shading (bake-safe normals) ----------------------
    for p in lp.data.polygons:
        p.use_smooth = True
    for e in lp.data.edges:
        e.use_edge_sharp = False
        e.use_seam = False

    # --- 5. fresh UVs: smart project + tight pack ---------------------------
    solo_select(lp)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(SMOOTH_ANGLE_UV),
                             island_margin=0.0003)
    bpy.ops.uv.select_all(action='SELECT')
    bpy.ops.uv.pack_islands(rotate=True, margin=0.001)
    bpy.ops.object.mode_set(mode='OBJECT')

    # --- 6. bake color + normal, tight pass then fallback composite ---------
    col_img = new_image(base + "_BaseColor", TEX_COLOR, 'sRGB')
    nrm_img = new_image(base + "_Normal", TEX_NORMAL, 'Non-Color')
    mat, tex_col, tex_nrm = make_lp_material(base, col_img, nrm_img)
    lp.data.materials.clear()
    lp.data.materials.append(mat)
    nt = mat.node_tree

    scene.render.bake.margin = max(16, TEX_COLOR // 256)
    try:
        scene.render.bake.margin_type = 'ADJACENT_FACES'
    except Exception:
        pass

    src_hidden, src_hide_render = src.hide_get(), src.hide_render
    src.hide_set(False)
    src.hide_render = False
    solo_select(src, lp, active=lp)

    ext_t, ray_t = EXT_TIGHT * max_dim, RAY_TIGHT * max_dim
    ext_f, ray_f = EXT_FAR * max_dim, RAY_FAR * max_dim
    t0 = time.time()
    bake_into(nt, tex_col, 'DIFFUSE', ext_t, ray_t)
    bake_into(nt, tex_nrm, 'NORMAL', ext_t, ray_t)
    log(f"tight bakes done in {time.time() - t0:.0f}s")

    fb_col = new_image("_fb_col", TEX_COLOR, 'sRGB')
    fb_nrm = new_image("_fb_nrm", TEX_NORMAL, 'Non-Color')
    scratch = nt.nodes.new('ShaderNodeTexImage')
    t0 = time.time()
    scratch.image = fb_col
    bake_into(nt, scratch, 'DIFFUSE', ext_f, ray_f)
    scratch.image = fb_nrm
    bake_into(nt, scratch, 'NORMAL', ext_f, ray_f)
    filled_c = composite_misses(col_img, fb_col, is_normal=False)
    filled_n = composite_misses(nrm_img, fb_nrm, is_normal=True)
    nt.nodes.remove(scratch)
    bpy.data.images.remove(fb_col)
    bpy.data.images.remove(fb_nrm)
    log(f"fallback bakes + composite in {time.time() - t0:.0f}s "
        f"(filled {filled_c} color / {filled_n} normal texels)")

    col_img.pack()
    nrm_img.pack()

    # --- tidy up -------------------------------------------------------------
    src.hide_render = src_hide_render
    src.hide_set(True)              # keep the high-poly, hidden
    solo_select(lp)
    log(f"=== {lp.name} finished in {time.time() - t_start:.0f}s ===")
    return lp


def main():
    sources = [o for o in bpy.context.selected_objects
               if o.type == 'MESH' and not o.name.endswith("_LP")]
    if not sources:
        log("select at least one high-poly mesh object first")
        return
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    enable_cycles_gpu(bpy.context.scene)
    done = [process(src).name for src in sources]
    log(f"all done: {done}  -- save the .blend to keep the packed textures!")


main()
