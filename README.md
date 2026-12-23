# CloudVault AI 2.0

**Intelligent Serverless Cloud Storage and Document Management System Using AWS**

CloudVault AI is a Flask application for uploading, organizing, and analyzing documents. It includes a local workspace backed by SQLite and a cloud workspace backed by AWS. The hosted dashboard runs on Render.

[Open the hosted CloudVault dashboard](https://cloudvault-ai-0hb3.onrender.com/)

The hosted dashboard requires sign-in. After signing in, open **Cloud** to use the AWS workspace.

## Features

| Local workspace | AWS workspace |
| --- | --- |
| Multi-file uploads and SHA-256 duplicate detection | Private file storage in Amazon S3 |
| Folders, tags, stars, filters, and recycle bin | IAM-authenticated API for listing, uploading, and downloading files |
| File previews, downloads, renaming, and activity history | Event-driven document processing with AWS Lambda |
| Storage analytics and document analysis | Document metadata and processing status in DynamoDB |
| Questions across documents with supporting excerpts | Temporary download links, S3 versioning and encryption, and CloudWatch logs |

Local document retrieval uses lexical ranking to find relevant excerpts. The AWS processor can optionally send excerpts to Groq for analysis when the uploader gives consent and the sensitive-pattern checks raise no flags.

## Architecture

```mermaid
flowchart TD
    User["Browser"] --> Render["Flask dashboard on Render"]
    Render --> API["Amazon API Gateway"]
    API --> Lambda["API Lambda"]
    Lambda --> S3["Private Amazon S3 bucket"]
    Lambda --> DynamoDB["Amazon DynamoDB"]
    S3 --> Processor["Document processing Lambda"]
    Processor --> DynamoDB
    Lambda --> Logs["Amazon CloudWatch"]
    Processor --> Logs
```

Render signs cloud API requests using AWS credentials. API Gateway checks IAM authorization before invoking the API Lambda. An S3 upload triggers the processing Lambda, which extracts text, checks for sensitive patterns, and updates the document record in DynamoDB. The local workspace maintains its own file catalog in SQLite.

## Technology stack

| Layer | Technologies |
| --- | --- |
| Web application | Python, Flask, HTML, CSS, JavaScript |
| Hosting | Render |
| Cloud backend | Amazon API Gateway, AWS Lambda, Amazon S3, Amazon DynamoDB |
| Security and monitoring | AWS IAM, S3 encryption and versioning, Amazon CloudWatch |
| Infrastructure | Terraform |
| Local storage and AI | SQLite, Groq API |
| Testing | pytest, GitHub Actions |

## Run locally on Windows

Clone the repository, then run the included PowerShell script from the project root.

```powershell
git clone https://github.com/Anweseeta/CloudVault-AI.git
cd CloudVault-AI
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). To try AI analysis, enter your Groq API key when prompted, upload a short non-sensitive PDF or TXT file, and authorize analysis.

If you are migrating from an earlier local installation, stop the old app and copy its `instance` folder into the new project before starting it.

## Deploy the AWS backend

The hosted demo uses **Asia Pacific (Sydney)**, `ap-southeast-2`. A fresh deployment requires the AWS CLI, Terraform, 64-bit Python 3.12 or later, and an AWS identity authorized to provision the resources. Review the Terraform plan and AWS billing settings before applying.

Run these commands from the project root in PowerShell.

```powershell
aws sts get-caller-identity

powershell -ExecutionPolicy Bypass -File .\build-lambda.ps1
cd infra

terraform init
terraform validate
terraform plan -out cloudvault.tfplan
```

After reviewing the plan, apply it and retrieve the API URL.

```powershell
terraform apply cloudvault.tfplan
terraform output -raw api_url
```

To connect the local dashboard to the AWS backend, set the API URL and the deployment region before launching the app from the same PowerShell session.

```powershell
$env:CLOUDVAULT_API_URL = terraform output -raw api_url
$env:AWS_REGION = "ap-southeast-2"

cd ..
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

If your Terraform deployment uses a different region, set `AWS_REGION` to that region.

## Connect Render to AWS

In the Render dashboard, open **CloudVault-AI → Environment** and configure the following variables.

| Variable | Value |
| --- | --- |
| `CLOUDVAULT_API_URL` | API Gateway base URL from `terraform output -raw api_url` |
| `AWS_REGION` | `ap-southeast-2` for the Sydney deployment |
| `AWS_ACCESS_KEY_ID` | Access key ID for the dedicated Render IAM user |
| `AWS_SECRET_ACCESS_KEY` | Matching secret access key |
| `CLOUDVAULT_HOST_PASSWORD` | Password for the hosted dashboard |

The dedicated IAM user uses the `CloudVaultRenderInvoke` policy. It grants `execute-api:Invoke` on these routes for the deployed API's `$default` stage:

- `GET /files`
- `POST /files`
- `GET /files/{fileId}/download`

Keep credential values in Render's environment settings. After saving and deploying, open **Cloud → Refresh status**, upload a small test file, check its processing status under **Cloud documents**, and download it.

### Troubleshooting

| What you see | What to check |
| --- | --- |
| **Cloud connection required** | Check that `CLOUDVAULT_API_URL` is set on the Render service and that the latest deployment is live. |
| **Cloud API unavailable** | Check that `AWS_REGION` matches the API region, both AWS key values belong to the same active key pair, and `CloudVaultRenderInvoke` is attached to the dedicated IAM user. Then check Render logs for the request error. |
| File processing needs investigation | Check the processing Lambda's CloudWatch logs and the corresponding DynamoDB record. |

## Run tests

From the project root after local setup:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The tests use temporary SQLite storage and mock external AI and API responses. The repository also includes a GitHub Actions test workflow.

## Cost and cleanup

AWS resources can consume credits or incur charges depending on the account plan. Use small test files and review AWS Billing during the demo. S3 versioning can retain older object versions.

To remove a deployment you own, export any files you want to keep, remove object versions and delete markers from the project bucket as needed, and review the proposed changes before running `terraform destroy` from `infra`.
