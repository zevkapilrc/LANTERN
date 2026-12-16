import { spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const extensionRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const buildRoot = path.join(extensionRoot, "build");
const browser = process.argv[2] ?? "edge";
if (browser !== "chrome" && browser !== "edge") {
  throw new Error("Choose a supported browser: chrome or edge.");
}
const output = path.join(
  buildRoot,
  `${browser}-safe-${Date.now()}-${randomUUID().slice(0, 8)}`,
);
const staging = await mkdtemp(path.join(tmpdir(), `lantern-${browser}-build-`));
const stagedDist = path.join(staging, "dist");
const compiler = path.join(
  extensionRoot,
  "node_modules",
  "typescript",
  "bin",
  "tsc",
);
const sharedFiles = [
  "manifest.json",
  "popup.html",
  "popup.css",
  "sidepanel.html",
  "sidepanel.css",
];

try {
  await mkdir(buildRoot, { recursive: true });
  const result = spawnSync(
    process.execPath,
    [
      compiler,
      "--project",
      path.join(extensionRoot, "tsconfig.json"),
      "--outDir",
      stagedDist,
    ],
    { cwd: extensionRoot, stdio: "inherit" },
  );
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`TypeScript compilation failed with exit code ${result.status}.`);
  }

  await mkdir(output, { recursive: false });
  for (const file of sharedFiles) {
    await cp(
      path.join(extensionRoot, file),
      path.join(output, file),
      { errorOnExist: true, force: false },
    );
  }
  await cp(stagedDist, path.join(output, "dist"), {
    recursive: true,
    errorOnExist: true,
    force: false,
  });
  await cp(path.join(extensionRoot, "assets"), path.join(output, "assets"), {
    recursive: true,
    errorOnExist: true,
    force: false,
  });
  console.log(`Created isolated ${browser} build at ${output}`);
} finally {
  await rm(staging, { recursive: true, force: true });
}
