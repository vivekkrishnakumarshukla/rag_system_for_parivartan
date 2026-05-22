# Selenium Java POM → Natural Language Functional Testcases → Playwright TypeScript

This repo migrates a Selenium Java/TestNG Page Object Model project into a clean Playwright TypeScript framework **through natural-language functional testcases first**. It does not directly translate Selenium Java code into Playwright TypeScript. Selenium/TestNG/WebDriver flavor is used only as source evidence and traceability.

## Final generated Playwright structure

```text
generated-playwright/
  src/pages/                  # Playwright page classes; locators live inside page files
  src/fixtures/               # testFixtures.ts and testData.ts
  src/support/api/            # API client support
  src/support/db/             # DB client support
  tests/<module>/             # one .spec.ts per Java test file
  functional_testcases/       # copied generated NL Markdown testcases
  test-data/                  # YAML and JSON test data
  locator-catalog/            # temporary catalog for inspector/crawler locator discovery
  tools/                      # validation, auth, crawler, inspector, repair helpers
  source-map/                 # migration contract and reports
```

Important output rule:

```text
LoginPageTest.java with test1, test2, test3
        ↓
tests/<module>/LoginPageTest.spec.ts with test('test1'), test('test2'), test('test3')
```

## 0. Install Python dependencies

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .
```

Create `.env` from `.env.example`:

```bash
cp .env.example .env
```

Minimum useful settings:

```env
DEEPSEEK_API_KEY=your_deepseek_key
OPENAI_API_KEY=your_openai_key
CHAT_PROVIDER=deepseek
DEEPSEEK_MODEL=deepseek-v4-pro
EMBEDDING_PROVIDER=openai
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
NL_MAX_WORKERS=6
```

For faster deterministic debugging, you can use `--fast-deterministic`. This avoids chat-model calls for NL test-step creation and uses the strict migration contract.

---

# Phase 1 — Ingest and index the existing Selenium Java project

Put your original Selenium project anywhere, for example:

```text
input/selenium-java-project/
  src/
    pages/
    core/
    ui_base/
  tests/
  RootSmokeTest.java
  config/testdata.yaml
```

Run ingestion:

```bash
python -m nl_playwright_rag ingest \
  --selenium-dir input/selenium-java-project \
  --workspace workspace/my_migration
```

Check detected files, including root-level Java files outside folders:

```bash
python -m nl_playwright_rag list-java-files \
  --workspace workspace/my_migration
```

Check detected modules:

```bash
python -m nl_playwright_rag list-modules \
  --workspace workspace/my_migration
```

Important generated files:

```text
workspace/my_migration/chunks.jsonl
workspace/my_migration/vector_store.json
workspace/my_migration/migration-contract.json
workspace/my_migration/migration-contract.md
```

---

# Phase 2 — Generate natural-language functional testcases

## Option A: Generate all functional testcases

```bash
python -m nl_playwright_rag generate-functional-testcases \
  --workspace workspace/my_migration \
  --workers 6
```

Fast deterministic mode:

```bash
python -m nl_playwright_rag generate-functional-testcases \
  --workspace workspace/my_migration \
  --workers 6 \
  --fast-deterministic
```

Output:

```text
workspace/my_migration/functional_testcases/<module>/<JavaClass_testMethod>.md
workspace/my_migration/nl_flows/<module>/<JavaClass_testMethod>.json
```

## Option B: Generate functional testcases for one module

```bash
python -m nl_playwright_rag generate-functional-testcases \
  --workspace workspace/my_migration \
  --module login \
  --workers 6
```

## Option C: Generate functional testcases from one Java file

This works for files in folders and files outside folders.

```bash
python -m nl_playwright_rag generate-functional-testcases \
  --workspace workspace/my_migration \
  --java-file tests/LoginPageTest.java \
  --workers 6
```

Root-level file example:

```bash
python -m nl_playwright_rag generate-functional-testcases \
  --workspace workspace/my_migration \
  --java-file RootSmokeTest.java \
  --workers 6 \
  --fast-deterministic
```

Validate NL output:

```bash
python -m nl_playwright_rag validate-strict \
  --workspace workspace/my_migration \
  --output-dir generated-playwright
```

If Playwright has not been generated yet, NL validation may pass while Playwright validation reports missing output. Continue to Phase 3.

---

# Phase 3 — Generate the final Playwright framework

After functional testcases are generated, use this final one-shot command.

## Option A: Generate the full framework

```bash
python -m nl_playwright_rag generate-framework \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --workers 6 \
  --fast-deterministic
```

## Option B: Generate framework for one module

```bash
python -m nl_playwright_rag generate-framework \
  --workspace workspace/my_migration \
  --output-dir generated-playwright-login \
  --module login \
  --workers 6 \
  --fast-deterministic
```

## Option C: Generate framework from one Java file

```bash
python -m nl_playwright_rag generate-framework \
  --workspace workspace/my_migration \
  --output-dir generated-playwright-login-file \
  --java-file tests/LoginPageTest.java \
  --workers 6 \
  --fast-deterministic
```

You can also use the older alias:

```bash
python -m nl_playwright_rag generate-playwright \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --workers 6 \
  --fast-deterministic
```

What happens during framework generation:

```text
1. Clean generated managed folders only; preserve .env, auth, node_modules, reports.
2. Write Playwright base project.
3. Convert/copy YAML data to test-data/testData.yaml and testData.json.
4. Copy functional_testcases into generated project.
5. Create pages from migration contract.
6. Seed Playwright-native locator objects in src/pages/*.ts.
7. Materialize every page method required by NL steps.
8. Generate grouped specs: one spec file per original Java test file.
9. Scan specs and add any exact missing page methods to the correct imported page file.
10. Run strict validation.
```

---

# Phase 4 — Validate generated Playwright project

```bash
cd generated-playwright
npm install
npx playwright install chromium
npm run check:all
```

Equivalent Python command:

```bash
python -m nl_playwright_rag validate-generated-playwright \
  --output-dir generated-playwright \
  --install
```

Strict source-to-target validation:

```bash
python -m nl_playwright_rag validate-strict \
  --workspace workspace/my_migration \
  --output-dir generated-playwright
```

`validate-strict` repairs page-method materialization by default before validation. To validate without repair:

```bash
python -m nl_playwright_rag validate-strict \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --no-repair
```

Useful reports:

```text
generated-playwright/source-map/page-method-coupling-report.json
generated-playwright/source-map/spec-call-coupling-report.json
generated-playwright/source-map/strict-playwright-validation-report.json
generated-playwright/source-map/generated-playwright-check-report.json
```

---

# Phase 5 — Configure DB/API capability

Generated framework already includes:

```text
src/support/api/apiClient.ts
src/support/db/dbClient.ts
src/fixtures/testFixtures.ts
```

Set `.env` inside generated project:

```env
API_ENABLED=true
API_BASE_URL=https://your-aut/api
API_HEALTH_PATH=/health
API_BEARER_TOKEN=

DB_ENABLED=true
DB_VENDOR=postgres       # postgres or mysql
DB_HOST=localhost
DB_PORT=5432
DB_NAME=appdb
DB_USER=app_user
DB_PASSWORD=secret
```

Check integration helpers:

```bash
npm run doctor:integration
npm run api:health
npm run db:ping
```

---

# Phase 6 — Authenticated AUT locator workflow behind VPN/SSO

The crawler does not bypass SSO and does not need SSO username/password. It reuses a manually authenticated browser session.

## 6.1 Connect VPN first

Make sure your AUT opens in a normal browser from your machine.

## 6.2 Set generated project `.env`

```bash
cd generated-playwright
cp .env.example .env
```

Edit:

```env
BASE_URL=https://your-secure-aut-url
TEST_ID_ATTRIBUTE=data-testid
AUTH_STORAGE_STATE=auth/storage-state.json
CRAWLER_MAX_PAGES=25
CRAWLER_MAX_DEPTH=3
```

## 6.3 Bootstrap SSO session

```bash
npm run auth:bootstrap -- --url https://your-secure-aut-url
```

A headed browser opens. Login manually with SSO/MFA. After successful login, the tool saves:

```text
auth/storage-state.json
```

Do not commit this file.

## 6.4 Crawl authenticated pages and update locator catalog

```bash
npm run crawl:auth
```

The crawler uses the migration contract to decide which page locator targets to collect. If no Selenium `@FindBy` locators exist, it now infers locator targets from page method names like `enterUsername`, `clickSubmit`, and `verifyDashboard`.

## 6.5 Apply locators into page files

```bash
npm run inspector:apply
npm run inspector:validate
npm run check:all
```

Locators are written directly into:

```text
src/pages/*.ts
```

No `pageObjects` folder is used.

---

# Phase 7 — Manual Playwright Inspector/codegen locator refinement

Use this when crawler cannot reach a page or a flow requires manual interaction.

```bash
npm run inspector:locators -- --page LoginPage --url /login
```

Then apply and validate:

```bash
npm run inspector:apply
npm run inspector:validate
npm run check:all
```

You can also run Playwright codegen manually:

```bash
npm run codegen -- https://your-secure-aut-url
```

Copy the best Playwright locator into `locator-catalog/locator-catalog.json`, then run:

```bash
npm run inspector:apply
npm run check:all
```

---

# Phase 8 — Copilot-like LLM repair/self-heal

Use this after TypeScript/Playwright validation finds problems or when you want LLM-assisted script repair in VS Code.

DeepSeek:

```bash
python -m nl_playwright_rag repair-scripts \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --provider deepseek \
  --max-files 1
```

OpenAI:

```bash
python -m nl_playwright_rag repair-scripts \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --provider openai \
  --model gpt-4.1-mini \
  --max-files 1
```

Claude:

```bash
python -m nl_playwright_rag repair-scripts \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --provider claude \
  --model claude-3-5-sonnet-latest \
  --max-files 1
```

Qwen:

```bash
python -m nl_playwright_rag repair-scripts \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --provider qwen \
  --model qwen-plus \
  --max-files 1
```

Dry run:

```bash
python -m nl_playwright_rag repair-scripts \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --provider deepseek \
  --dry-run
```

Repair report:

```text
generated-playwright/source-map/script-repair-report.json
```

---

# Recommended clean full workflow

```bash
rm -rf workspace/my_migration generated-playwright

python -m nl_playwright_rag ingest \
  --selenium-dir input/selenium-java-project \
  --workspace workspace/my_migration

python -m nl_playwright_rag generate-functional-testcases \
  --workspace workspace/my_migration \
  --workers 6 \
  --fast-deterministic

python -m nl_playwright_rag generate-framework \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --workers 6 \
  --fast-deterministic

cd generated-playwright
npm install
npx playwright install chromium
npm run check:all
```

Then locator enhancement:

```bash
cp .env.example .env
# edit BASE_URL and TEST_ID_ATTRIBUTE
npm run auth:bootstrap -- --url https://your-secure-aut-url
npm run crawl:auth
npm run inspector:apply
npm run inspector:validate
npm run check:all
```

Then optional LLM repair:

```bash
cd ..
python -m nl_playwright_rag repair-scripts \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --provider deepseek \
  --max-files 1
```

## Troubleshooting

### Strict Playwright validation failed: Missing Playwright page methods

Run:

```bash
python -m nl_playwright_rag materialize-page-methods \
  --workspace workspace/my_migration \
  --output-dir generated-playwright

python -m nl_playwright_rag validate-strict \
  --workspace workspace/my_migration \
  --output-dir generated-playwright
```

The latest generator also performs this automatically during `generate-framework`.

### No locator targets found in migration contract

This is fixed by inferring locator targets from page methods when no `@FindBy` fields exist. Regenerate the framework and rerun:

```bash
python -m nl_playwright_rag generate-framework \
  --workspace workspace/my_migration \
  --output-dir generated-playwright \
  --fast-deterministic

cd generated-playwright
npm run crawl:auth
```

### Root-level Java file missing

List files first:

```bash
python -m nl_playwright_rag list-java-files --workspace workspace/my_migration
```

Then run file-scoped generation:

```bash
python -m nl_playwright_rag generate-functional-testcases \
  --workspace workspace/my_migration \
  --java-file RootSmokeTest.java \
  --fast-deterministic

python -m nl_playwright_rag generate-framework \
  --workspace workspace/my_migration \
  --output-dir generated-playwright-root \
  --java-file RootSmokeTest.java \
  --fast-deterministic
```
