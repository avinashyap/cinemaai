# CinemaAI frontend — Vite build served by nginx
#
# Build context is the REPO ROOT.
#
#   docker build -f docker/frontend.Dockerfile -t cinemaai-frontend .
#
# Build args bake the Vite flags into the bundle. VITE_* values are compiled in
# at build time, not read at runtime, so changing one requires a rebuild — that
# is a Vite property, not a choice made here.

FROM node:20-alpine AS build

WORKDIR /app

# Dependency layer first: source edits must not reinstall node_modules.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./

# Default "backend": a production image always targets the Python Atlas
# orchestrator. "local" (the engine.js fallback) must be passed deliberately.
ARG VITE_ORCHESTRATOR=backend
ARG VITE_LLM_PROVIDER=openai
ARG VITE_SPEECH_PROVIDER=browser
ARG VITE_ATLAS_VOICE_LANG=en-US
ENV VITE_ORCHESTRATOR=$VITE_ORCHESTRATOR \
    VITE_LLM_PROVIDER=$VITE_LLM_PROVIDER \
    VITE_SPEECH_PROVIDER=$VITE_SPEECH_PROVIDER \
    VITE_ATLAS_VOICE_LANG=$VITE_ATLAS_VOICE_LANG

RUN npm run build


FROM nginx:1.27-alpine AS runtime

COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=4s --start-period=5s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
