# Team workspaces and Microsoft sign-in

Open **Team workspaces** in the primary navigation. Create an organization and generate a single-use invitation code for each colleague. Invitations expire after 48 hours and can be revoked by an Admin. Share invitation codes privately.

| Organization role | Permissions |
| --- | --- |
| Admin | Manage members, invitations, and sharing. Analyze shared datasets, download shared reports, and review the organization audit log. |
| Analyst | Analyze shared datasets. Share owned dataset versions and reports with the organization. Download shared reports. |
| Viewer | Inspect shared dataset metadata and download explicitly shared reports. |

The owner controls deletion of each dataset version. Organization sharing grants access to the exact version or report selected. Conversations remain in the author’s account. Membership and permissions are read from the database on every request, including exports. Removing a member revokes their access through that organization.

The team screen offers **Share current report** for the currently opened analysis. Downloading a shared report reads the stored analysis evidence and verifies its integrity hash. The application records dataset uploads and deletion, report export requests, invitations, membership changes, sharing changes, and shared dataset analysis attempts in database audit records. Members can review their own events. Admins can review the organization’s most recent 200 events. Audit records contain identifiers and action metadata.

## Configure Microsoft Entra ID

Microsoft sign-in is optional. Existing password and authenticator sign-in remains available.

1. In Microsoft Entra ID, create a single-tenant **App registration** for the analyst application. Configure a **Web** redirect URI of `https://YOUR_APP_DOMAIN/api/auth/entra/callback`.
2. Create a client secret and save its value in Azure Web App environment variables as `ENTRA_CLIENT_SECRET`. Store the application client ID as `ENTRA_CLIENT_ID` and the directory tenant ID as `ENTRA_TENANT_ID`.
3. Set `ENTRA_REDIRECT_URI` to the exact registered HTTPS callback URI.
4. Save the settings and open the sign-in screen. **Sign in with Microsoft** appears when these settings are complete.
5. Sign in with an account in the configured tenant. Use the invitation code to join your organization. Enforce MFA and other corporate policies through the Enterprise Application’s Conditional Access configuration.

The backend uses MSAL’s authorization-code flow with state and nonce validation, a secure browser cookie, and one-time exchange codes. Microsoft identities are keyed by tenant ID and object ID. An existing local account with a matching email address remains a separate account. The Microsoft account’s internal email identifier uses the `.entra.invalid` domain to avoid linking by a mutable email claim.

Live Microsoft authentication requires the tenant registration, administrator configuration and consent where applicable. Local automated checks exercise the callback using a mocked Microsoft identity provider, including browser binding, replay rejection, and separate account creation.

[MSAL authorization-code flow](https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens) · [Microsoft identity claims](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference)
