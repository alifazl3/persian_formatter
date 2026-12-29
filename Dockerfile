# --- build: compile the Go date-converter to WebAssembly ---
FROM golang:1.24-alpine AS wasm
WORKDIR /src
COPY dateservice/go.mod dateservice/go.sum ./
RUN go mod download
COPY dateservice/ ./
RUN GOOS=js GOARCH=wasm go build -o /out/date.wasm ./wasm \
 && (cp "$(go env GOROOT)/lib/wasm/wasm_exec.js" /out/ 2>/dev/null \
     || cp "$(go env GOROOT)/misc/wasm/wasm_exec.js" /out/)

# --- build: compile TypeScript ---
FROM node:22-alpine AS build
WORKDIR /app/server
COPY server/package.json ./
RUN npm install
COPY server/tsconfig.json ./
COPY server/src ./src
RUN npm run build

# --- production dependencies only ---
FROM node:22-alpine AS prod-deps
WORKDIR /app/server
COPY server/package.json ./
RUN npm install --omit=dev

# --- runtime ---
FROM node:22-alpine
WORKDIR /app/server
ENV NODE_ENV=production
ENV PORT=8080
ENV PUBLIC_DIR=/app/public

COPY --from=prod-deps /app/server/node_modules ./node_modules
COPY --from=build /app/server/dist ./dist
COPY server/package.json ./
# The static frontend lives in its own dir so only these assets are served.
COPY index.html VERSION /app/public/
COPY library.js workspace.js virastar.js reader.js admin.js find.js log.js htmlview.js tts.js tts-worker.js ocr.js ocr-worker.js library.css admin.css log.css htmlview.css tts.css ocr.css /app/public/
# The read-aloud voice (Hezardastan, numpy port): Python files and weights that the browser loads into Pyodide.
COPY tts/py /app/public/tts/py
# Text from images (Ketab OCR): its Python, the three ONNX networks and their manifest.
COPY ocr/py /app/public/ocr/py
COPY ocr/models /app/public/ocr/models
COPY ocr/manifest.json /app/public/ocr/
# PWA assets (manifest, service worker, icons).
COPY manifest.webmanifest sw.js icon.svg icon-192.png icon-512.png apple-touch-icon.png /app/public/
# Go→WASM date converter assets, served at /date.wasm and /wasm_exec.js.
COPY --from=wasm /out/date.wasm /app/public/date.wasm
COPY --from=wasm /out/wasm_exec.js /app/public/wasm_exec.js

# non-root (kadkhoda standard 4): the image's node user, uid 1000
USER node
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/ >/dev/null 2>&1 || exit 1

CMD ["node", "dist/server.js"]
