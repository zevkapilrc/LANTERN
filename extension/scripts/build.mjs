import { cp, mkdir, rm } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const extensionRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const sharedFiles = [
  "manifest.json",
  "popup.html",
  "popup.css",
  "sidepanel.html",
  "sidepanel.css",
];

for (const browser of ["chrome", "edge"]) {
  const output = path.join(extensionRoot, "build", browser);
  await rm(output, { recursive: true, force: true });
  await mkdir(output, { recursive: true });
  for (const file of sharedFiles) {
    await cp(path.join(extensionRoot, file), path.join(output, file));
  }
  await cp(path.join(extensionRoot, "assets"), path.join(output, "assets"), { recursive: true });
  await cp(path.join(extensionRoot, "dist"), path.join(output, "dist"), { recursive: true });
}
