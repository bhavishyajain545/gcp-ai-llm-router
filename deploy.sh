#!/usr/bin/env bash
# LLM router on the shared ai-platform cluster (run from WSL/Linux; project 1's cluster and Keycloak must exist).
#   ./deploy.sh              # terraform -> base (gateway, router, configs) -> images v1 -> apps (guard, chat) -> smoke
#   ./deploy.sh base         # namespace, gateway + semantic router (public images), their configmaps
#   ./deploy.sh images [TAG] # build guard + chat with Cloud Build and roll them to TAG
#   ./deploy.sh apps         # guard + chat (needs images)
set -euo pipefail
cd "$(dirname "$0")"
MODE="${1:-full}"
tfv() { grep -E "^$1" terraform/terraform.tfvars | cut -d'"' -f2; }
export PROJECT_ID="$(tfv project_id)" REGION="$(tfv region)" DOMAIN="$(tfv domain)"
export REGISTRY="${REGION}-docker.pkg.dev/${PROJECT_ID}/apps"
export IMAGE_TAG="$(cat .image_tag 2>/dev/null || echo v1)"
SUB_VARS='${PROJECT_ID} ${REGION} ${DOMAIN} ${REGISTRY} ${IMAGE_TAG} ${CONFIG_SHA} ${VSR_SHA} ${RAILS_SHA}'
say() { printf '\n== %s\n' "$*"; }
k() { kubectl "$@"; }
apply_tpl() { envsubst "$SUB_VARS" < "$1" | k apply -f -; }
creds() { gcloud container clusters get-credentials ai-platform --region "$REGION" --project "$PROJECT_ID" >/dev/null 2>&1; }

secrets() {
  local json; json="$(gcloud secrets versions access latest --secret platform-secrets --project "$PROJECT_ID")"
  local CS SS
  CS="$(printf '%s' "$json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["OPS_CHAT_CLIENT_SECRET"])')"
  SS="$(printf '%s' "$json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["SESSION_SECRET"])')"
  local MP; MP="$(printf '%s' "$json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["MCP_DB_PASSWORD"])')"
  k -n llm create secret generic chat-secrets --dry-run=client -o yaml --from-literal=CLIENT_SECRET="$CS" --from-literal=SESSION_SECRET="$SS"     --from-literal=MCP_DSN="postgres://mcp:${MP}@postgres.mcp.svc.cluster.local:5432/mcp" | k apply -f - >/dev/null
}

base() {
  say "base: namespace, LLM gateway (front 4000 / egress 4100), semantic router"
  k apply -f k8s/00-namespace.yaml >/dev/null
  envsubst '${DOMAIN} ${PROJECT_ID}' < gateway/config.yaml.tpl > /tmp/llm-gateway.yaml
  export CONFIG_SHA="$(sha256sum /tmp/llm-gateway.yaml | cut -c1-16)"
  k -n llm create configmap llm-gateway-config --dry-run=client -o yaml --from-file=config.yaml=/tmp/llm-gateway.yaml | k apply -f - >/dev/null
  envsubst '${DOMAIN} ${PROJECT_ID}' < vsr/config.yaml.tpl > /tmp/vsr-config.yaml
  export VSR_SHA="$(cat /tmp/vsr-config.yaml vsr/envoy.yaml | sha256sum | cut -c1-16)"
  k -n llm create configmap vsr-config --dry-run=client -o yaml --from-file=config.yaml=/tmp/vsr-config.yaml | k apply -f - >/dev/null
  k -n llm create configmap vsr-envoy --dry-run=client -o yaml --from-file=envoy.yaml=vsr/envoy.yaml | k apply -f - >/dev/null
  apply_tpl k8s/10-llm-gateway.yaml >/dev/null
  apply_tpl k8s/20-vsr.yaml >/dev/null
  k -n llm rollout status deploy/llm-gateway --timeout=5m
  echo "semantic router: first start downloads the classifier (~2.4 GB) into the PVC; watch: kubectl -n llm logs deploy/vsr -c router -f"
}

images() {
  local TAG="${1:-v$(date -u +%m%d%H%M)}"
  say "images $TAG (Cloud Build: guard, chat)"
  gcloud builds submit --project "$PROJECT_ID" --region "$REGION" --config cloudbuild.yaml --substitutions="_TAG=${TAG},_REGION=${REGION}" . --quiet | tail -2
  echo "$TAG" > .image_tag; export IMAGE_TAG="$TAG"
}

apps() {
  say "apps: ledger, presidio-guard, nemo-guard, chat (images $IMAGE_TAG)"
  secrets
  apply_tpl k8s/50-ledger.yaml >/dev/null
  k -n llm create configmap nemo-rails --dry-run=client -o yaml --from-file=config.yml=guards/nemo/rails/config.yml --from-file=prompts.yml=guards/nemo/rails/prompts.yml | k apply -f - >/dev/null
  export RAILS_SHA="$(cat guards/nemo/rails/config.yml guards/nemo/rails/prompts.yml | sha256sum | cut -c1-16)"
  apply_tpl k8s/30-guards.yaml >/dev/null
  apply_tpl k8s/40-chat.yaml >/dev/null
  for d in ledger presidio-guard nemo-guard chat; do k -n llm rollout status deploy/$d --timeout=10m; done
}

case "$MODE" in
  base)   creds; base ;;
  images) images "${2:-}"; creds; apps ;;
  apps)   creds; apps ;;
  full)
    say "terraform"; terraform -chdir=terraform init -input=false >/dev/null; terraform -chdir=terraform apply -input=false -auto-approve | tail -1
    creds; base; images v1; apps; ./smoke.sh ;;
  *) echo "unknown mode $MODE"; exit 2 ;;
esac
