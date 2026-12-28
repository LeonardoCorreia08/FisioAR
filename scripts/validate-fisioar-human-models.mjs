import { readdirSync, readFileSync, writeFileSync, mkdirSync, statSync, existsSync } from "node:fs";
import { join, resolve, basename } from "node:path";

const characterDir = resolve("models/realistic");
const exerciseDir = resolve("models/exercises");
const heroDir = resolve("models/hero");
const mobileExerciseDir = resolve("models/mobile-exercises");
const iosExerciseDir = resolve("models/ios-exercises");
const mobileHeroDir = resolve("models/mobile-hero");
const thumbnailDir = resolve("assets/exercises");
mkdirSync(characterDir, { recursive: true });
mkdirSync(exerciseDir, { recursive: true });
mkdirSync(heroDir, { recursive: true });
mkdirSync(mobileExerciseDir, { recursive: true });
mkdirSync(iosExerciseDir, { recursive: true });
mkdirSync(mobileHeroDir, { recursive: true });
mkdirSync(thumbnailDir, { recursive: true });

const expectedExercises = [
  { id:"back-squat", avatar:"male", animation:"Back squat" },
  { id:"bicycle-crunch", avatar:"female", animation:"Bicycle crunch" },
  { id:"burpee", avatar:"male", animation:"Burpee" },
  { id:"jumping-jacks", avatar:"female", animation:"Jumping jacks" },
  { id:"kettlebell-swing", avatar:"male", animation:"Kettlebell swing" },
  { id:"overhead-squat", avatar:"female", animation:"Overhead squat" },
  { id:"pike-walk", avatar:"male", animation:"Pike walk" },
  { id:"pistol", avatar:"female", animation:"Pistol" },
  { id:"plank", avatar:"male", animation:"Plank" },
  { id:"push-up", avatar:"female", animation:"Push up" },
  { id:"quick-steps", avatar:"male", animation:"Quick steps" },
  { id:"situps", avatar:"female", animation:"Situps" },
  { id:"start-bicycle-situp", avatar:"female", animation:"Start bicycle sit up" }
];

function normalize(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "");
}

function readGlb(filePath) {
  const bytes = readFileSync(filePath);
  if (bytes.length < 20 || bytes.readUInt32LE(0) !== 0x46546c67) {
    throw new Error(`Arquivo GLB inválido: ${filePath}`);
  }
  if (bytes.readUInt32LE(4) !== 2) {
    throw new Error(`GLB não está na versão 2: ${filePath}`);
  }
  const jsonLength = bytes.readUInt32LE(12);
  const document = JSON.parse(
    bytes.subarray(20, 20 + jsonLength).toString("utf8").replace(/\0+$/, "").trim()
  );
  const joints = Math.max(0, ...(document.skins ?? []).map((skin) => skin.joints?.length ?? 0));
  const skinnedMeshNodes = (document.nodes ?? []).filter((node) =>
    node.skin !== undefined && node.mesh !== undefined
  );
  const humanPositionAccessors = skinnedMeshNodes.flatMap((node) =>
    (document.meshes?.[node.mesh]?.primitives ?? [])
      .map((primitive) => document.accessors?.[primitive.attributes?.POSITION])
      .filter((accessor) => accessor?.componentType === 5126 && Array.isArray(accessor.min) && Array.isArray(accessor.max))
  );
  const heightMeters = humanPositionAccessors.length
    ? Math.max(...humanPositionAccessors.map((accessor) => accessor.max[1])) -
      Math.min(...humanPositionAccessors.map((accessor) => accessor.min[1]))
    : null;

  const triangles = (document.meshes ?? []).reduce((sum, mesh) => {
    return sum + (mesh.primitives ?? []).reduce((inner, primitive) => {
      const indexCount = primitive.indices === undefined
        ? (document.accessors?.[primitive.attributes?.POSITION]?.count ?? 0)
        : (document.accessors?.[primitive.indices]?.count ?? 0);
      return inner + Math.floor(indexCount / 3);
    }, 0);
  }, 0);
  return {
    file: basename(filePath),
    bytes: bytes.length,
    nodes: document.nodes?.length ?? 0,
    meshes: document.meshes?.length ?? 0,
    joints,
    triangles,
    heightMeters,
    animations: (document.animations ?? []).map((animation) => animation.name ?? "Sem nome"),
    equipmentAnchorMovementMeters: Math.max(
      0,
      ...(document.nodes ?? []).map((node) =>
        Number(node.extras?.FisioAR_EquipmentAnchorMovementMeters ?? 0)
      )
    ),
    equipmentMaxHandFitErrorMeters: (() => {
      const values = (document.nodes ?? [])
        .map((node) => Number(node.extras?.FisioAR_EquipmentMaxHandFitErrorMeters))
        .filter(Number.isFinite);
      return values.length ? Math.max(...values) : null;
    })(),
    equipmentMinHandAxisAlignment: (() => {
      const values = (document.nodes ?? [])
        .map((node) => Number(node.extras?.FisioAR_EquipmentMinHandAxisAlignment))
        .filter(Number.isFinite);
      return values.length ? Math.min(...values) : null;
    })(),
    nodes: (document.nodes ?? []).map((node, index) => ({ index, name: node.name ?? "" })),
    nodeParents: (() => {
      const parents = Array(document.nodes?.length ?? 0).fill(null);
      (document.nodes ?? []).forEach((node, parent) => {
        (node.children ?? []).forEach((child) => { parents[child] = parent; });
      });
      return parents;
    })(),
    jointNames: (document.skins ?? []).flatMap((skin) =>
      (skin.joints ?? []).map((index) => document.nodes?.[index]?.name ?? "")
    ),
    animatedNodes: (document.animations ?? []).flatMap((animation) =>
      (animation.channels ?? []).map((channel) => {
        const sampler = animation.samplers?.[channel.sampler];
        const output = document.accessors?.[sampler?.output];
        return {
          name: document.nodes?.[channel.target?.node]?.name ?? "",
          path: channel.target?.path ?? "",
          min: output?.min ?? null,
          max: output?.max ?? null
        };
      })
    ),
    nodeNames: (document.nodes ?? []).map((node) => node.name ?? "").filter(Boolean),
    extensionsUsed: document.extensionsUsed ?? [],
    morphTargets: (document.meshes ?? []).reduce((sum, mesh) =>
      sum + (mesh.primitives ?? []).reduce((count, primitive) => count + (primitive.targets?.length ?? 0), 0), 0),
    imageBytes: (document.images ?? []).reduce((sum, image) =>
      sum + (image.bufferView === undefined ? 0 : (document.bufferViews?.[image.bufferView]?.byteLength ?? 0)), 0),
    animationTargetPaths: (document.animations ?? []).flatMap((animation) =>
      (animation.channels ?? []).map((channel) => channel.target?.path ?? ""))
  };
}


function validateAnimatedEquipment(model, label, expectedNodeName) {
  const anchorIndex = model.nodes.find((node) => node.name === "FisioAR_EquipmentAnchor")?.index;
  if (anchorIndex === undefined) {
    throw new Error(`${label}: articulação dinâmica do equipamento ausente.`);
  }
  if (!model.jointNames.includes("FisioAR_EquipmentAnchor")) {
    throw new Error(`${label}: articulação dinâmica não foi exportada como osso do rig.`);
  }
  for (const path of ["translation", "rotation"]) {
    if (!model.animatedNodes.some((channel) =>
      channel.name === "FisioAR_EquipmentAnchor" && channel.path === path
    )) {
      throw new Error(`${label}: articulação do equipamento sem canal animado de ${path}.`);
    }
  }
  const movement = model.equipmentAnchorMovementMeters;
  if (!Number.isFinite(movement) || movement < 0.05) {
    throw new Error(`${label}: o equipamento não acompanha deslocamento real das mãos (variação ${Number(movement || 0).toFixed(3)} m).`);
  }
  if (expectedNodeName.includes("Barbell_Shaft")) {
    const handFitError = model.equipmentMaxHandFitErrorMeters;
    const handAxisAlignment = model.equipmentMinHandAxisAlignment;
    if (!Number.isFinite(handFitError) || handFitError > 0.08) {
      throw new Error(`${label}: a haste se afasta das mãos (erro máximo ${Number(handFitError).toFixed(3)} m; limite 0,08 m).`);
    }
    if (!Number.isFinite(handAxisAlignment) || handAxisAlignment < 0.98) {
      throw new Error(`${label}: a haste não permanece alinhada às duas mãos (alinhamento ${Number(handAxisAlignment).toFixed(3)}; mínimo 0,98).`);
    }
  }
  const equipmentNode = model.nodes.find((node) => node.name.includes(expectedNodeName));
  if (!equipmentNode) {
    throw new Error(`${label}: componente ${expectedNodeName} ausente.`);
  }
  let parent = model.nodeParents[equipmentNode.index];
  let attachedToAnchor = false;
  while (parent !== null && parent !== undefined) {
    if (parent === anchorIndex) {
      attachedToAnchor = true;
      break;
    }
    parent = model.nodeParents[parent];
  }
  if (!attachedToAnchor) {
    throw new Error(`${label}: ${expectedNodeName} não está ligado à articulação dinâmica.`);
  }
}

// Full-resolution characters remain available for the interactive exercise detail.
const baseFiles = readdirSync(characterDir).filter((file) => file.toLowerCase().endsWith(".glb"));
const maleFile = baseFiles.find((file) => /masculino/i.test(file));
const femaleFile = baseFiles.find((file) => /feminino/i.test(file));
if (!maleFile || !femaleFile) {
  throw new Error("Os modelos base masculino e feminino não foram gerados.");
}
const baseModels = [readGlb(join(characterDir, maleFile)), readGlb(join(characterDir, femaleFile))];
for (const model of baseModels) {
  if (model.joints < 50) throw new Error(`${model.file}: rig insuficiente (${model.joints} ossos)`);
  if (model.meshes < 1) throw new Error(`${model.file}: nenhuma malha foi exportada`);
}

// One rigged, low-detail GLB in the hero only: jumping jacks.
const heroFile = "fisioar-polichinelo-lowpoly.glb";
const hero = readGlb(join(heroDir, heroFile));
if (hero.joints < 50) throw new Error(`Hero low-poly: rig insuficiente (${hero.joints} ossos)`);
if (hero.animations.length !== 1 || normalize(hero.animations[0]) !== normalize("Jumping jacks")) {
  throw new Error(`Hero deve conter somente o polichinelo; encontrados: ${hero.animations.join(", ")}`);
}
if (hero.triangles <= 0) {
  throw new Error("O modelo low-poly do polichinelo não possui triângulos válidos.");
}
const fullFemale = baseModels.find((model) => /feminino/i.test(model.file));
if (hero.triangles >= fullFemale.triangles) {
  throw new Error(`O modelo hero não ficou low-poly: ${hero.triangles} triângulos vs. ${fullFemale.triangles} no modelo completo.`);
}
if (hero.bytes >= fullFemale.bytes) {
  throw new Error(`O hero low-poly (${hero.bytes} bytes) não ficou menor que o personagem completo (${fullFemale.bytes} bytes).`);
}

const mobileHeroFile = "fisioar-polichinelo-mobile.glb";
const mobileHero = readGlb(join(mobileHeroDir, mobileHeroFile));
if (mobileHero.joints < 50) throw new Error(`Hero mobile: rig insuficiente (${mobileHero.joints} ossos)`);
if (mobileHero.animations.length !== 1 || normalize(mobileHero.animations[0]) !== normalize("Jumping jacks")) {
  throw new Error(`Hero mobile precisa manter somente o polichinelo; encontrados: ${mobileHero.animations.join(", ")}`);
}
if (mobileHero.morphTargets !== 0) {
  throw new Error(`Hero mobile ainda contém ${mobileHero.morphTargets} morph targets faciais.`);
}
if (mobileHero.animationTargetPaths.some((path) => path === "weights")) {
  throw new Error("Hero mobile ainda carrega animação facial por morph target.");
}
if (mobileHero.bytes > 900_000 || mobileHero.bytes >= hero.bytes * 0.45 ||
    mobileHero.triangles >= hero.triangles * 0.30) {
  throw new Error(`Hero mobile não foi otimizado o suficiente: ${mobileHero.bytes} bytes, ${mobileHero.triangles} triângulos; base ${hero.bytes} bytes, ${hero.triangles} triângulos.`);
}

const anatomyModelPath = join(root, "assets", "anatomy", "male.glb");
if (!existsSync(anatomyModelPath) || statSync(anatomyModelPath).size !== 20633668) {
  throw new Error("Atlas anatômico local ausente ou incompleto. Esperados 20.633.668 bytes em assets/anatomy/male.glb.");
}

const iosManifestPath = join(iosExerciseDir, "manifest.json");
const iosManifestExists = existsSync(iosManifestPath);
const iosManifest = iosManifestExists
  ? JSON.parse(readFileSync(iosManifestPath, "utf8"))
  : null;
const iosAssets = new Map((iosManifest?.models ?? []).map((item) => [item.id, item]));
if (iosManifestExists && iosAssets.size !== expectedExercises.length) {
  throw new Error(`Esperados ${expectedExercises.length} modelos USDZ; encontrados ${iosAssets.size}.`);
}
if (!iosManifestExists) {
  console.warn("USDZ animado indisponível nesta compilação; a validação GLB/WebXR continuará normalmente e o Quick Look permanecerá desativado.");
}

// The catalog uses one optimized WebP still per exercise, rendered from the
// corresponding animated human GLB. The full GLB is loaded only in exercise detail.
const exerciseModels = expectedExercises.map((exercise) => {
  const file = `${exercise.id}.glb`;
  const details = readGlb(join(exerciseDir, file));
  if (details.joints < 50) throw new Error(`${file}: rig insuficiente (${details.joints} ossos)`);
  if (details.meshes < 1) throw new Error(`${file}: nenhuma malha foi exportada`);
  if (!Number.isFinite(details.heightMeters) || details.heightMeters < 1.55 || details.heightMeters > 2.10) {
    throw new Error(`${file}: altura incompatível com uma pessoa em escala real (${details.heightMeters} m).`);
  }
  if (details.animations.length !== 1) {
    throw new Error(`${file}: esperado 1 clipe para AR; encontrados ${details.animations.length}`);
  }
  if (normalize(details.animations[0]) !== normalize(exercise.animation)) {
    throw new Error(`${file}: clipe incorreto. Esperado "${exercise.animation}", encontrado "${details.animations[0]}"`);
  }

  const mobileFile = `${exercise.id}-mobile.glb`;
  const mobileDetails = readGlb(join(mobileExerciseDir, mobileFile));
  if (mobileDetails.joints < 50) throw new Error(`${mobileFile}: rig insuficiente (${mobileDetails.joints} ossos)`);
  if (mobileDetails.meshes < 1) throw new Error(`${mobileFile}: nenhuma malha foi exportada`);
  if (mobileDetails.animations.length !== 1 || normalize(mobileDetails.animations[0]) !== normalize(exercise.animation)) {
    throw new Error(`${mobileFile}: animação não preservada. Encontradas: ${mobileDetails.animations.join(", ")}`);
  }
  if (mobileDetails.morphTargets !== 0) {
    throw new Error(`${mobileFile}: contém ${mobileDetails.morphTargets} morph targets faciais desnecessários.`);
  }
  if (mobileDetails.animationTargetPaths.some((path) => path === "weights")) {
    throw new Error(`${mobileFile}: animação facial por morph target não foi removida.`);
  }
  if (mobileDetails.bytes >= details.bytes * 0.70 || mobileDetails.triangles >= details.triangles * 0.80) {
    throw new Error(`${mobileFile}: redução insuficiente. Mobile ${mobileDetails.bytes} bytes / ${mobileDetails.triangles} triângulos; completo ${details.bytes} bytes / ${details.triangles} triângulos.`);
  }
  if (mobileDetails.imageBytes > 1200000) {
    throw new Error(`${mobileFile}: texturas móveis continuam grandes (${mobileDetails.imageBytes} bytes).`);
  }

  const expectedEquipment = exercise.id === "back-squat" || exercise.id === "overhead-squat"
    ? "FisioAR_Equipment_Barbell_Shaft"
    : exercise.id === "kettlebell-swing"
      ? "FisioAR_Equipment_Kettlebell_Weight"
      : null;
  if (expectedEquipment) {
    validateAnimatedEquipment(details, file, expectedEquipment);
    validateAnimatedEquipment(mobileDetails, mobileFile, expectedEquipment);
  }
  if (mobileDetails.bytes > 1_300_000 || mobileDetails.triangles > details.triangles * 0.30) {
    throw new Error(`${mobileFile}: otimização móvel insuficiente (${mobileDetails.bytes} bytes / ${mobileDetails.triangles} triângulos).`);
  }

  const iosAsset = iosAssets.get(exercise.id) ?? null;
  if (iosManifestExists) {
    if (!iosAsset?.file || !iosAsset.file.toLowerCase().endsWith(".usdz")) {
      throw new Error(`${exercise.id}: arquivo USDZ animado para iOS ausente.`);
    }
    const iosPath = join(iosExerciseDir, iosAsset.file);
    const iosBytesBuffer = readFileSync(iosPath);
    const iosBytes = statSync(iosPath).size;
    if (iosBytesBuffer[0] !== 0x50 || iosBytesBuffer[1] !== 0x4b || iosBytes !== iosAsset.bytes) {
      throw new Error(`${iosAsset.file}: pacote USDZ inválido ou tamanho inconsistente.`);
    }
    if (!Number.isFinite(iosAsset.durationSeconds) || iosAsset.durationSeconds < 10) {
      throw new Error(`${iosAsset.file}: Quick Look precisa de pelo menos 10 segundos de animação para mostrar os controles de reprodução.`);
    }
  }

  const thumbnail = `${exercise.id}.webp`;
  const thumbnailPath = join(thumbnailDir, thumbnail);
  const thumbnailBytes = statSync(thumbnailPath).size;
  if (thumbnailBytes < 8000 || thumbnailBytes > 450000) {
    throw new Error(`${thumbnail}: tamanho fora do intervalo esperado (8 KB–450 KB): ${thumbnailBytes} bytes`);
  }

  return {
    id: exercise.id,
    file,
    mobileFile,
    mobileBytes: mobileDetails.bytes,
    mobileTriangles: mobileDetails.triangles,
    mobileMorphTargets: mobileDetails.morphTargets,
    mobileImageBytes: mobileDetails.imageBytes,
    heightMeters: Number(details.heightMeters.toFixed(3)),
    ...(iosAsset ? {
      iosFile: iosAsset.file,
      iosBytes: iosAsset.bytes,
      iosDurationSeconds: iosAsset.durationSeconds
    } : {}),
    thumbnail: `assets/exercises/${thumbnail}`,
    thumbnailBytes,
    avatar: exercise.avatar,
    bytes: details.bytes,
    meshes: details.meshes,
    joints: details.joints,
    triangles: details.triangles,
    animations: details.animations
  };
});

const manifest = {
  generatedAt: new Date().toISOString(),
  generator: "Ara 3D Gen + Blender",
  license: "MakeHuman CC0 character data; Ara 3D Gen MIT tooling; Blender GPL; exercise thumbnails rendered from project GLBs.",
  heroModel: {
    file: heroFile,
    bytes: hero.bytes,
    meshes: hero.meshes,
    joints: hero.joints,
    triangles: hero.triangles,
    animations: hero.animations,
    mobileFile: mobileHeroFile,
    mobileBytes: mobileHero.bytes,
    mobileTriangles: mobileHero.triangles,
    mobileMorphTargets: mobileHero.morphTargets,
    mobileImageBytes: mobileHero.imageBytes
  },
  models: baseModels,
  catalog: iosManifestExists
    ? "Static WebP thumbnails rendered from grounded exercise GLBs; mobile selects rig-preserving lightweight GLBs, iOS Quick Look uses animated USDZ assets, and desktop uses full GLBs."
    : "Static WebP thumbnails rendered from exercise GLBs; mobile selects rig-preserving lightweight GLBs, Android AR uses WebXR, iOS Quick Look remains disabled until animated USDZ assets are available, and desktop uses full GLBs.",
  exercises: exerciseModels
};

writeFileSync(join(characterDir, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
console.log(JSON.stringify(manifest, null, 2));
