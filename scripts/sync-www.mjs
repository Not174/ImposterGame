import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const srcHtml = path.join(rootDir, "imposter_game.html");
const wwwDir = path.join(rootDir, "www");
const destHtml = path.join(wwwDir, "index.html");
const configPath = path.join(wwwDir, "config.js");

if (!fs.existsSync(srcHtml)) {
    console.error("Missing source file:", srcHtml);
    process.exit(1);
}

fs.mkdirSync(wwwDir, { recursive: true });

// Read original game HTML WITHOUT modifying it
let html = fs.readFileSync(srcHtml, "utf-8");

// Ensure viewport-fit=cover for mobile notches / safe areas inside Capacitor copy only
html = html.replace(
    '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
    '<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">'
);

// Inject runtime backend URL bridge right before </head>
const configScriptTag = '    <script src="config.js"></script>\n';
if (!html.includes('src="config.js"')) {
    html = html.replace("</head>", `${configScriptTag}</head>`);
}

// Inject Android hardware/gesture Back button handler right before </body>
const backScriptTag = '    <script src="mobile-back.js"></script>\n';
if (!html.includes('src="mobile-back.js"')) {
    html = html.replace("</body>", `${backScriptTag}</body>`);
}

fs.writeFileSync(destHtml, html, "utf-8");

// Optional: inject BACKEND_URL from environment variable into www/config.js during CI builds
const envBackendUrl = (process.env.BACKEND_URL || "").trim().replace(/\/+$/, "");
if (envBackendUrl && fs.existsSync(configPath)) {
    const cfg = fs.readFileSync(configPath, "utf-8");
    const updated = cfg.replace(
        /const DEFAULT_BACKEND_URL = "[^"]*";/,
        `const DEFAULT_BACKEND_URL = ${JSON.stringify(envBackendUrl)};`
    );
    fs.writeFileSync(configPath, updated, "utf-8");
    console.log(`Injected BACKEND_URL into www/config.js: ${envBackendUrl}`);
}

console.log("Synced imposter_game.html -> www/index.html (original file untouched).");
