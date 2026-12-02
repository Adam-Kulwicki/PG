# Etap 1: Budowanie aplikacji statycznej Vite/React (natywnie na BUILDPLATFORM, bez emulacji QEMU)
FROM --platform=$BUILDPLATFORM node:20-alpine AS builder
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

# Etap 2: Serwowanie aplikacji SPA + reverse proxy dla backendu Rust/Axum
FROM nginx:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
