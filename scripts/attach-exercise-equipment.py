import bpy
import math
import os
import re
from mathutils import Vector

ROOT = os.path.abspath(".")
MODEL_DIR = os.path.join(ROOT, "models", "exercises")

SPECS = {
    "back-squat": {"animation": "Back squat", "fraction": 0.68, "equipment": "barbell"},
    "bicycle-crunch": {"animation": "Bicycle crunch", "fraction": 0.42, "equipment": None},
    "burpee": {"animation": "Burpee", "fraction": 0.52, "equipment": None},
    "jumping-jacks": {"animation": "Jumping jacks", "fraction": 0.50, "equipment": None},
    "kettlebell-swing": {"animation": "Kettlebell swing", "fraction": 0.46, "equipment": "kettlebell"},
    "overhead-squat": {"animation": "Overhead squat", "fraction": 0.62, "equipment": "overhead-barbell"},
    "pike-walk": {"animation": "Pike walk", "fraction": 0.35, "equipment": None},
    "pistol": {"animation": "Pistol", "fraction": 0.62, "equipment": None},
    "plank": {"animation": "Plank", "fraction": 0.25, "equipment": None},
    "push-up": {"animation": "Push up", "fraction": 0.62, "equipment": None},
    "quick-steps": {"animation": "Quick steps", "fraction": 0.46, "equipment": None},
    "situps": {"animation": "Situps", "fraction": 0.58, "equipment": None},
    "start-bicycle-situp": {"animation": "Start bicycle sit up", "fraction": 0.40, "equipment": None},
}
GROUND_HEIGHT = 0.0
ANCHOR_BONE = "FisioAR_EquipmentAnchor"

def normalize(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())

def make_material(name, color, metallic=0.0, roughness=0.45):
    existing = bpy.data.materials.get(name)
    if existing:
        return existing
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    return mat

def evaluated_min_z(meshes):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    values = []
    for obj in meshes:
        evaluated = obj.evaluated_get(depsgraph)
        evaluated_mesh = evaluated.to_mesh()
        try:
            matrix = evaluated.matrix_world
            values.extend((matrix @ vertex.co).z for vertex in evaluated_mesh.vertices)
        finally:
            evaluated.to_mesh_clear()
    if not values:
        raise RuntimeError("Não foi possível calcular o contato do modelo com o piso.")
    return min(values)

def world_bone_point(armature, bone_name, end="head"):
    bone = armature.pose.bones.get(bone_name)
    if bone is None:
        raise RuntimeError("Osso ausente no rig: " + bone_name)
    point = bone.tail if end == "tail" else bone.head
    return armature.matrix_world @ point

def world_bone_center(armature, bone_name):
    bone = armature.pose.bones.get(bone_name)
    if bone is None:
        raise RuntimeError("Osso ausente no rig: " + bone_name)
    return armature.matrix_world @ ((bone.head + bone.tail) * 0.5)


def action_curve_collections(action, armature):
    legacy_curves = getattr(action, "fcurves", None)
    if legacy_curves is not None:
        yield legacy_curves
        return

    animation_data = armature.animation_data
    action_slot = getattr(animation_data, "action_slot", None)
    seen = set()
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            slots = [action_slot] if action_slot is not None else list(getattr(action, "slots", []))
            for slot in slots:
                if slot is None:
                    continue
                try:
                    channelbag = strip.channelbag(slot)
                except (TypeError, ValueError, RuntimeError):
                    channelbag = None
                if channelbag is not None and id(channelbag) not in seen:
                    seen.add(id(channelbag))
                    yield channelbag.fcurves

def parent_to_bone(obj, armature, bone_name):
    pose_bone = armature.pose.bones.get(bone_name)
    if pose_bone is None:
        raise RuntimeError("Não foi possível vincular o equipamento ao osso " + bone_name)
    world = obj.matrix_world.copy()
    parent_world = armature.matrix_world @ pose_bone.matrix
    obj.parent = armature
    obj.parent_type = "BONE"
    obj.parent_bone = bone_name
    obj.matrix_parent_inverse = parent_world.inverted()
    obj.matrix_world = world
    obj["FisioAR_AttachedEquipment"] = True
    bpy.context.view_layer.update()


def clear_previous_equipment(armature, action):
    # Rebuilds must be repeatable: remove the previous generated parts and
    # helper joint/curves before measuring the character or adding equipment.
    for obj in list(bpy.context.scene.objects):
        if obj.name.startswith("FisioAR_Equipment_"):
            bpy.data.objects.remove(obj, do_unlink=True)

    if action is not None:
        for curves in action_curve_collections(action, armature):
            for curve in list(curves):
                if ANCHOR_BONE in curve.data_path:
                    curves.remove(curve)

    armature.pop("FisioAR_EquipmentAnchorMovementMeters", None)
    armature.pop("FisioAR_EquipmentMaxHandFitErrorMeters", None)
    armature.pop("FisioAR_EquipmentMinHandAxisAlignment", None)
    if armature.data.bones.get(ANCHOR_BONE):
        if bpy.context.object and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for selected in list(bpy.context.selected_objects):
            selected.select_set(False)
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
        bpy.ops.object.mode_set(mode="EDIT")
        old_bone = armature.data.edit_bones.get(ANCHOR_BONE)
        if old_bone is not None:
            armature.data.edit_bones.remove(old_bone)
        bpy.ops.object.mode_set(mode="OBJECT")


def equipment_pose(armature, equipment):
    if equipment in ("barbell", "overhead-barbell", "kettlebell"):
        # The equipment center is calculated from the palms, not the torso.
        # Using each hand-bone midpoint keeps the shaft/handle inside the grip
        # and makes it travel with both hands through the entire animation.
        left_hand = world_bone_center(armature, "LeftHand")
        right_hand = world_bone_center(armature, "RightHand")
        center = (left_hand + right_hand) * 0.5
        axis = right_hand - left_hand
        if equipment == "overhead-barbell":
            center += Vector((0.0, 0.0, 0.015))

    else:
        raise RuntimeError("Tipo de equipamento sem pose dinâmica: " + str(equipment))

    if axis.length < 0.1:
        raise RuntimeError("Não foi possível calcular a distância entre os pontos de apoio do equipamento.")
    return center, axis


def create_equipment_anchor(armature, equipment, action, start, end, reference_frame, scene):
    # The helper joint is keyed in the same action as the human rig. Every
    # frame it is positioned from both support points, not one torso bone.
    scene.frame_set(reference_frame)
    bpy.context.view_layer.update()
    center, axis = equipment_pose(armature, equipment)

    armature_inverse = armature.matrix_world.inverted()
    center_local = armature_inverse @ center
    axis_local = armature_inverse.to_3x3() @ axis
    axis_local.normalize()

    for selected in list(bpy.context.selected_objects):
        selected.select_set(False)
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = armature.data.edit_bones
    helper = edit_bones.new(ANCHOR_BONE)
    helper.head = center_local
    helper.tail = center_local + axis_local * 0.4
    helper.use_deform = True
    root_bone = edit_bones.get("Hips")
    if root_bone is None:
        root_bone = next((bone for bone in edit_bones if bone.parent is None and bone.name != ANCHOR_BONE), None)
    if root_bone is not None:
        helper.parent = root_bone
        helper.use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")

    pose = armature.pose.bones.get(ANCHOR_BONE)
    if pose is None:
        raise RuntimeError("Não foi possível criar a articulação animada do equipamento.")
    pose.rotation_mode = "QUATERNION"

    sampled_centers = []
    for current_frame in range(int(math.floor(start)), int(math.ceil(end)) + 1):
        scene.frame_set(current_frame)
        bpy.context.view_layer.update()
        current_center, current_axis = equipment_pose(armature, equipment)

        armature_inverse = armature.matrix_world.inverted()
        local_center = armature_inverse @ current_center
        sampled_centers.append((float(local_center.x), float(local_center.y), float(local_center.z)))
        local_axis = armature_inverse.to_3x3() @ current_axis
        if local_axis.length < 0.1:
            raise RuntimeError("O eixo do equipamento ficou inválido no quadro " + str(current_frame))
        local_axis.normalize()

        rotation = Vector((0.0, 1.0, 0.0)).rotation_difference(local_axis)
        target_matrix = rotation.to_matrix().to_4x4()
        target_matrix.translation = local_center
        pose.matrix = target_matrix
        bpy.context.view_layer.update()
        pose.keyframe_insert(data_path="location", frame=current_frame, group=ANCHOR_BONE)
        pose.keyframe_insert(data_path="rotation_quaternion", frame=current_frame, group=ANCHOR_BONE)

    for curves in action_curve_collections(action, armature):
        for curve in curves:
            if ANCHOR_BONE in curve.data_path:
                for point in curve.keyframe_points:
                    point.interpolation = "LINEAR"

    if sampled_centers:
        ranges = [
            max(point[axis] for point in sampled_centers) -
            min(point[axis] for point in sampled_centers)
            for axis in range(3)
        ]
        movement_meters = max(ranges)
        if movement_meters < 0.05:
            raise RuntimeError(
                "O equipamento não acompanhou deslocamento suficiente das mãos: "
                + str(round(movement_meters, 4))
                + " m."
            )
        armature["FisioAR_EquipmentAnchorMovementMeters"] = float(movement_meters)

    scene.frame_set(reference_frame)
    bpy.context.view_layer.update()
    return equipment_pose(armature, equipment)


def make_cylinder(name, center, radius, depth, material, axis):
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=radius, depth=depth, location=center)
    obj = bpy.context.object
    obj.name = name
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(axis.normalized())
    obj.data.materials.append(material)
    return obj

def validate_barbell_tracks_hands(armature, equipment, start, end, reference_frame, scene):
    # Check the actual shaft mesh over the full movement, not only the helper bone.
    shaft = bpy.data.objects.get("FisioAR_Equipment_Barbell_Shaft")
    if shaft is None:
        raise RuntimeError("A haste da barra olímpica não foi criada.")

    max_position_error = 0.0
    min_axis_alignment = 1.0
    frames = list(range(int(math.floor(start)), int(math.ceil(end)) + 1, 2))
    final_frame = int(math.ceil(end))
    if final_frame not in frames:
        frames.append(final_frame)

    for current_frame in frames:
        scene.frame_set(current_frame)
        bpy.context.view_layer.update()
        expected_center, expected_axis = equipment_pose(armature, equipment)
        actual_center = shaft.matrix_world.translation
        actual_axis = shaft.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))
        if actual_axis.length < 0.1 or expected_axis.length < 0.1:
            raise RuntimeError("A orientação da haste ficou inválida no quadro " + str(current_frame))

        position_error = (actual_center - expected_center).length
        axis_alignment = abs(actual_axis.normalized().dot(expected_axis.normalized()))
        max_position_error = max(max_position_error, float(position_error))
        min_axis_alignment = min(min_axis_alignment, float(axis_alignment))

    if max_position_error > 0.08:
        raise RuntimeError(
            "A haste se afastou das mãos: erro máximo "
            + str(round(max_position_error, 3)) + " m; limite de 0,08 m."
        )
    if min_axis_alignment < 0.98:
        raise RuntimeError(
            "A haste deixou de alinhar com as duas mãos: alinhamento mínimo "
            + str(round(min_axis_alignment, 3)) + "; mínimo de 0,98."
        )

    armature["FisioAR_EquipmentMaxHandFitErrorMeters"] = max_position_error
    armature["FisioAR_EquipmentMinHandAxisAlignment"] = min_axis_alignment
    scene.frame_set(reference_frame)
    bpy.context.view_layer.update()
    print(
        "BARBELL_HAND_FIT",
        "max_error_m", round(max_position_error, 4),
        "min_axis_alignment", round(min_axis_alignment, 4)
    )


def make_barbell(armature, parent_bone, center, axis):
    chrome = make_material("FisioAR Barbell Chrome", (0.56, 0.64, 0.70), 0.96, 0.22)
    rubber = make_material("FisioAR Bumper Plate Rubber", (0.025, 0.035, 0.045), 0.12, 0.65)
    hub = make_material("FisioAR Bumper Plate Hub", (0.36, 0.43, 0.48), 0.92, 0.24)

    length = max(2.05, axis.length + 1.35)
    props = []
    props.append(make_cylinder("FisioAR_Equipment_Barbell_Shaft", center, 0.014, length, chrome, axis))
    for side, suffix in ((-1, "Left"), (1, "Right")):
        plate_center = center + axis.normalized() * (side * length * 0.39)
        props.append(make_cylinder("FisioAR_Equipment_Barbell_Plate_" + suffix, plate_center, 0.185, 0.13, rubber, axis))
        props.append(make_cylinder("FisioAR_Equipment_Barbell_Hub_" + suffix, plate_center, 0.064, 0.145, hub, axis))
        collar_center = center + axis.normalized() * (side * length * 0.30)
        props.append(make_cylinder("FisioAR_Equipment_Barbell_Collar_" + suffix, collar_center, 0.046, 0.06, chrome, axis))

    for obj in props:
        parent_to_bone(obj, armature, parent_bone)
    return len(props)

def make_kettlebell(armature, parent_bone, grip_center):
    iron = make_material("FisioAR Kettlebell Iron", (0.025, 0.055, 0.065), 0.82, 0.28)
    chrome = make_material("FisioAR Kettlebell Handle", (0.48, 0.56, 0.60), 0.94, 0.23)
    ball_center = grip_center + Vector((0.0, -0.025, -0.17))

    bpy.ops.mesh.primitive_uv_sphere_add(segments=40, ring_count=24, radius=0.145, location=ball_center)
    weight = bpy.context.object
    weight.name = "FisioAR_Equipment_Kettlebell_Weight"
    weight.data.materials.append(iron)
    parent_to_bone(weight, armature, parent_bone)

    bpy.ops.mesh.primitive_torus_add(
        major_segments=40, minor_segments=14, major_radius=0.085, minor_radius=0.022,
        location=grip_center + Vector((0.0, -0.02, -0.012)),
        rotation=(math.pi / 2, 0, 0)
    )
    handle = bpy.context.object
    handle.name = "FisioAR_Equipment_Kettlebell_Handle"
    handle.data.materials.append(chrome)
    parent_to_bone(handle, armature, parent_bone)

    for side, suffix in ((-1, "Left"), (1, "Right")):
        support = make_cylinder(
            "FisioAR_Equipment_Kettlebell_Support_" + suffix,
            ball_center + Vector((side * 0.066, 0.0, 0.105)),
            0.018, 0.105, chrome, Vector((0.0, 0.0, 1.0))
        )
        parent_to_bone(support, armature, parent_bone)
    return 4

def process_model(exercise_id, spec):
    path = os.path.join(MODEL_DIR, exercise_id + ".glb")
    if not os.path.isfile(path):
        raise RuntimeError("GLB ausente: " + path)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)

    imported_objects = list(bpy.context.scene.objects)
    meshes = [obj for obj in imported_objects if obj.type == "MESH"]
    armatures = [obj for obj in imported_objects if obj.type == "ARMATURE"]
    if not meshes or not armatures:
        raise RuntimeError(exercise_id + ": GLB sem malha humana ou armature.")
    armature = armatures[0]
    actions = list(bpy.data.actions)
    action = next((item for item in actions if normalize(item.name) == normalize(spec["animation"])), None)
    if action is None and actions:
        action = actions[0]
    if action is None:
        raise RuntimeError(exercise_id + ": ação de animação não encontrada.")

    clear_previous_equipment(armature, action)
    imported_objects = list(bpy.context.scene.objects)
    meshes = [obj for obj in imported_objects if obj.type == "MESH"]

    armature.animation_data_create()
    armature.animation_data.action = action
    scene = bpy.context.scene
    start, end = action.frame_range

    # Ground the complete imported hierarchy at the first animation frame.
    # model-viewer and AR start playback from this pose, so its support point
    # must touch the real-world floor before the user moves the exercise.
    ground_frame = int(round(start))
    scene.frame_set(ground_frame)
    bpy.context.view_layer.update()
    min_z = evaluated_min_z(meshes)
    marker = armature.get("FisioAR_Grounding")
    if marker != "world-z-v4" or abs(min_z - GROUND_HEIGHT) > 0.004:
        delta = GROUND_HEIGHT - min_z
        roots = [obj for obj in imported_objects if obj.parent is None]
        for root in roots:
            world = root.matrix_world.copy()
            world.translation.z += delta
            root.matrix_world = world
        bpy.context.view_layer.update()
    corrected_min_z = evaluated_min_z(meshes)
    if abs(corrected_min_z - GROUND_HEIGHT) > 0.003:
        raise RuntimeError(exercise_id + ": contato com o piso fora da tolerância após o ajuste (" + str(round(corrected_min_z, 5)) + " m).")
    armature["FisioAR_Grounding"] = "world-z-v4"

    # Place the attached equipment at the same animation phase used by the
    # catalog thumbnail. This keeps the bar on the shoulders/hands in both.
    frame = int(round(start + (end - start) * spec["fraction"]))
    scene.frame_set(frame)
    bpy.context.view_layer.update()

    props_added = 0
    if spec["equipment"] is not None:
        center, axis = create_equipment_anchor(
            armature, spec["equipment"], action, start, end, frame, scene
        )
        if spec["equipment"] in ("barbell", "overhead-barbell"):
            props_added = make_barbell(armature, ANCHOR_BONE, center, axis)
            validate_barbell_tracks_hands(
                armature, spec["equipment"], start, end, frame, scene
            )
        elif spec["equipment"] == "kettlebell":
            props_added = make_kettlebell(armature, ANCHOR_BONE, center)

    scene.frame_set(frame)
    bpy.context.view_layer.update()

    temporary = path + ".tmp.glb"
    if os.path.exists(temporary):
        os.remove(temporary)

    result = bpy.ops.export_scene.gltf(
        filepath=temporary,
        export_format="GLB",
        export_animations=True,
        export_skins=True,
        export_apply=True,
        export_extras=True,
        export_image_format="AUTO",
        export_nla_strips=False,
        export_force_sampling=True
    )
    if "FINISHED" not in result or not os.path.isfile(temporary):
        raise RuntimeError(exercise_id + ": falha ao exportar GLB com equipamento/grounding.")
    os.replace(temporary, path)
    size = os.path.getsize(path)
    print("UPDATED", exercise_id, "bytes", size, "equipment_parts", props_added, "animation", action.name)

for exercise_id, spec in SPECS.items():
    process_model(exercise_id, spec)

print("FisioAR: equipamentos anexados aos rigs e origem do piso corrigida.")
