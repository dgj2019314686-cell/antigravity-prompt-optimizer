import esbuild from "esbuild";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.join(__dirname, "src");
const distDir = path.join(__dirname, "dist");

const result = await esbuild.build({
  entryPoints: [path.join(srcDir, "main.ts")],
  bundle: true,
  write: false,
  format: "iife",
  platform: "browser",
  target: ["es2020"],
  minify: true,
});

const js = result.outputFiles[0].text.replace(/<\/script>/gi, "<\\/script>");
const template = fs.readFileSync(path.join(srcDir, "template.html"), "utf-8");
const placeholder = "<!-- INLINE_SCRIPT -->";
if (!template.includes(placeholder)) {
  throw new Error(`Template missing ${placeholder}`);
}
const html = template.replace(placeholder, () => `<script>${js}</script>`);

const m = html.match(/<script>([\s\S]*)<\/script>/);
if (!m) {
  throw new Error("Failed to locate inlined <script> in built HTML.");
}
new vm.Script(m[1], { filename: "app.html#<script>" });

fs.mkdirSync(distDir, { recursive: true });
const outPath = path.join(distDir, "app.html");
fs.writeFileSync(outPath, html, "utf-8");
console.log(`Built ${outPath} (${(Buffer.byteLength(html) / 1024).toFixed(1)} KiB) — syntax verified`);
