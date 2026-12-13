// node brotli.cjs SRC1 DST1 [SRC2 DST2 ...]
//
// Writes the brotli form of every SRC to its DST, at quality 11 with a 16 MiB
// window: the smallest the format makes, for files that are compressed once and
// served many times (src/brotlijob.py). Built-in modules only, so the node the
// image carries is all it needs. Any failure is a non-zero exit.
"use strict";
const fs = require("fs");
const zlib = require("zlib");

const paths = process.argv.slice(2);
if (paths.length === 0 || paths.length % 2 !== 0) {
  console.error("usage: node brotli.cjs SRC1 DST1 [SRC2 DST2 ...]");
  process.exit(2);
}
try {
  for (let i = 0; i < paths.length; i += 2) {
    const source = fs.readFileSync(paths[i]);
    const packed = zlib.brotliCompressSync(source, {
      params: {
        [zlib.constants.BROTLI_PARAM_QUALITY]: 11,
        [zlib.constants.BROTLI_PARAM_LGWIN]: 24,
        [zlib.constants.BROTLI_PARAM_SIZE_HINT]: source.length,
      },
    });
    fs.writeFileSync(paths[i + 1], packed);
  }
} catch (error) {
  console.error(String(error && error.message ? error.message : error));
  process.exit(1);
}
