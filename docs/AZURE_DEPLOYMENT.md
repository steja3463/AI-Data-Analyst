# Deploy AI Data Analyst to Azure

Use one Linux App Service for the React frontend and FastAPI backend, plus Azure Database for PostgreSQL Flexible Server for accounts, chat history, and analysis records. The deployment package serves the frontend and API over one HTTPS origin. It uses your existing Gemini integration for model calls.

## 1. Check the trial and create resources

1. In Azure Portal, open **Subscriptions** and confirm that your Free Trial is selected. Check the remaining credit and expiry in **Cost Management + Billing**. Eligible trials start with $200 for 30 days. Check the amount shown on each resource's **Review + create** page. App Service Basic B1 uses trial credit, and Gemini usage is billed or limited separately by Google. [Azure trial billing](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/avoid-charges-free-account) · [App Service pricing](https://azure.microsoft.com/en-us/pricing/details/app-service/linux/) · [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing)
2. Create a resource group named `rg-ai-data-analyst`. Choose an Azure region that offers both Linux B1 and PostgreSQL Burstable on your subscription. Keep the two services in the same region.
3. Create a **Web App** with a globally unique name, **Publish** set to **Code**, **Runtime stack** set to **Python 3.12**, and **Operating System** set to **Linux**. Select **Basic B1** and keep the plan at one instance. Enable **HTTPS Only** and **Always On** in the app's configuration. Copy the **Default domain** from **Overview**. [Python App Service quickstart](https://learn.microsoft.com/en-us/azure/app-service/quickstart-python) · [App Service settings](https://learn.microsoft.com/en-us/azure/app-service/configure-common)
4. Create an **Azure Database for PostgreSQL flexible server** in the same resource group. Choose **Development**, **Burstable B1ms**, and **32 GB** storage if available under your trial's PostgreSQL allowance. Select PostgreSQL **16** if offered, use PostgreSQL password authentication, and create a strong password. The built-in `postgres` database can serve this dedicated pilot. Leave high availability off and check the compute and storage estimate before creating it. [Azure free account allowances](https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account) · [PostgreSQL Flexible Server quickstart](https://learn.microsoft.com/en-us/azure/postgresql/configure-maintain/quickstart-create-server)
5. Copy the Web App's **Outbound IP Addresses** from **Overview → Properties**. In the PostgreSQL server's **Networking** page, select **Public access (allowed IP addresses)** and add a firewall rule for each outbound IP, with the same start and end IP. Leave **Allow public access from any Azure service within Azure to this server** unchecked. Update those rules if you change the App Service plan or its outbound addresses. [PostgreSQL firewall configuration](https://learn.microsoft.com/en-us/azure/postgresql/security/security-firewall-rules) · [Identify App Service outbound IPs](https://learn.microsoft.com/en-us/azure/app-service/overview-inbound-outbound-ips)

## 2. Configure the Web App

In **Settings → Environment variables → App settings**, add the following and apply the changes. Enter actual secrets only in Azure. Generate a signing secret locally with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

| Name | Value |
| --- | --- |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` |
| `DATABASE_URL` | `postgresql+psycopg2://USER:ENCODED_PASSWORD@SERVER.postgres.database.azure.com:5432/postgres?sslmode=require` |
| `JWT_SECRET_KEY` | The generated signing secret |
| `PARQUET_STORAGE_DIR` | `/home/aba-data/parquet` |
| `PRIVACY_MODE` | `standard` |
| `LLM_PRIMARY` | `gemini` |
| `LLM_FALLBACKS` | `gemini` |
| `GEMINI_API_KEY` | An active Google Gemini API key |
| `GEMINI_MODEL` | A model enabled for your key. The app defaults to `gemini-2.5-flash`. |
| `ENABLE_GEMINI_HEALTH_CHECK` | `false` |

Replace `USER`, `ENCODED_PASSWORD`, and `SERVER` in the database URL. URL-encode the password component if it contains reserved characters such as `@`, `/`, `%`, or `#`. Make sure the deployment setting `WEBSITE_RUN_FROM_PACKAGE` is absent so ZIP deployment can run the Python build. [Azure ZIP build settings](https://learn.microsoft.com/en-us/azure/app-service/deploy-zip) · [Python build and writable paths](https://learn.microsoft.com/en-us/azure/app-service/configure-language-python)

If you use Azure AI Content Safety, add both `AZURE_CONTENT_SAFETY_ENDPOINT` and `AZURE_CONTENT_SAFETY_KEY` from the same resource. Use the resource's base endpoint URL and a current key. Leave both unset if you choose to run the pilot without this optional integration. The app will withhold analysis when a configured Azure Content Safety check fails. [Azure AI Content Safety quickstart](https://learn.microsoft.com/en-us/azure/ai-services/content-safety/quickstart-text)

In **Settings → Configuration → Stack settings**, save this startup command.

```sh
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

PostgreSQL stores each account’s dataset versions, active selection, and saved conversations. When Blob Storage is configured, new dataset files are stored in the private container. Otherwise, the app saves them under `PARQUET_STORAGE_DIR` and can recover them after a worker restart when that folder is persistent. Files uploaded before the workspace migration may need to be uploaded again. Keep the configured local storage directory available if it already contains saved versions.

To enable Blob Storage, create a private container and turn on the Web App’s **System assigned** managed identity under **Identity**. Assign **Storage Blob Data Contributor** to that identity at the container scope. Add `DATASET_BLOB_CONTAINER_URL` to the Web App’s app settings, for example `https://ACCOUNT.blob.core.windows.net/analyst-datasets`. New versions use the container, and existing versions continue to use their original storage. [Azure Blob Storage with Python](https://learn.microsoft.com/en-us/azure/storage/blobs/storage-quickstart-blobs-python)

## 3. Upload and deploy

If you already have `ai-data-analyst-azure.zip`, use it directly. To rebuild it from the updated checkout, open PowerShell in the project root. Use Node 22.12 or later in the 22.x line.

```powershell
npm.cmd ci --prefix frontend
python scripts/package_azure.py (Join-Path $env:TEMP 'ai-data-analyst-azure.zip')
```

1. Open **Cloud Shell** from the Azure Portal toolbar, select **Bash**, and choose **No storage account required** if prompted. If this is your first Cloud Shell session, Azure may ask you to register the `Microsoft.CloudShell` resource provider on the subscription. [Cloud Shell setup](https://learn.microsoft.com/en-us/azure/cloud-shell/get-started/ephemeral)
2. Select **Manage files → Upload** and upload the ZIP. Set the second variable below to your Web App name, then run the deployment command. Azure installs the archive's root Python requirements and starts the app using your startup command. [Cloud Shell file upload](https://learn.microsoft.com/en-us/azure/cloud-shell/use-the-shell-window) · [ZIP deployment](https://learn.microsoft.com/en-us/azure/app-service/deploy-zip)

```bash
RG=rg-ai-data-analyst
APP=your-web-app-name
az webapp deploy --resource-group "$RG" --name "$APP" --src-path "$HOME/ai-data-analyst-azure.zip" --type zip
```

## 4. Verify the deployment

1. Open `https://<your-default-domain>/health`. Expect HTTP 200 and `"status":"ok"`. In the Web App's **Health check** settings you can use `/health` for the platform probe.
2. Open the site's home page, register a test account, complete MFA, and upload a sample sales CSV or XLSX. Ask for the top three products by sales. Ask for a monthly forecast using a sample with enough dated history, and ask one relevant follow-up. Test an irrelevant question and verify it is blocked before model calls.
3. Open the conversation from history and check **View evidence** for the source version and supporting results. Restart the Web App, open the saved chat again, and check that its original dataset version is available for follow-up questions.

| Symptom | Where to check |
| --- | --- |
| Default Azure page or 503 | Check **Deployment Center → Logs** for the build and **Monitoring → Log stream** for Python startup. Enable application logging if the stream is empty. Confirm Python 3.12 and the exact startup command. |
| Dependency install error | Confirm `SCM_DO_BUILD_DURING_DEPLOYMENT=true`, `requirements.txt` at the ZIP root, and capture the first pip error from the deployment log. |
| Database connection timeout | Compare the Web App's outbound IPs with the PostgreSQL firewall rules. For an authentication error, check the username, encoded password, and database name. |
| Analysis fails while the UI and login work | Check that the configured Gemini model is enabled for the key, that the provider has quota, and that the Content Safety endpoint and key belong to the same resource if enabled. |
| Large analysis returns a gateway timeout | Retest with a smaller sample and check the runtime logs. Azure App Service frontends have an idle request timeout, so a long-running synchronous analysis can outlast the HTTP request. |

[App Service diagnostics](https://learn.microsoft.com/en-us/azure/app-service/troubleshoot-diagnostic-logs) · [App Service request settings](https://learn.microsoft.com/en-us/azure/app-service/reference-app-settings)

Review **Cost Management** after your first round of tests. If you retire the pilot and no longer need its data, delete its dedicated resource group to remove both the App Service plan and database. [Manage and delete a resource group](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/manage-resource-groups-portal)

## Repeat deployments from GitHub

The **Deploy AI Data Analyst to Azure** workflow runs backend tests and builds the same ZIP on pushes to `main`. Once configured, it deploys the tested ZIP and checks the live `/health` route. It can also be run manually from **Actions → Deploy AI Data Analyst to Azure → Run workflow → main**.

1. In Azure Portal, create a **user-assigned managed identity** in `rg-ai-data-analyst`. For example, name it `id-ai-data-analyst-github`. In the identity's **Federated credentials**, add a credential using **GitHub Actions deploying Azure resources**. Set **Organization** to `steja3463`, **Organization ID** to `191082184`, **Repository** to `AI-Data-Analyst`, **Repository ID** to `1492439228`, **Entity type** to **Branch**, and **Branch** to `main`. Keep the default Azure audience. Confirm the subject is `repo:steja3463@191082184/AI-Data-Analyst@1492439228:ref:refs/heads/main`. [Configure Azure federation](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect) · [GitHub immutable OIDC subjects](https://docs.github.com/en/actions/reference/security/oidc)
2. On the **Web App**, open **Access control (IAM) → Add role assignment**. Select **Website Contributor**, assign access to **Managed identity**, and select the identity you created. This grants access at the Web App scope. [App Service deployment roles](https://learn.microsoft.com/en-us/azure/app-service/deploy-github-actions?tabs=openid)
3. In the GitHub repository, open **Settings → Secrets and variables → Actions → Secrets**. Add `AZURE_CLIENT_ID` with the identity's **Client ID**, `AZURE_TENANT_ID` with the Azure **Tenant ID**, and `AZURE_SUBSCRIPTION_ID` with the ID of the subscription that owns the Web App. Keep database and model credentials in Azure Web App settings.
4. In the same GitHub settings, add `AZURE_WEBAPP_NAME` as a repository variable or secret with the Web App's exact name. Add it last. The workflow runs the build and skips deployment until the name is configured.
5. In GitHub **Actions**, run the workflow on `main`. Open the **deploy** job and verify that **Sign in to Azure**, **Deploy ZIP**, and **Verify the live app** succeed. Future pushes to `main` then deploy automatically.
