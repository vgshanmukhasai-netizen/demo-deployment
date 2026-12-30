# Architecture, Multi-Tenant ERP Synchronization & Cloud Evaluation

## 1. Platform Overview

**CAMPUS AI** (*"One Intelligent Platform. Every Campus. Every Service."*) combines:
1. **Multi-University SaaS Platform & RAG Engine**: Strictly isolated per-institution knowledge bases, personalized student dashboards, role-based access control (Student, Tenant ERP Admin, Super Admin), and an 8-stage incremental ERP synchronization service.
2. **Terraform-Driven AWS Infrastructure as Code (IaC)**: Declarative reusable Terraform modules (`network`, `ecr`, `storage`, `iam`, `alb`, `ecs`, `monitoring`) with S3 + DynamoDB state locking, dev/prod environment separation, GitHub Actions CI/CD, and CloudWatch Embedded Metric Format (EMF) observability.

```mermaid
flowchart LR
    subgraph Users["Users & Institutions"]
        S["Student / Staff"]
        TA["University ERP Admin"]
        SA["Platform Super Admin"]
    end

    subgraph AWS["AWS Cloud (Provisioned via Terraform)"]
        ALB["Application Load Balancer"]
        ECS["ECS Fargate Tasks (FastAPI + RAG)"]
        DOCDB["Amazon DocumentDB 5.0 (Managed MongoDB, Multi-AZ, KMS, 35d Backups)"]
        EFS["Amazon EFS (Encrypted Shared Volume + AWS Backup)"]
        S3["Amazon S3 (Versioned Tenant KBs & DB Snapshots)"]
        BR["Amazon Bedrock (Nova Lite + Titan Embeddings)"]
        CW["CloudWatch Logs, EMF Metrics & Alarms"]
    end

    subgraph ERPs["Authorized Institutional Data Sources"]
        KLERP["KLERP / Authorized Exports"]
        UNIB["Partner University B ERP / API / DB"]
    end

    S --> ALB --> ECS
    TA --> ALB
    SA --> ALB
    ECS --> DOCDB
    ECS --> EFS
    ECS --> S3
    ECS --> BR
    ECS --> CW
    KLERP -->|"Scheduled / Upload / Webhook"| ECS
    UNIB -->|"Authorized Sync"| ECS
```

---

## 2. Multi-Tenant Isolation Model

Every tenant (`tenant_id`) maintains strictly isolated resources:

| Layer | Isolation Mechanism |
|---|---|
| **Authentication & Sessions** | Sessions bind `(user_id, tenant_id, role)`. `require_tenant_member` rejects cross-tenant requests with `HTTP 403`. |
| **Credential Safety** | External university ERP passwords and CAPTCHA responses are **never** collected or stored. Direct ERP mode redirects securely to the official university portal (`https://newerp.kluniversity.in/`), while SSO assertions use HMAC-SHA256 verification. |
| **Vector Store & RAG** | `TenantManager` instantiates an independent `CampusAssistant` (`VectorStore` + `IntentClassifier` + `sources`) per `tenant_id` in `artifacts/tenants/<tenant_id>/`. |
| **Chat History & Audit Trail** | `chat_history`, `kb_documents`, `erp_connectors`, and `sync_runs` enforce composite keys and `WHERE tenant_id = ?` filters. |

---

## 3. 8-Stage Automatic ERP Data Synchronization

```
ERP SYSTEM -> DATA CONNECTOR -> DATA EXTRACTION -> CHANGE DETECTION
  -> DATA CLEANING -> EMBEDDING GENERATION -> VECTOR DATABASE UPDATE -> UPDATED AI KNOWLEDGE BASE
```

1. **Supported Connectors**: Permitted export directories (`scheduled_export`), administrator CSV/JSON/Markdown uploads (`admin_upload`), authorized REST APIs (`authorized_api` via env-var Bearer tokens), authorized read-only SQL views (`authorized_db`), and HMAC-SHA256 verified webhooks (`POST /api/webhooks/erp/{tenant_id}`).
2. **SHA-256 Change Detection & Incremental Re-Indexing**: Each normalized record is hashed (`sha256(category|source_id|text)`) and compared against `kb_documents`. Unchanged records are skipped (`0` embedding calls); only `+added` and `~updated` records are embedded and merged via `VectorStore.apply_delta()`, while `_deleted=true` / outdated records are pruned.
3. **Resilience**: If extraction, validation, or embedding fails, the engine marks status `RED`, logs an integration error, increments `failed_attempts`, and **retains the last verified knowledge base snapshot** with zero chat downtime.

---

## 4. Evaluation Results (KL University Verified Dataset)

Evaluated via `python app/scripts/evaluate.py` using `group_id`-stratified hold-out splits (preventing question-paraphrase leakage):

| Metric | Result | Notes |
|---|---|---|
| **Intent Classification Accuracy** | **100.0%** (`macro-F1: 1.00`) | 17 intents, 2,579 train / 643 stratified test |
| **RAG Retrieval `hit@4` (All FAQs)** | **93.89%** (`hit@1: 82.08%`) | Across 491 verified FAQ queries over 573 indexed chunks |
| **Answer Token F1 (Held-Out Groups)** | **0.828** | 48 held-out `group_id` clusters |
| **Local Response Latency (`p50` / `p95`)** | **1.1 ms / 1.6 ms** | Extractive + TF-IDF mode |

### Terraform IaC vs. Manual AWS Console Comparison

| Dimension | Manual AWS Console Setup | Terraform IaC Blueprint (`infra/`) |
|---|---|---|
| **Initial Provisioning Time** | ~2.5 – 4 hours (VPC, subnets, IAM, ALB, ECR, ECS, alarms) | **~6 – 8 minutes** (`terraform apply`) |
| **Configuration Drift & Errors** | High risk of missing SG rules, IAM wildcards, or subnet mismatches | **Eliminated** (`terraform fmt`, `validate`, `plan` in CI) |
| **Disaster Recovery Time (RTO)** | 1 – 2 hours manual reconstruction | **< 8 minutes** reproducible re-creation from S3 state |
| **Idle / Off-Peak Cost Control** | Manual cleanup prone to orphaned NAT/EIP/ALB charges | Single-command `terraform destroy` + Fargate Spot (`dev.tfvars` ~$18–$24/mo) |
| **Multi-Department Reusability** | Copy-by-hand per department | Parameterized modules + multi-tenant onboarding in minutes |
