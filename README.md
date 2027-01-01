# GovPermit

A permit application and review portal for the fictional City of Northbridge. Residents submit a project and supporting file. Agency staff review the same record, document a decision, and issue a downloadable training permit.

**React · TypeScript · FastAPI · PostgreSQL · AWS**

![Resident dashboard showing three permit applications](docs/dashboard.png)

[Sign-in screen](docs/login.png) · [Agency review](docs/review.png) · [Mobile dashboard](docs/phone.png) · [Operations and release gates](docs/operations.md)

## Try the complete workflow

### 1. Prepare your local environment

Use Ubuntu/Linux, Bash, Python 3.12, Node.js 22 or 24, and npm. Verify the prerequisites:

```bash
python3.12 --version
node --version
npm --version
```

Clone the repository if you have not already done so:

```bash
git clone https://github.com/kantinstephane10/govpermit-aws-platform.git
cd govpermit-aws-platform
```

From the repository root, install dependencies and build the frontend:

```bash
npm ci
npm run build
python3.12 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.lock
mkdir -p data
```

### 2. Check port 8000

```bash
sudo ss -ltnp | grep ':8000'
```

If another GovPermit instance is running, stop it with Ctrl+C in its original terminal. If necessary, identify its PID from the output and stop that process with `kill PID` (replace PID with the actual process ID). Do not stop unrelated services.

### 3. Configure the initial reviewer password

Run the following command **by itself**:

```bash
read -rp "Enter reviewer password: " GOV_REVIEWER_PASSWORD
```

At the prompt, type a unique test password between 12 and 128 characters and press Enter. Do not paste the server startup command into the password prompt. This prompt displays the password while typing; use `read -rsp` followed by `echo` instead if you prefer hidden input.

Then run:

```bash
export GOV_REVIEWER_PASSWORD
```

Verify that the variable is populated without printing the secret:

```bash
test -n "$GOV_REVIEWER_PASSWORD" && echo "Reviewer password configured"
```

### 4. Start GovPermit

For a fresh, independent local test, select a new database filename once:

```bash
export GOV_DB="data/permits-$(date +%s).sqlite"
echo "$GOV_DB"
```

Record the printed database path so you can reuse it later. Start the application in the same terminal:

```bash
GOV_MODE=local GOV_LOCAL=1 .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

Wait for `Application startup complete` and `Uvicorn running on http://127.0.0.1:8000`. Keep this terminal running.

### 5. Test the resident workflow

1. Open [GovPermit](http://127.0.0.1:8000) and choose **Create an account**. Use a fictional resident and a unique password.
2. Choose **New application**, select **Building**, enter a project and address, and upload [project.txt](examples/project.txt).
3. Submit the application and save its reference number.

### 6. Test the reviewer workflow

1. Open the same URL in a private browser window or separate browser profile.
2. Sign in as `reviewer@northbridge.test` using the password entered in Step 3.
3. Open the submitted case, check the extracted text and choose **Start review**.
4. Write a decision note and choose **Approve** or **Reject**.
5. Return to the resident dashboard, select **Refresh**, and open the notification. Approved applications include a PDF marked as a training copy.

### 7. Restart and troubleshoot

Stop the server with Ctrl+C. On subsequent startups, reuse the exact database path recorded in Step 4, for example:

```bash
ls -lt data/*.sqlite
```

```bash
export GOV_DB="data/REPLACE-WITH-YOUR-EXISTING-FILENAME.sqlite"
GOV_MODE=local GOV_LOCAL=1 .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

Replace the placeholder with your actual filename. The default database, when GOV_DB is not set, is `data/permits.sqlite`.

- **Invalid reviewer credentials:** The initial password is used when the reviewer is first created. Changing GOV_REVIEWER_PASSWORD does not rotate an existing password. Use the original password or repeat Steps 3–4 with a fresh database for an independent test.
- **Address already in use:** Follow Step 2 before restarting.
- **Missing previous applications:** Verify that GOV_DB points to the same database used previously. A fresh database does not contain earlier accounts or applications.

Only a salted password hash is saved. Keep existing databases if you need their records. Keep the HTTP development server on loopback and use synthetic data only.

## What the app enforces

| Area | Behavior |
| --- | --- |
| Access | Residents can retrieve their own applications and files. Reviewers have a separate queue and cannot submit applications. |
| Workflow | Submitted → In review → Approved or Rejected. A conditional update prevents two reviewers from committing conflicting final decisions. |
| Documents | One single-page PDF or UTF-8 text file up to 1 GiB (1,073,741,824 bytes). Local PDFs and managed PDFs above 2 MiB require selectable text and must pass the resource-limited parser. The text preview is capped at 6,000 characters. |
| Records | Each transition records the actor, time, status and note. An identical submission from the same resident is rejected. |
| Dashboard | Counts, search, status filters, pagination, unread updates and mobile layouts. |
| Managed profile | Cognito sign-in, PostgreSQL, S3 with KMS, SQS, Textract and SES. A separate worker processes durable jobs. |

![A reviewer examining the uploaded plan before a decision](docs/review.png)

## Run checks

```bash
npm run build
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
```

The API suite uses isolated SQLite databases by default. To repeat against PostgreSQL, set `GOV_TEST_DSN` to a **disposable test database** with permission to create schemas. Each test creates and drops its own randomly named schema. The suite uses test doubles for AWS calls and verifies a locally signed ID token.

For the Chromium acceptance test, install the test dependency in the same virtual environment.

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/browser.py
```

Set `GOV_CHROMIUM` to a working Chromium executable if needed. The script starts a temporary server, uses separate browser contexts, restarts the service, verifies downloads and signs out. Set `GOV_SCREENSHOTS` to an existing directory to save screenshots.

## Release scope

This repository contains application code and deployment definitions for a lab. No infrastructure is provisioned by cloning it. The AWS profile needs external identity, networking, storage, monitoring and database configuration. The project has no payment processing, official permit issuance or authorization to handle real citizen records. See the [release checklist](docs/operations.md) before any production decision.
