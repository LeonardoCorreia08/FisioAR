import bpy
import json
import math
import os
import re
import zipfile

ROOT = os.path.abspath(".")
INPUT_DIR = os.path.join(ROOT, "models", "mobile-exercises")
OUTPUT_DIR = os.path.join(ROOT, "models", "ios-exercises")
FPS = 30
TARGET_DURATION_SECONDS = 12.0

EXERCISES = [
    "back-squat",
    "bicycle-crunch",
    "burpee",
    "jumping-jacks",
    "kettlebell-swing",
    "overhead-squat",
    "pike-walk",
    "pistol",
    "plank",
    "push-up",
    "quick-steps",
    "situps",
    "start-bicycle-situp",
]


def normalize(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def action_fcurves_for_armature(action, armature):
    # Blender 5 removed Action.fcurves. Curves now live in a channelbag
    # associated with the Action Slot used by the animated armature.
    legacy_curves = getattr(action, "fcurves", None)
    if legacy_curves is not None:
        curves = list(legacy_curves)
        if curves:
            return curves

    animation_data = armature.animation_data
    action_slot = getattr(animation_data, "action_slot", None)
    for layer in action.layers:
        for strip in layer.strips:
            if action_slot is not None:
                try:
                    channelbag = strip.channelbag(action_slot)
                except (TypeError, ValueError, RuntimeError):
                    channelbag = None
                if channelbag is not None and len(channelbag.fcurves):
                    return list(channelbag.fcurves)

            # Some importers assign an Action before assigning its Slot.
            # Select the first populated channelbag and bind that Slot to the rig.
            for slot in action.slots:
                try:
                    channelbag = strip.channelbag(slot)
                except (TypeError, ValueError, RuntimeError):
                    channelbag = None
                if channelbag is not None and len(channelbag.fcurves):
                    if action_slot is None:
                        animation_data.action_slot = slot
                    return list(channelbag.fcurves)

    return []


def duplicate_action_for_quicklook(action, armature, scene):
    curves = action_fcurves_for_armature(action, armature)
    if not curves:
        slots = [getattr(slot, "identifier", str(slot)) for slot in getattr(action, "slots", [])]
        raise RuntimeError(
            "A ação não contém curvas no Action Slot do rig. Slots encontrados: "
            + ", ".join(slots)
        )

    keyframes = [
        float(point.co.x)
        for curve in curves
        for point in curve.keyframe_points
    ]
    if not keyframes:
        raise RuntimeError("A ação não possui quadros-chave para exportação USDZ.")

    start, end = min(keyframes), max(keyframes)
    one_cycle_frames = float(end - start)
    one_cycle_seconds = one_cycle_frames / float(scene.render.fps)
    if one_cycle_seconds <= 0.05:
        raise RuntimeError("Duração da animação inválida para exportação USDZ.")

    cycles = max(1, int(math.ceil(TARGET_DURATION_SECONDS / one_cycle_seconds)))
    original_curves = []
    for curve in curves:
        points = []
        for point in curve.keyframe_points:
            points.append({
                "frame": float(point.co.x),
                "value": float(point.co.y),
                "interpolation": point.interpolation,
                "easing": point.easing,
                "left_type": point.handle_left_type,
                "right_type": point.handle_right_type,
                "left": (float(point.handle_left.x), float(point.handle_left.y)),
                "right": (float(point.handle_right.x), float(point.handle_right.y)),
            })
        original_curves.append((curve, points))

    for cycle in range(1, cycles):
        offset = one_cycle_frames * cycle
        for curve, points in original_curves:
            existing_frames = {round(float(key.co.x), 6) for key in curve.keyframe_points}
            for point in points:
                target_frame = point["frame"] + offset
                frame_key = round(target_frame, 6)
                # The previous cycle already supplies the shared end/start frame.
                if frame_key in existing_frames:
                    continue
                key = curve.keyframe_points.insert(
                    target_frame,
                    point["value"],
                    options={"FAST"},
                )
                key.interpolation = point["interpolation"]
                key.easing = point["easing"]
                key.handle_left_type = point["left_type"]
                key.handle_right_type = point["right_type"]
                if point["left_type"] in ("FREE", "ALIGNED"):
                    key.handle_left = (point["left"][0] + offset, point["left"][1])
                if point["right_type"] in ("FREE", "ALIGNED"):
                    key.handle_right = (point["right"][0] + offset, point["right"][1])
                existing_frames.add(frame_key)
            curve.update()

    total_frames = one_cycle_frames * cycles
    total_seconds = total_frames / float(scene.render.fps)
    scene.frame_start = int(math.floor(start))
    scene.frame_end = int(math.ceil(start + total_frames))
    scene.frame_set(scene.frame_start)
    bpy.context.view_layer.update()
    return {
        "cycles": cycles,
        "baseDurationSeconds": round(one_cycle_seconds, 3),
        "durationSeconds": round(total_seconds, 3),
        "frameStart": scene.frame_start,
        "frameEnd": scene.frame_end,
    }


def ensure_usd_exporter():
    # Blender 5 ships some I/O operators as add-ons that must be enabled
    # explicitly in background sessions before bpy.ops can resolve them.
    import addon_utils

    candidates = [
        module.__name__
        for module in addon_utils.modules()
        if "usd" in module.__name__.lower()
    ]
    preferred = ["io_scene_usd", "bl_ext.blender_org.io_scene_usd"]
    for module in preferred + candidates:
        try:
            addon_utils.enable(module, default_set=False, persistent=False)
        except Exception:
            continue
        try:
            bpy.ops.wm.usd_export.get_rna_type()
            print("USD exporter enabled:", module)
            return
        except (KeyError, AttributeError, RuntimeError):
            continue

    available = ", ".join(sorted(set(candidates))) or "nenhum módulo USD encontrado"
    raise RuntimeError(
        "O exportador USD não foi registrado no Blender "
        + bpy.app.version_string
        + ". Módulos localizados: "
        + available
        + ". Verifique a instalação do pacote io_scene_usd."
    )


def export_usdz(input_path, output_path, exercise_id):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ensure_usd_exporter()
    bpy.ops.import_scene.gltf(filepath=input_path)

    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not armatures or not meshes:
        raise RuntimeError(exercise_id + ": GLB móvel sem personagem rigged.")

    action = next(
        (item for item in bpy.data.actions if normalize(item.name) == normalize(exercise_id.replace("-", " "))),
        None,
    )
    if action is None:
        # Exercise animation labels are not always identical to the file ID.
        action = next(iter(bpy.data.actions), None)
    if action is None:
        raise RuntimeError(exercise_id + ": clipe de animação não encontrado.")

    armature = armatures[0]
    armature.animation_data_create()
    armature.animation_data.action = action

    scene = bpy.context.scene
    scene.render.fps = FPS
    scene.render.fps_base = 1.0
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    animation = duplicate_action_for_quicklook(action, armature, scene)
    if animation["durationSeconds"] < 10.0:
        raise RuntimeError(exercise_id + ": animação USDZ ficou abaixo de 10 segundos.")

    operator = bpy.ops.wm.usd_export
    properties = {prop.identifier for prop in operator.get_rna_type().properties}
    required = {"filepath", "export_animation", "export_armatures"}
    missing = required - properties
    if missing:
        raise RuntimeError("O Blender instalado não oferece as opções USD necessárias: " + ", ".join(sorted(missing)))

    options = {
        "filepath": output_path,
        "export_animation": True,
        "export_armatures": True,
        "export_meshes": True,
        "export_materials": True,
        "export_uvmaps": True,
        "export_normals": True,
        "export_custom_properties": True,
        "selected_objects_only": False,
        "only_deform_bones": False,
        "meters_per_unit": 1.0,
    }
    kwargs = {key: value for key, value in options.items() if key in properties}
    result = operator(**kwargs)
    if "FINISHED" not in result or not os.path.isfile(output_path):
        raise RuntimeError(exercise_id + ": falha ao exportar USDZ.")

    with zipfile.ZipFile(output_path, "r") as archive:
        bad_entry = archive.testzip()
        entries = archive.namelist()
        usd_layers = [name for name in entries if name.lower().endswith((".usd", ".usda", ".usdc"))]
        if bad_entry:
            raise RuntimeError(exercise_id + ": USDZ corrompido no item " + bad_entry)
        if not usd_layers:
            raise RuntimeError(exercise_id + ": o pacote USDZ não contém uma camada USD.")

    size = os.path.getsize(output_path)
    if size <= 1024:
        raise RuntimeError(exercise_id + ": USDZ muito pequeno para conter o personagem animado.")

    print(
        "USDZ",
        exercise_id,
        "bytes",
        size,
        "animation_seconds",
        animation["durationSeconds"],
        "cycles",
        animation["cycles"],
    )
    return {
        "id": exercise_id,
        "file": os.path.basename(output_path),
        "bytes": size,
        "animation": action.name,
        **animation,
    }


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    results = []
    for exercise_id in EXERCISES:
        input_path = os.path.join(INPUT_DIR, exercise_id + "-mobile.glb")
        output_path = os.path.join(OUTPUT_DIR, exercise_id + ".usdz")
        if not os.path.isfile(input_path):
            raise RuntimeError("GLB móvel ausente: " + input_path)
        results.append(export_usdz(input_path, output_path, exercise_id))

    manifest_path = os.path.join(OUTPUT_DIR, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "generator": "Blender USD Exporter",
                "purpose": "Animated iOS AR Quick Look models with native playback controls",
                "generatedAt": __import__("datetime").datetime.utcnow().isoformat(timespec="seconds") + "Z",
                "models": results,
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )
        handle.write("\n")
    print("FisioAR iOS USDZ assets generated:", len(results))


if __name__ == "__main__":
    main()
