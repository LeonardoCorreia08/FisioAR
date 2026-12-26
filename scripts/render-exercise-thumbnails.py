import bpy
import math
import os
import re
from mathutils import Vector

ROOT = os.path.abspath(".")
INPUT_DIR = os.path.join(ROOT, "models", "exercises")
OUTPUT_DIR = os.path.join(ROOT, ".rendered", "exercises")
os.makedirs(OUTPUT_DIR, exist_ok=True)

EXERCISES = [
    ("back-squat", "Back squat", 0.68),
    ("bicycle-crunch", "Bicycle crunch", 0.42),
    ("burpee", "Burpee", 0.52),
    ("jumping-jacks", "Jumping jacks", 0.50),
    ("kettlebell-swing", "Kettlebell swing", 0.46),
    ("overhead-squat", "Overhead squat", 0.62),
    ("pike-walk", "Pike walk", 0.35),
    ("pistol", "Pistol", 0.62),
    ("plank", "Plank", 0.25),
    ("push-up", "Push up", 0.62),
    ("quick-steps", "Quick steps", 0.46),
    ("situps", "Situps", 0.58),
    ("start-bicycle-situp", "Start bicycle sit up", 0.40),
]

def normalize(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())

def material(name, color, metallic=0.0, roughness=0.7, emission=0.0):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    principled = mat.node_tree.nodes.get("Principled BSDF")
    principled.inputs["Base Color"].default_value = (*color, 1.0)
    principled.inputs["Metallic"].default_value = metallic
    principled.inputs["Roughness"].default_value = roughness
    if emission > 0:
        emission_color = principled.inputs.get("Emission Color") or principled.inputs.get("Emission")
        emission_strength = principled.inputs.get("Emission Strength")
        if emission_color:
            emission_color.default_value = (*color, 1.0)
        if emission_strength:
            emission_strength.default_value = emission
    return mat

def cube(name, location, scale, mat, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(mat)
    if bevel:
        mod = obj.modifiers.new("Soft edges", "BEVEL")
        mod.width = bevel
        mod.segments = 2
        obj.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
    return obj

def cylinder(name, location, radius, depth, mat, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=radius, depth=depth,
                                        location=location, rotation=rotation)
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(mat)
    return obj

def cylinder_along_axis(name, location, radius, depth, mat, axis):
    obj = cylinder(name, location, radius, depth, mat)
    direction = axis.normalized()
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(direction)
    return obj

def bone_world_point(armatures, bone_name, endpoint="head"):
    for armature in armatures:
        pose_bone = armature.pose.bones.get(bone_name)
        if pose_bone:
            local_point = pose_bone.tail if endpoint == "tail" else pose_bone.head
            return armature.matrix_world @ local_point
    raise RuntimeError("Rig bone not found for equipment placement: " + bone_name)

def create_barbell(center, axis, length, chrome, rubber, hubs):
    axis = axis.normalized()
    cylinder_along_axis("Olympic bar shaft", center, 0.029, length, chrome, axis)
    for side in (-1, 1):
        plate_position = center + axis * (side * (length * 0.405))
        cylinder_along_axis("Olympic bumper plate", plate_position, 0.19, 0.14, rubber, axis)
        cylinder_along_axis("Bumper plate hub", plate_position, 0.065, 0.155, hubs, axis)
        collar_position = center + axis * (side * (length * 0.305))
        cylinder_along_axis("Olympic bar collar", collar_position, 0.052, 0.075, chrome, axis)

def aim(obj, point):
    direction = Vector(point) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

def add_area_light(name, location, target, power, size, color):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = power
    data.shape = "DISK"
    data.size = size
    data.color = color
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    aim(obj, target)
    return obj

def render_one(exercise_id, animation_name, frame_fraction):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    source = os.path.join(INPUT_DIR, exercise_id + ".glb")
    if not os.path.isfile(source):
        raise RuntimeError("Missing GLB: " + source)

    bpy.ops.import_scene.gltf(filepath=source)
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    if not meshes or not armatures:
        raise RuntimeError(exercise_id + ": no skinned human mesh or armature found")

    action = next((a for a in bpy.data.actions if normalize(a.name) == normalize(animation_name)), None)
    if action is None:
        action = next(iter(bpy.data.actions), None)
    if action is None:
        raise RuntimeError(exercise_id + ": animation action not imported")

    for armature in armatures:
        armature.animation_data_create()
        armature.animation_data.action = action

    start, end = action.frame_range
    frame = int(round(start + (end - start) * frame_fraction))
    scene = bpy.context.scene
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()

    # Measure the posed, skinned vertices themselves. Object.bound_box is
    # often the bind-pose box and can leave animated feet/hands visibly hovering.
    bounds = []
    for obj in meshes:
        evaluated = obj.evaluated_get(depsgraph)
        evaluated_mesh = evaluated.to_mesh()
        try:
            matrix = evaluated.matrix_world
            for vertex in evaluated_mesh.vertices:
                bounds.append(matrix @ vertex.co)
        finally:
            evaluated.to_mesh_clear()
    if not bounds:
        raise RuntimeError(exercise_id + ": could not calculate posed model bounds")

    minimum = Vector((min(v.x for v in bounds), min(v.y for v in bounds), min(v.z for v in bounds)))
    maximum = Vector((max(v.x for v in bounds), max(v.y for v in bounds), max(v.z for v in bounds)))
    dimensions = maximum - minimum
    if dimensions.length < 0.1:
        raise RuntimeError(exercise_id + ": invalid model dimensions")

    # Translate the entire imported character hierarchy, not just the floor.
    # This makes the lowest deformed shoe/hand/toe vertex meet the turf surface.
    model_objects = set(meshes + armatures)
    model_roots = [obj for obj in model_objects if obj.parent not in model_objects]
    turf_top = 0.017
    vertical_shift = turf_top - minimum.z
    for root in model_roots:
        root.location.z += vertical_shift
    bpy.context.view_layer.update()

    # Recalculate the bounds after grounding; all props are positioned from
    # the updated world-space pose bones below.
    bounds = []
    for obj in meshes:
        evaluated = obj.evaluated_get(depsgraph)
        evaluated_mesh = evaluated.to_mesh()
        try:
            matrix = evaluated.matrix_world
            for vertex in evaluated_mesh.vertices:
                bounds.append(matrix @ vertex.co)
        finally:
            evaluated.to_mesh_clear()
    minimum = Vector((min(v.x for v in bounds), min(v.y for v in bounds), min(v.z for v in bounds)))
    maximum = Vector((max(v.x for v in bounds), max(v.y for v in bounds), max(v.z for v in bounds)))
    center = (minimum + maximum) * 0.5
    dimensions = maximum - minimum
    floor_z = 0.0
    print("GROUND", exercise_id, "min_z", round(minimum.z, 4), "floor_top", turf_top,
          "roots_shifted", len(model_roots))

    # Materials and an uncluttered, recognisable gym set.
    floor_mat = material("Rubber gym flooring", (0.075, 0.105, 0.12), roughness=0.92)
    wall_mat = material("Gym wall", (0.105, 0.145, 0.17), roughness=0.86)
    steel_mat = material("Gym steel", (0.045, 0.065, 0.075), metallic=0.72, roughness=0.36)
    turf_mat = material("Training turf", (0.035, 0.24, 0.13), roughness=0.95)
    glass_mat = material("Gym window glass", (0.12, 0.26, 0.31), metallic=0.18, roughness=0.25, emission=0.12)
    accent_mat = material("FisioAR teal accents", (0.12, 0.72, 0.64), metallic=0.35, roughness=0.38, emission=0.15)
    bar_chrome = material("Barbell chrome", (0.56, 0.64, 0.69), metallic=0.94, roughness=0.22)
    plate_rubber = material("Barbell bumper plates", (0.025, 0.035, 0.043), metallic=0.18, roughness=0.52)
    plate_ring = material("Bumper plate metal hubs", (0.38, 0.47, 0.52), metallic=0.92, roughness=0.25)
    kettlebell_mat = material("Kettlebell coated iron", (0.035, 0.075, 0.085), metallic=0.78, roughness=0.3)

    # Fixed, level gym floor; the avatar root hierarchy was already shifted
    # so the actual posed support point meets the turf at z=0.017.
    cube("Gym floor", (center.x, center.y, floor_z - 0.09), (14, 14, 0.18), floor_mat)
    cube("Training turf", (center.x, center.y - 0.05, floor_z + 0.008),
         (5.2, 8.5, 0.018), turf_mat)

    back_y = maximum.y + 2.6
    cube("Gym back wall", (center.x, back_y, center.z + 0.7), (14, 0.25, 7), wall_mat)
    for index, x_offset in enumerate((-4.0, -2.0, 0.0, 2.0, 4.0)):
        cube("Window panel " + str(index),
             (center.x + x_offset, back_y - 0.14, center.z + 1.65),
             (1.45, 0.06, 2.25), glass_mat, bevel=0.035)
    for x_offset in (-2.35, 2.35):
        x = center.x + x_offset
        cube("Rack upright", (x, maximum.y + 1.0, floor_z + 1.2),
             (0.12, 0.14, 2.4), steel_mat, bevel=0.025)
        cube("Rack base", (x, maximum.y + 1.0, floor_z + 0.12),
             (0.65, 0.9, 0.16), steel_mat, bevel=0.035)
    cube("Rack crossbar", (center.x, maximum.y + 1.0, floor_z + 2.25),
         (4.9, 0.14, 0.14), steel_mat, bevel=0.025)

    # Place equipment using the retargeted pose skeleton. This keeps the
    # bar in the athlete's hands/on the trapezius and the kettlebell in the grip.
    has_barbell = exercise_id in ("back-squat", "overhead-squat")
    bar_length = 0.0
    if exercise_id == "back-squat":
        left = bone_world_point(armatures, "LeftShoulder", "tail")
        right = bone_world_point(armatures, "RightShoulder", "tail")
        shoulder_axis = right - left
        bar_center = (left + right) * 0.5
        bar_center += Vector((0.0, 0.055, 0.045))
        bar_length = max(2.0, shoulder_axis.length + 1.45)
        create_barbell(bar_center, shoulder_axis, bar_length, bar_chrome, plate_rubber, plate_ring)

    elif exercise_id == "overhead-squat":
        left = bone_world_point(armatures, "LeftHand", "tail")
        right = bone_world_point(armatures, "RightHand", "tail")
        hand_axis = right - left
        bar_center = (left + right) * 0.5
        bar_center += Vector((0.0, -0.025, 0.0))
        bar_length = max(2.0, hand_axis.length + 1.4)
        create_barbell(bar_center, hand_axis, bar_length, bar_chrome, plate_rubber, plate_ring)

    if exercise_id == "kettlebell-swing":
        left = bone_world_point(armatures, "LeftHand", "tail")
        right = bone_world_point(armatures, "RightHand", "tail")
        hand_axis = right - left
        grip_center = (left + right) * 0.5
        bell_center = grip_center + Vector((0.0, -0.035, -0.17))

        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, radius=0.145,
                                             location=bell_center)
        bell = bpy.context.object
        bell.name = "Kettlebell weight"
        bell.data.materials.append(kettlebell_mat)

        # The loop handle sits directly in the palms; its plane faces the camera.
        handle_center = grip_center + Vector((0.0, -0.025, -0.015))
        bpy.ops.mesh.primitive_torus_add(major_segments=32, minor_segments=12,
                                         location=handle_center,
                                         major_radius=0.09, minor_radius=0.022,
                                         rotation=(math.pi / 2, 0, 0))
        handle = bpy.context.object
        handle.name = "Kettlebell handle"
        handle.data.materials.append(bar_chrome)
        for side in (-1, 1):
            cylinder("Kettlebell handle support",
                     (bell_center.x + side * 0.072, bell_center.y, bell_center.z + 0.11),
                     0.021, 0.095, bar_chrome)

    # Small, distant gym weights add context without competing with the movement.
    for side in (-1, 1):
        x = center.x + side * 3.45
        cylinder("Distant weight plate", (x, maximum.y + 0.72, floor_z + 0.16),
                 0.33, 0.11, steel_mat, rotation=(math.pi / 2, 0, 0))
        cylinder("Distant bar", (x, maximum.y + 0.72, floor_z + 0.16),
                 0.055, 0.85, accent_mat, rotation=(math.pi / 2, 0, 0))

    target = center.copy()
    target.z = floor_z + dimensions.z * 0.52
    camera_data = bpy.data.cameras.new("Exercise thumbnail camera")
    camera = bpy.data.objects.new("Exercise thumbnail camera", camera_data)
    bpy.context.collection.objects.link(camera)
    camera.location = target + Vector((dimensions.x * 0.30 + 2.4, -8.8, dimensions.z * 0.22 + 2.0))
    aim(camera, target)
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = max(dimensions.x * 1.35, dimensions.z * 1.55,
                                  dimensions.y * 1.12, 2.65 if has_barbell else 1.8,
                                  bar_length * 1.18 if has_barbell else 0.0)
    scene.camera = camera

    add_area_light("Large soft key", target + Vector((-3.5, -4.0, 6.0)), target, 1450, 5.0, (0.84, 0.92, 1.0))
    add_area_light("Front fill", target + Vector((4.5, -2.5, 3.3)), target, 850, 4.0, (0.68, 0.88, 1.0))
    add_area_light("Warm gym rim", target + Vector((0.0, 3.8, 5.0)), target, 1250, 3.0, (1.0, 0.76, 0.57))

    world = bpy.data.worlds.new("Gym ambient")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.12, 0.16, 0.19, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.45
    scene.world = world

    available_engines = scene.render.bl_rna.properties["engine"].enum_items.keys()
    engine = next((name for name in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "CYCLES") if name in available_engines), "BLENDER_WORKBENCH")
    scene.render.engine = engine
    if hasattr(scene, "eevee"):
        if hasattr(scene.eevee, "use_gtao"):
            scene.eevee.use_gtao = True
        if hasattr(scene.eevee, "gtao_distance"):
            scene.eevee.gtao_distance = 3
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = 8
        if hasattr(scene.eevee, "taa_samples"):
            scene.eevee.taa_samples = 8
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 960
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "Medium High Contrast"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    scene.camera.data.lens = 50
    scene.render.filepath = os.path.join(OUTPUT_DIR, exercise_id + ".png")
    bpy.ops.render.render(write_still=True)
    print("Rendered", exercise_id, "frame", frame, "size", tuple(round(v, 3) for v in dimensions))

for exercise_id, animation_name, fraction in EXERCISES:
    render_one(exercise_id, animation_name, fraction)

print("Rendered all", len(EXERCISES), "exercise stills.")
