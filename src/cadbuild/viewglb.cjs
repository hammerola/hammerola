// node viewglb.cjs TARGET < RAW.glb
//
// Encodes the raw GLB `viewglb.py` writes for a view into the one the browser
// loads: positions and normals quantized to 16 bits on ONE grid for the whole
// scene, then EXT_meshopt_compression. Nothing that reorders a mesh runs here
// (no `meshopt()`, no `reorder()`): the viewer picks a face by the order of its
// triangles. Run as `/opt/gltf/node` with `publish.NODE_FLAGS` and
// NODE_PATH=/opt/gltf/node_modules, which is why this is CommonJS: `require`
// honours NODE_PATH, `import` does not. Any failure is a non-zero exit.
"use strict";
const fs = require("fs");
const { NodeIO } = require("@gltf-transform/core");
const { EXTMeshoptCompression, KHRMeshQuantization } = require("@gltf-transform/extensions");
const { quantize } = require("@gltf-transform/functions");
const { MeshoptEncoder } = require("meshoptimizer");

async function main(target) {
  await MeshoptEncoder.ready;
  const io = new NodeIO()
    .registerExtensions([EXTMeshoptCompression, KHRMeshQuantization])
    .registerDependencies({ "meshopt.encoder": MeshoptEncoder });
  const document = await io.readBinary(new Uint8Array(fs.readFileSync(0)));
  await document.transform(quantize({
    quantizePosition: 16,
    quantizeNormal: 16,
    quantizationVolume: "scene",
  }));
  document.createExtension(EXTMeshoptCompression).setRequired(true)
    .setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.QUANTIZE });
  fs.writeFileSync(target, await io.writeBinary(document));
}

const args = process.argv.slice(2);
if (args.length !== 1) {
  console.error("usage: node viewglb.cjs TARGET < RAW.glb");
  process.exit(2);
}
main(args[0]).catch((error) => {
  console.error((error && error.stack) || String(error));
  process.exit(1);
});
