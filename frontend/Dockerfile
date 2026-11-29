FROM node:20-alpine AS builder

WORKDIR /app

ARG NPM_REGISTRY=""

COPY package.json ./
RUN npm install --legacy-peer-deps --no-audit --no-fund --fetch-retries=5 ${NPM_REGISTRY:+--registry="$NPM_REGISTRY"}

COPY . .
ARG VITE_PUBLIC_ORIGIN=""
ENV VITE_PUBLIC_ORIGIN=$VITE_PUBLIC_ORIGIN
RUN npm run build

FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
