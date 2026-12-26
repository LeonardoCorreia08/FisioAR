import { NodeIO } from "@gltf-transform/core";
import { KHRMeshQuantization } from "@gltf-transform/extensions";

const [inputPath, outputPath] = process.argv.slice(2);
if (!inputPath || !outputPath) {
  throw new Error("Uso: node strip-mobile-morph-targets.mjs entrada.glb saida.glb");
}

const io = new NodeIO().registerExtensions([KHRMeshQuantization]);
const document = await io.read(inputPath);
const root = document.getRoot();

let removedTargets = 0;
let removedWeightChannels = 0;

for (const mesh of root.listMeshes()) {
  for (const primitive of mesh.listPrimitives()) {
    const targets = primitive.listTargets();
    for (const target of targets) {
      primitive.removeTarget(target);
      removedTargets += 1;
    }
  }
  mesh.setWeights([]);
}

for (const node of root.listNodes()) {
  const weights = node.getWeights();
  if (weights && weights.length) node.setWeights([]);
}

for (const animation of root.listAnimations()) {
  for (const channel of animation.listChannels()) {
    if (channel.getTargetPath() === "weights") {
      animation.removeChannel(channel);
      removedWeightChannels += 1;
    }
  }
}

await io.write(outputPath, document);

console.log(JSON.stringify({
  input: inputPath,
  output: outputPath,
  removedMorphTargets: removedTargets,
  removedFacialWeightChannels: removedWeightChannels,
  skeletalAnimations: root.listAnimations().map((animation) => ({
    name: animation.getName(),
    channels: animation.listChannels().length
  }))
}, null, 2));
