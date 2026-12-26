import { readdirSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join, resolve, basename } from "node:path";

const characterDir = resolve("models/realistic");
const exerciseDir = resolve("models/exercises");
mkdirSync(characterDir, { recursive: true });
mkdirSync(exerciseDir, { recursive: true });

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
  return {
    file: basename(filePath),
    bytes: bytes.length,
    nodes: document.nodes?.length ?? 0,
    meshes: document.meshes?.length ?? 0,
    joints,
    animations: (document.animations ?? []).map((animation) => animation.name ?? "Sem nome")
  };
}

// Keep the full avatars for the site's general 3D character showcase.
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

// Scene Viewer animates only the first clip in a GLB. Each exercise therefore
// has its own human GLB with exactly one embedded animation.
const exerciseModels = expectedExercises.map((exercise) => {
  const file = `${exercise.id}.glb`;
  const details = readGlb(join(exerciseDir, file));
  if (details.joints < 50) throw new Error(`${file}: rig insuficiente (${details.joints} ossos)`);
  if (details.meshes < 1) throw new Error(`${file}: nenhuma malha foi exportada`);
  if (details.animations.length !== 1) {
    throw new Error(`${file}: esperado 1 clipe para AR; encontrados ${details.animations.length}`);
  }
  if (normalize(details.animations[0]) !== normalize(exercise.animation)) {
    throw new Error(`${file}: clipe incorreto. Esperado "${exercise.animation}", encontrado "${details.animations[0]}"`);
  }
  return {
    id: exercise.id,
    file,
    avatar: exercise.avatar,
    bytes: details.bytes,
    meshes: details.meshes,
    joints: details.joints,
    animations: details.animations
  };
});

const manifest = {
  generatedAt: new Date().toISOString(),
  generator: "Ara 3D Gen",
  license: "MakeHuman CC0 character data; Ara 3D Gen MIT tooling; motion-capture terms documented upstream",
  arCompatibility: "One GLB per exercise with a single looping animation for Google Scene Viewer.",
  models: baseModels,
  exercises: exerciseModels
};

writeFileSync(join(characterDir, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
console.log(JSON.stringify(manifest, null, 2));
