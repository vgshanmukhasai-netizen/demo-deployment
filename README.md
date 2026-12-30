# CAMPUS AI — Multi-University AI ERP Assistant Platform

> **“One Intelligent Platform. Every Campus. Every Service.”**  
> **Course**: Generative AI and Platform Engineering (`25SC2107E`) — KL Deemed to be University (KLEF)

Campus AI is a **multi-tenant Retrieval-Augmented Generation (RAG) & ERP Synchronization platform** packaged with a complete **Terraform AWS Infrastructure-as-Code (IaC)** blueprint. It ships with KL University's verified 2026–27 dataset (`573` indexed documents across fees, scholarships, hostels, library, academics, placements, KLERP modules, and student support) while allowing any university or college to onboard with strict tenant-level data isolation.

---

## Key Capabilities

1. **Multi-University SaaS Landing Page (`CAMPUS AI`)**
   - **Option A — Choose Your University**: Dynamic university cards showing logo, campus location, ERP connection badge, live knowledge-base sync status, and access gateway (pre-seeded with **KL University (KLEF)** and dynamically updated as new institutions are approved).
   - **Option B — New Institution Onboarding**: Interactive registration workflow supporting both institutions **with an existing ERP** (API/Export/DB metadata) and institutions **without an ERP** (administrator-reviewed AI-ERP onboarding request).
2. **KL University ERP Login Experience & Strict Credential Safety**
   - Visual design modeled after the KL University ERP login interface (blue & white theme, Student/Employee ID, Password, wavy verification code canvas, Forgot Password, Parent Registration, and MFA Registration links).
   - **Zero ERP Password Storage**: Campus AI never collects or stores students' actual KLERP passwords or CAPTCHA responses. Users can launch the **Official KLERP Redirect (`https://newerp.kluniversity.in/`)**, exchange cryptographically signed **HMAC-SHA256 OIDC/SSO assertions**, or sign in with **Authorized Campus AI Institutional Directory** accounts (salted PBKDF2-HMAC-SHA256).
3. **Personalized Student Dashboard**
   - Displays *"Welcome to KL University Campus AI"*, student profile card (Name, Student ID, Department, Academic Year, Section), and **10 connected campus service modules**: *AI Chat Assistant, Fee Payments, Attendance, Examination, Timetable, Library, Hostel, Placements, Academic Information,* and *Student Services*—all wired to the tenant-isolated AI assistant with verified source citations and ERP deep links.
4. **Automatic 8-Stage ERP Data Synchronization & Admin Dashboard**
   - Pipeline: `ERP System → Data Connector → Data Extraction → Change Detection → Data Cleaning → Embedding Generation → Vector DB Update → Updated AI Knowledge Base`.
   - SHA-256 per-record change detection (`+added`, `~updated`, `-deleted`, `unchanged`) re-indexes **only changed documents**.
   - Supports configurable schedules (`15m`, `30m`, `1h`, `6h`, `Daily`, `Manual`), CSV/JSON/Markdown admin uploads, authorized REST APIs, read-only SQL views, and HMAC-verified webhooks (`POST /api/webhooks/erp/{tenant_id}`).
   - **Failure Resilience**: If a sync fails, status turns `RED` with a warning while **retaining the last verified dataset** uninterrupted.
5. **Super Administrator Multi-Institution Control Plane**
   - Review and approve/reject institution registrations (approval automatically provisions an isolated tenant workspace, vector store, ERP connector, and tenant admin account), activate/deactivate campuses, monitor AI usage & latency, browse live MongoDB collections, and trigger/export cloud snapshots.
6. **Zero-Data-Loss MongoDB + AWS Cloud & Terraform Architecture**
   - **Backend Database (`pymongo` + Amazon DocumentDB 5.0 / MongoDB Atlas)**: Every entity (`tenants`, `users`, `sessions`, `erp_connectors`, `kb_documents`, `sync_runs`, `institution_requests`, `chat_history`, `audit_logs`) is stored in indexed MongoDB collections via [mongo_store.py](file:///d:/CampusAi-GenAi/app/campus_ai/mongo_store.py).
   - **Triple-Layer Zero-Data-Loss Guarantee**:
     1. **AWS Managed Cloud Database** ([infra/modules/database/main.tf](file:///d:/CampusAi-GenAi/infra/modules/database/main.tf)): Amazon DocumentDB 5.0 (MongoDB-compatible) with KMS encryption at rest, TLS in transit, Secrets Manager credential injection, Multi-AZ failover instances (`prod.tfvars`), `35-day` point-in-time automated backups, deletion protection, and mandatory final snapshot.
     2. **Persistent Shared Filesystem & Versioned S3 Cloud Backups** ([infra/modules/efs/main.tf](file:///d:/CampusAi-GenAi/infra/modules/efs/main.tf), [infra/modules/storage/main.tf](file:///d:/CampusAi-GenAi/infra/modules/storage/main.tf)): Encrypted Multi-AZ Amazon EFS with AWS Backup enabled mounted at `/srv/artifacts` + versioned S3 snapshots (`S3_BACKUP_URI`).
     3. **Local WAL Mirror & Cold-Start Vector Reconstruction**: Dual-writes to a local WAL mirror + atomic JSON checkpoint and reconstructs every tenant's `VectorStore` directly from MongoDB's `kb_documents` collection on startup—even after complete container replacement.
   - Modular Terraform (`infra/modules/{network,ecr,storage,database,efs,iam,alb,ecs,monitoring}`), S3 + DynamoDB state locking (`infra/bootstrap`), `dev.tfvars` / `prod.tfvars`, multi-stage `Dockerfile`, and GitHub Actions workflow (`.github/workflows/ci-cd.yml`).

---

## Project Structure

```text
CampusAi-GenAi/
├── app/
│   ├── campus_ai/
│   │   ├── api.py              # FastAPI multi-tenant REST API, RBAC, SSO & webhooks
│   │   ├── config.py           # Environment-driven configuration (local & AWS Bedrock)
│   │   ├── embeddings.py       # TF-IDF (sklearn / pure-NumPy) & Amazon Bedrock Titan v2
│   │   ├── intent.py           # 17-class intent classifier
│   │   ├── knowledge.py        # CSV/JSON/MD loaders & record normalizers
│   │   ├── llm.py              # Amazon Bedrock Converse LLM + extractive fallback
│   │   ├── metrics.py          # CloudWatch Embedded Metric Format (EMF) emitter
│   │   ├── platform_db.py      # Multi-tenant SQLite store, PBKDF2 auth & audit log
│   │   ├── rag.py              # Tenant-isolated RAG pipeline + guardrails + ERP links
│   │   ├── sync_engine.py      # 8-stage ERP synchronization & delta vector updater
│   │   ├── tenant_manager.py   # Multi-university orchestrator & background scheduler
│   │   └── static/             # SaaS Landing, KLERP Login, Student, Sync & SuperAdmin UI
│   ├── scripts/
│   │   ├── build_index.py      # Prebuild vector index & optional S3 upload
│   │   └── evaluate.py         # Benchmark intent accuracy, retrieval hit@k & F1
│   └── tests/                  # Unit & end-to-end multi-tenant verification tests
├── data/
│   ├── kl_university_datasets/ # Verified KL University 2026-27 knowledge base (19 files)
│   └── sample_erp_updates/     # Sample delta CSVs (add / modify / delete) for sync testing
├── docs/
│   └── architecture_and_evaluation.md
├── infra/                      # Terraform AWS IaC (VPC, ALB, ECS Fargate, ECR, S3, IAM, CW)
├── Dockerfile                  # Multi-stage non-root production container
└── .github/workflows/ci-cd.yml # Automated test, terraform validate/plan & ECR/ECS deploy
```

---

## Quick Start (Local Development)

1. **Start the Platform Server**:
   ```powershell
   cd app
   uvicorn campus_ai.api:app --host 127.0.0.1 --port 8000 --reload
   ```
   Open **http://127.0.0.1:8000** in your browser.

2. **Verified Sandbox Accounts for Local Testing** *(override via environment variables in production)*:
   | Role | Portal | Username / ID | Default Dev Password | Env Variable Override |
   |---|---|---|---|---|
   | **KL Student** | KL University Card | `2520030341` *(VG Shanmukhasai)* | `CampusAI@2026` | `CAMPUS_AI_DIRECTORY_PIN` |
   | **KL Student** | KL University Card | `2520030468` *(K. Rahul)* | `CampusAI@2026` | `CAMPUS_AI_DIRECTORY_PIN` |
   | **KL Student** | KL University Card | `2520030306` *(Ch Sahasra Gayathri)* | `CampusAI@2026` | `CAMPUS_AI_DIRECTORY_PIN` |
   | **KL ERP Sync Admin** | KL Card / Admin Portal | `klu_admin` | `KluAdmin@2026` | `CAMPUS_AI_KLU_ADMIN_PASSWORD` |
   | **Super Admin** | Admin / Control Plane | `super_admin` | `SuperAdmin@2026` | `CAMPUS_AI_SUPER_ADMIN_PASSWORD` |

3. **Run End-to-End Verification & RAG Evaluation**:
   ```powershell
   python app/tests/test_multi_tenant_platform.py
   python app/scripts/evaluate.py --sample 60
   ```

---

## Deploying to AWS with Terraform

```bash
# 1. One-time remote state bucket + DynamoDB lock table
cd infra/bootstrap
terraform init && terraform apply

# 2. Initialize & deploy environment (dev or prod)
cd ..
terraform init -backend-config=envs/dev.s3.tfbackend
terraform apply -target=module.ecr -target=module.storage -var-file=envs/dev.tfvars

# 3. Build & push container image to Amazon ECR
REPO_URL=$(terraform output -raw ecr_repository_url)
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin "${REPO_URL%/*}"
docker build -t "$REPO_URL:latest" ..
docker push "$REPO_URL:latest"

# 4. Provision full VPC, ALB, ECS Fargate & CloudWatch stack
terraform apply -var-file=envs/dev.tfvars
```
