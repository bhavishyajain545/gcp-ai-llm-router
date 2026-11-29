#!/usr/bin/env bash
# Remove this project's workloads and Terraform. The cluster, tunnel, Keycloak and audit dataset belong to project 1.
set -uo pipefail
cd "$(dirname "$0")"
tfv() { grep -E "^$1" terraform/terraform.tfvars | cut -d'"' -f2; }
PROJECT_ID="$(tfv project_id)" REGION="$(tfv region)"
gcloud container clusters get-credentials ai-platform --region "$REGION" --project "$PROJECT_ID" >/dev/null 2>&1 && \
  kubectl delete namespace llm --ignore-not-found --timeout=5m
terraform -chdir=terraform destroy -input=false -auto-approve 2>&1 | grep -E "Destroy complete|Error"
echo "left: the shared cluster (project 1), DNS records llm/chat.* in the tunnel config (remove there if the series ends)"
