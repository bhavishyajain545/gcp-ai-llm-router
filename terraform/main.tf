# The cluster, VPC, Keycloak, tunnel and audit dataset come from the first project of the series
# (gcp-ai-mcp-gateway). This project adds only what the LLM router needs: a Google identity for Vertex AI calls.
terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.30, < 8"
    }
  }
}

provider "google" {
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}

variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "domain" { type = string }
variable "github_repo" { type = string }

resource "google_project_service" "apis" {
  for_each           = toset(["aiplatform.googleapis.com", "bigquery.googleapis.com", "cloudbuild.googleapis.com", "artifactregistry.googleapis.com"])
  service            = each.value
  disable_on_destroy = false
}

# Every Gemini call of the platform leaves through the egress listener of llm-gateway, which runs as this identity.
resource "google_service_account" "llm_gateway" {
  account_id   = "sa-llm-gateway"
  display_name = "LLM gateway (Vertex AI egress)"
}

resource "google_project_iam_member" "llm_gateway" {
  for_each = toset(["roles/aiplatform.user", "roles/serviceusage.serviceUsageConsumer", "roles/logging.logWriter", "roles/monitoring.metricWriter"])
  project  = var.project_id
  role     = each.value
  member   = google_service_account.llm_gateway.member
}

resource "google_service_account_iam_member" "llm_gateway_wi" {
  service_account_id = google_service_account.llm_gateway.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[llm/llm-gateway]"
}

# Ledger view over the gateway's access log (same sink as project 1: container `agentgateway` in any namespace is
# captured by the mcp sink? no: that sink is namespace mcp only), so this project has its own sink for namespace llm.
resource "google_logging_project_sink" "llm_access" {
  name                   = "llm-gateway-access"
  destination            = "bigquery.googleapis.com/projects/${var.project_id}/datasets/audit"
  filter                 = "resource.type=\"k8s_container\" AND resource.labels.namespace_name=\"llm\" AND (resource.labels.container_name=\"agentgateway\" OR resource.labels.container_name=\"guard\" OR resource.labels.container_name=\"envoy\")"
  unique_writer_identity = true
  bigquery_options {
    use_partitioned_tables = true
  }
}

resource "google_bigquery_dataset_iam_member" "llm_sink_writer" {
  dataset_id = "audit"
  role       = "roles/bigquery.dataEditor"
  member     = google_logging_project_sink.llm_access.writer_identity
}

output "llm_gateway_sa" { value = google_service_account.llm_gateway.email }
