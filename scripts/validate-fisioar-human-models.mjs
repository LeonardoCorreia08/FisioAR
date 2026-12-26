import { readdirSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join, resolve, basename } from "node:path";

const outputDir = resolve("models/realistic");
mkdirSync(outputDir, { recursive: true });

function readGlb(filePath) {
  const bytes = readFileSync(filePath);
  if (bytes.length < 20 || bytes.readUInt32LE(0) !== 0x46546c67) {
    throw new Error(`Arquivo GLB inválido: ${filePath}`);
  }
  if (bytes.readUInt32LE(4) !== 2) {
    throw new Error(`GLB não está na versão 2: ${filePath}`);
  }
  const jsonLength = bytes.readUInt32LE(12);
  const document = JSON.parse(bytes.subarray(20, 20 + jsonLength).toString("utf8").replace(/\0+$/,"").trim());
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

const files = readdirSync(outputDir).filter((file) => file.toLowerCase().endsWith(".glb"));
const male = files.find((file) => /masculino/i.test(file));
const female = files.find((file) => /feminino/i.test(file));

if (!male || !female) {
  throw new Error(`Esperava dois modelos GLB (masculino e feminino). Encontrados: ${files.join(", ") || "nenhum"}`);
}

const models = [readGlb(join(outputDir, male)), readGlb(join(outputDir, female))];
for (const model of models) {
  if (model.joints < 50) throw new Error(`${model.file}: rig insuficiente (${model.joints} ossos)`);
  if (model.meshes < 1) throw new Error(`${model.file}: nenhuma malha foi exportada`);
  if (model.animations.length < 10) {
    throw new Error(`${model.file}: eram esperadas pelo menos 10 animações transferidas; encontradas ${model.animations.length}`);
  }
}

const manifest = {
  generatedAt: new Date().toISOString(),
  generator: "Ara 3D Gen",
  license: "MakeHuman CC0 character data; Ara 3D Gen MIT tooling; motion-capture terms documented upstream",
  models
};

writeFileSync(join(outputDir, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
console.log(JSON.stringify(manifest, null, 2));
