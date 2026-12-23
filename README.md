# CloudVault AI 2.0
Intelligent Serverless Cloud Storage and Document Management System Using AWS

## Portfolio demo
The local workspace supports multi-file uploads, SHA-256 duplicate checks for new
uploads, folders, tags, file preview, downloads, rename, stars, recycle bin,
category/status filters, storage analytics, activity history, document analysis
and multi-document retrieval with source excerpts. Existing Flask SQLite file
records and summaries are migrated automatically. Local mode binds to localhost
and is intended for a single user.

The AWS workspace uses a private S3 bucket, IAM-authenticated HTTP API Gateway,
API Lambda, S3-triggered processing Lambda, DynamoDB document records, temporary
download URLs for processed object versions, S3 versioning and encryption, and
CloudWatch logs. It runs from the same dashboard using local AWS credentials.
The current RAG retrieval is lexical ranking, not embedding-based semantic search.
A document analysis samples excerpts to stay within free-tier limits.

## Windows quick start
1. Extract the ZIP into a new folder. To migrate your old files, stop the old app
   and **copy** its inner CloudVault-AI/instance folder into this new project.
2. Open the new project folder in VS Code.
3. Open a PowerShell terminal in that folder. Run:

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

Enter your existing Groq key in the password field. Open http://127.0.0.1:5000.
Upload a non-sensitive short PDF or TXT, open it, authorize the use of Groq,
analyze, and ask a question. The local prototype does not consume AWS credits.
Groq usage is subject to your existing plan's quotas.

## AWS deployment (separate step)
Check your AWS Free plan in Billing and the remaining credits. Configure budget
notifications in the console before deployment. The $5 credit target is a goal,
not a cap. Do not upgrade to a paid plan. The Free plan is limited in duration
and eligible services. No AWS resources have been provisioned from this package.

Install the AWS CLI and Terraform if needed. Configure credentials on your
computer using your AWS administrator/deployment identity (prefer temporary
credentials where available). Never enter credentials in code or GitHub.
Confirm the deployment account and region:

```powershell
aws sts get-caller-identity
aws configure get region
```

Build the Linux Lambda dependencies with the included build script. Use Python
3.12+ on Windows and a 64-bit Python installation.

```powershell
powershell -ExecutionPolicy Bypass -File .\build-lambda.ps1
cd infra
terraform init
terraform validate
terraform plan -out cloudvault.tfplan
```

Review the plan and confirm that the services are available on your Free plan.
Only then run terraform apply cloudvault.tfplan. This creates real billable
resources, potentially consuming credits. Keep the terraform state private
and backed up. To connect the dashboard:

```powershell
$env:CLOUDVAULT_API_URL = terraform output -raw api_url
$env:AWS_REGION = "ap-south-1"
cd ..
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

Use the AWS workspace tab to upload a small text file. Refresh to see the
processing state. View the DynamoDB record and the processor's CloudWatch logs
to demonstrate event-driven processing. The processor extracts text and checks
sensitive patterns without Groq. For automatic Groq summaries, configure
GROQ_API_KEY directly in the processor Lambda's environment variables in the
AWS console (keep the key private). Terraform manages environment configuration,
so reapplying the infrastructure may remove the manually configured key.
Only uploads with explicit consent and no detected flags are sent to Groq.
Flags are heuristic and can't guarantee sensitive-data detection.

A command-line demo is also available:
```powershell
.\.venv\Scripts\python.exe cloud_demo.py $env:CLOUDVAULT_API_URL upload .\notes.txt
.\.venv\Scripts\python.exe cloud_demo.py $env:CLOUDVAULT_API_URL list
```

## Architecture
```mermaid
flowchart TD
  UI[Local Flask dashboard] -->|SigV4 signed requests| API[HTTP API Gateway]
  API --> L[API Lambda]
  L --> D[DynamoDB]
  L -->|Presigned upload| UI
  UI --> S[Private S3 bucket]
  S -->|Object created| P[Processing Lambda]
  P --> D
  P --> G[Groq, optional]
  P --> C[CloudWatch]
  L --> C
```
The local dashboard has its own SQLite file catalog. Cloud files have separate
metadata in DynamoDB. Cloud access is IAM-based for the demo account; Cognito
multi-user login, role-based app permissions, cloud file organization, version
restore UI, semantic embeddings, cloud RAG, budget API dashboard, and automatic
deployment are future work. The test workflow runs on GitHub Actions when pushed.

## Test
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
The tests use temporary SQLite storage and mock external AI/API responses.
They do not provision cloud resources.

## Cost and cleanup
Avoid NAT gateways, EC2 and managed vector databases. Test with small files.
Keep the S3 bucket private, avoid storing sensitive files, and review AWS Billing.
CloudWatch logs have seven-day retention. S3 versioning retains old data.
When finished with the project, export anything you need, delete all S3 object
versions and delete markers from the project bucket (permanent deletion), then
run terraform destroy in infra and review its proposed changes. Verify the
resources have been removed before leaving the account unattended.
