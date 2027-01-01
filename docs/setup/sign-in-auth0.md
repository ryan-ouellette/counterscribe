# Setup: sign in to the real project with Auth0's free plan (platform plan, commit 7)

This makes it possible to sign lineage decisions for real, on a screen: each signature needs a new sign-in with your passkey, at a service that doesn't run on this computer.
Every step here is yours. Claude never signs in, never contacts the service and never sees a secret.

**Nothing in Counterscribe depends on Auth0.** It is an address, a few settings and one secret. Any service that speaks OpenID Connect and passes `check_sign_in.py` works.

**Never write in this repo, in a chat or in a screenshot:** the client secret, a token, or the address your browser shows while you sign in. The secret goes in `.env` only.

Auth0's pages were read on 2026-12-31. Names in its dashboard may have moved since. Where its documentation doesn't confirm a step, the step says so.

| Step | What | Time |
| --- | --- | --- |
| 1 | The account | 5 min |
| 2 | The application, and the secret in `.env` | 10 min |
| 3 | Only one way in | 5 min |
| 4 | Your user | 5 min |
| 5 | Your role | 10 min |
| 6 | The settings here | 5 min |
| 7 | The check, with your passkey | 10 min |
| 8 | Link your signer ID | 2 min |
| 9 | Switch it on | 5 min |
| 10 | Undo all of it | 5 min |

## 1. The account

1. Sign up at [auth0.com](https://auth0.com/pricing) for the **Free** plan. The [pricing page](https://auth0.com/pricing) says that it needs no card and includes passkeys and 5 Actions. It doesn't include role management, so step 5 does that in another way.
   Read its terms yourself.
2. Create a tenant ([Create tenants](https://auth0.com/docs/get-started/auth0-overview/create-tenants)). **Its name can't be changed, and it becomes part of the service's address,** so don't use your own name or an employer's.
3. Turn on a second factor for your Auth0 account. Whoever gets into it can sign in as you, and nothing here can stop that.

## 2. The application

1. **Applications > Applications > Create Application**, type **Regular Web Applications**, name `Counterscribe`
   ([Register regular web applications](https://auth0.com/docs/get-started/auth0-overview/create-applications/regular-web-apps)).
2. In its **Settings** ([Application settings](https://auth0.com/docs/get-started/applications/application-settings)), type exactly:

   | Field | Value |
   | --- | --- |
   | Allowed Callback URLs | `http://127.0.0.1:8511/auth/callback` |
   | Allowed Logout URLs | `http://127.0.0.1:8511/` |

   Port 8511 is the real project's. A practice copy has 8510 and must never be in this list. Auth0's own [example](https://auth0.com/docs/quickstart/webapp/php) uses a callback on 127.0.0.1, and its
   [readiness check](https://auth0.com/docs/deploy-monitor/pre-deployment-checks/production-check-required-fixes) will flag it. That is expected: this app runs on your computer only.
3. **Advanced Settings > Grant Types:** leave only **Authorization Code** ticked ([Update grant types](https://auth0.com/docs/get-started/applications/update-grant-types)).
4. **Credentials** tab: the method is **Client Secret (Basic)** or **(Post)**; both work ([Credentials](https://auth0.com/docs/get-started/applications/credentials)).
5. Save. Copy the **Client Secret** and type this line into `.env` yourself, without spaces. Git ignores that file, and Claude never reads it:

   ```text
   COUNTERSIGN_OIDC_SECRET=the secret
   ```

## 3. Only one way in

An account without a role gets nothing in Counterscribe, even if somebody finds a way to make one. This step makes sure that nobody can.

1. **Turn off open sign-up.** **Authentication > Database > Username-Password-Authentication > Settings**, and turn on **Disable Sign Ups**. *The switch is named in Auth0's
   [advice on connections](https://dev.auth0.com/docs/authenticate/connection-settings-best-practices), but its place only in a
   [community answer](https://community.auth0.com/t/removing-dont-have-an-account-sign-up-from-new-universal-login/121326).*
2. **Turn off every social sign-in.** In the application, open the **Connections** tab. New applications start with every connection switched on. Leave only **Username-Password-Authentication** on
   ([Update application connections](https://auth0.com/docs/get-started/applications/update-application-connections)). A new tenant usually has Google switched on: turn it off here.
3. Look at the result in step 7: the sign-in page must show no **Sign up** and no **Continue with ...** button.

## 4. Your user

1. **Allow passkeys:** **Authentication > Database >** the same connection **> Authentication Methods > Passkey**
   ([Configure passkeys](https://auth0.com/docs/authenticate/database-connections/passkeys/configure-passkey-policy)). It needs Universal Login with **Identifier First**. If the policy has a setting for passkeys *on signup*, leave that blocked.
   **"Progressive enrollment" must be on,** in the same panel. It is what offers the passkey after a sign-in with the password. Auth0's page says that it is on by default: look anyway.
2. **User Management > Users > Create User**, with that connection, your email address and a long, random password
   ([Create users](https://auth0.com/docs/manage-users/user-accounts/create-users)). Don't let the browser save it: a program that controls the browser could use a saved password.
3. The passkey itself comes in step 7: after a sign-in with the password, Auth0 offers to make one. The password stays valid beside it, so keep it in a password manager that asks for a PIN.

## 5. Your role

Roles live in your user's **app metadata**, which [users can't change themselves](https://auth0.com/docs/manage-users/user-accounts/metadata). A small Action copies them into the token.

1. Open your user, **Details** tab, **Metadata** ([View user details](https://auth0.com/docs/users/view-user-details)). In **app_metadata**, *not* user_metadata, type this and save:

   ```json
   { "counterscribe_roles": ["counterscribe-business-owner"] }
   ```
2. **Actions > Library > Create Action > Create Custom Action**, name `Counterscribe role`, trigger **Login / Post Login**
   ([Write your first Action](https://auth0.com/docs/customize/actions/write-your-first-action.md)). Replace the code with this, and put the application's Client ID in its place:

   ```js
   exports.onExecutePostLogin = async (event, api) => {
     if (event.client.client_id !== 'THE CLIENT ID') return;
     const roles = (event.user.app_metadata || {}).counterscribe_roles;
     if (Array.isArray(roles)) api.idToken.setCustomClaim('https://counterscribe.example/roles', roles);
   };
   ```

   It uses [`event.client` and `event.user.app_metadata`](https://auth0.com/docs/actions/reference/post-login/post-login-event-object.md) and
   [`api.idToken.setCustomClaim`](https://auth0.com/docs/get-started/apis/scopes/sample-use-cases-scopes-and-claims.md). The claim's name is shaped like a web address because Auth0
   [doesn't allow a claim called just `roles`](https://auth0.com/docs/secure/tokens/json-web-tokens/create-custom-claims). Nobody ever opens it: `.example` leads nowhere. Counterscribe's `roles_claim` accepts such a name.
3. Press **Deploy**. Then **Actions > Flows > Login**, drag the Action between Start and Complete, and press **Apply**. Without that it never runs.

**What the token that is kept holds.** For a signature, Counterscribe asks for `openid` only. Auth0 then sends
[`sub`, `iss`, `aud`, `exp` and `iat`](https://auth0.com/docs/get-started/apis/scopes/openid-connect-scopes), the number that names the decision (`nonce`), a session number (`sid`),
`auth_time` and your role. No name and no email. If one ever came, the signature would be refused and nothing kept. The check in step 7 lists the names it really got.

## 6. The settings here

In `governance/organization.yml`. **Leave `web_identity` on `none` for now.**

```yaml
sign_in:
  issuer: https://YOUR-TENANT.REGION.auth0.com/     # exactly as the service publishes it, with the slash at the end
  client_id: THE CLIENT ID
  roles_claim: https://counterscribe.example/roles
  roles: {counterscribe-business-owner: Business Owner}
  fresh:
    ask: both
```

Change only these five, and leave the others in the block as they are. The issuer is the application's **Domain** with `https://` in front and `/` behind.

`ask: both` because Auth0 documents that it says when you signed in ([`auth_time`](https://auth0.com/docs/authenticate/login/max-age-reauthentication)) when it is asked for a new sign-in. For the *first* sign-in, Counterscribe asks with an age of 8 hours
instead. `auth_time` should come there too, but Auth0's page doesn't say so plainly. The check tells you.

**These lines are for this computer. Never commit them:** everything you typed in `sign_in`, `adapters.web_identity: sso` in step 9, and any `access.models` or `lineage.decisions` line that names you. The safety checks need `web_identity: none`, so set it back before a full pipeline run. Your `sign_in` values may stay: a check fails only when they are staged or committed.

## 7. The check

It uses the app's address, so stop the app first.

```powershell
.\.venv\Scripts\python.exe scripts\check_sign_in.py
```

1. Open http://127.0.0.1:8511, as the window says, and press **Go to the sign-in page**.
2. **The first sign-in:** your password, this once. Accept the offer to make a passkey, and choose Windows Hello.
   **Don't press skip or "not now" on that offer:** Auth0 may wait [30 days](https://auth0.com/docs/authenticate/database-connections/passkeys/configure-passkey-policy) before it asks again. Auth0 may also ask you to allow the app: on an address like 127.0.0.1 it
   [can't skip that](https://auth0.com/docs/get-started/applications/third-party-applications/user-consent-and-third-party-applications).
3. **The second sign-in:** use the passkey. The service has to ask you again. If it lets you through without asking, the check says so, and the service can't be used that way.
4. Read what it prints. Each row says **holds**, or **DOESN'T HOLD** and what to change. Look through the claim names yourself, too.
5. **Run it once more,** now with the passkey both times.

It signs nothing and saves nothing. Go on only when every row holds.

## 8. Link your signer ID

Without this, the app would give you a new, random signer ID. Yours is in `governance/signers.yml`.

```powershell
.\.venv\Scripts\python.exe scripts\link_sign_in.py YOUR-SIGNER-ID
```

You sign in once. It shows both sides: who signed in there, and which signer ID they would get. **Only you can know that both are you.** Then type the signer ID.

## 9. Switch it on

1. Read [the threat model](../plans/platform.md#7-threat-model-on-one-page-n-011) and decide whether you accept what is left.
2. In `governance/organization.yml`, let yourself see the model, and switch signing in on:

   ```yaml
   adapters:
     web_identity: sso
   access:
     models:
       - {match: "fec", see: [counterscribe-business-owner], sign: [counterscribe-business-owner]}
   ```
3. Start the app and open http://127.0.0.1:8511:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run_web.ps1
   ```

   No yellow banner, and "Signing as" with your name. If a setting is missing, one page says which, and nothing else is shown.
4. **There is nothing to sign today.** All three FEC tables are Traced, so no gap needs a decision. Don't make one up: this goes into the real ledger, for good. When a real gap comes, its team also has to be in `lineage.decisions.teams`
   ([Lineage decisions](../lineage_decisions.md)).
5. After the first real signature: run `sign.py verify`, make a backup, and keep a copy of it somewhere other than this computer. The backup includes the proof.

   ```powershell
   .\.venv\Scripts\python.exe scripts\sign.py verify
   ```

## 10. Undo all of it

**Here:** set `web_identity` back to `none`, restore the `sign_in` block, take out your `access.models` line, and delete the `COUNTERSIGN_OIDC_SECRET` line from `.env`. The project only reads again. Leave `governance/private/` as it is: after a real signature it holds
the proof, and `verify` fails without it. A signature keeps verifying with no service at all.

**At Auth0:** delete the [user](https://auth0.com/docs/manage-users/user-accounts/delete-users), take the Action out of the Login flow, and delete the [application](https://auth0.com/docs/get-started/applications/remove-applications), which ends the secret. Or delete the whole
[tenant](https://auth0.com/docs/troubleshoot/customer-support/manage-subscriptions/delete-or-reset-tenant); that can't be undone. In Windows, remove the passkey under Settings > Accounts > Passkeys, if your version shows that page.

**If only the secret got out:** make a new one in the application's settings, and change it in `.env`.

## When something goes wrong

| What you see | What to do |
| --- | --- |
| Auth0 says "Callback URL mismatch" | Step 2: the address, letter for letter, port 8511 |
| "the token has no claim ..." | Step 5: the Action isn't deployed, isn't in the Login flow, or has another Client ID |
| "auth_time ... is missing" in the first sign-in | Stop here. No setting is known to change that for Auth0, so Counterscribe needs a change first |
| "runs on this computer" | A name in your `hosts` file, a proxy or a VPN sends the service's address back here |
| "the sign-in service's certificate couldn't be checked" | Nothing was sent. Counterscribe leaves out the expired certificates in Windows' own list, so that isn't the cause. Look at this computer's clock, then whether a proxy, a VPN or a virus scanner opens secure connections (try another network), then whether Windows is up to date: its list may lack the service's root certificate. Nothing in Counterscribe turns this check off, and nothing should |
| "the sign-in service doesn't answer" | No connection at all: the internet, a firewall, or a mistake in the address in step 6 |
| Something at the sign-in page itself | **Monitoring > Logs** at Auth0 ([View logs](https://auth0.com/docs/deploy-monitor/logs/view-log-events)). The free plan keeps one day |
