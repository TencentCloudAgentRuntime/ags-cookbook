FROM node:22-alpine
COPY probe.cjs /probe.cjs
USER node
EXPOSE 8080
ENTRYPOINT ["node", "/probe.cjs"]
