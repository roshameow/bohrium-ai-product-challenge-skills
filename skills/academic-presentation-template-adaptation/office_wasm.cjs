// Optional offline LibreOffice WASM renderer, tested with 2.7.2. No installation at runtime.
const fs = require('node:fs');
const path = require('node:path');
const name = '@matbee/libreoffice-converter';
const engine = require(name);
const wasmPath = path.resolve(path.dirname(require.resolve(name)), '../wasm');
const [input, output, ...fontPaths] = process.argv.slice(2);
async function main() {
  const fonts = fontPaths.map(file => ({filename: path.basename(file), data: fs.readFileSync(file)}));
  const c = await engine.createConverter({wasmPath, wasmLoader:require(path.join(wasmPath,'loader.cjs')), fonts});
  try {
    const result = await c.convert(fs.readFileSync(input), {outputFormat:'pdf'}, 'presentation.pptx');
    const data = Buffer.from(result.data);
    if (data.subarray(0,5).toString() !== '%PDF-') throw Error('No PDF produced');
    fs.writeFileSync(output, data, {flag:'wx'});
    console.log(`LibreOffice WASM exported ${data.length} bytes; supplied fonts: ${fonts.length}`);
  } finally { await c.destroy(); }
}
main().then(() => process.exit(0)).catch(error => {console.error(String(error).slice(0,400));process.exit(1)});
