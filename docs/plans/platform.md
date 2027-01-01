# Real sign-in, and a database for the ledger (N-001, N-002, N-004, N-006, N-007)

Status: **approved on 2026-12-29 with the owner's seven changes, which are worked in below. Commits 1 to 6 are built. Commit 3's large database test passed in CI on `6592c4a`,** commit 1 with one more change of the owner's: no access without a role, and three kinds of role (sections 2.4 and 4.1). The answers are in section 13.

**In short:** a person signs in through the organization's own sign-in service, and proves who they are again for each signature. The ledger can live in PostgreSQL,
where several people sign at once and the database itself refuses edits. Seven commits. The first shows a sign-in screen, the second a signature that needs a fresh
sign-in, the third two people signing at the same moment. All of it runs on this computer at no cost, on made-up people. The last commit lets a screen sign on the real project, and
only under the conditions in section 6.2.

## 1. What I found

### 1.1 What the code already gives us

| Need | Today | Enough? |
| --- | --- | --- |
| Who is signing | `IdentitySource`, one built: git | The shape is right. `current()` means "this computer", so a web request needs its own answer (section 2.5) |
| Role rules | In the core, outside any source | Yes. Every new source gets them |
| Ledger storage | `LedgerStore`: `location`, `read_lines`, `head`, `append` | Yes. PostgreSQL fits without a new method |
| "Something changed, check again" | `lineage_review.py` compares and says what changed | Nearly: see 1.2, point 1 |
| One-time checks | `reviews.py`, in memory | Must also belong to one signed-in person |
| Made-up people | `contoso-owner`, `contoso-analyst`, `contoso-product`; two of them speak for the Stores team | Yes. That pair can race for the same table |

### 1.2 Five things that need a change you might not expect

1. **Any other signature cancels yours.** The confirm step remembers the ledger's newest entry, so if anybody signs anything while you read, your signature is refused. With one person
   that never matters. With twenty it would happen all day. The check must ask "did anything about *this decision* change?" instead (section 3.3).
2. **Every ledger entry must hold a git name and email.** `REQUIRED_FIELDS` says so. A signed-in person has neither, and shouldn't. This needs a new entry format, **schema 4**,
   and your approval (section 2.6).
3. **Schema numbers never go down.** After the first schema 4 entry, `sign.py` can't write schema 3 to that ledger any more. So schema 4 must also cover git signatures, or `sign.py` would stop working. Until then it keeps writing schema 3 (section 2.6).
4. **Both safety checks and settings say "only git, only jsonl".** They are right today and must change in the same commit as each new part (section 6.3).
5. **This computer has no room left right now.** OpenMetadata has been running for 8 days. Section 8.3 has the numbers.

## 2. Sign-in (N-001, N-002)

### 2.1 How it works

Standard OpenID Connect, "authorization code" flow with PKCE. The browser goes to the organization's sign-in page and comes back with a one-time code. Our server swaps the code for an **ID token**: a short
signed statement, "this person, this app, at this time". Counterscribe never sees a password.

The provider is settings only. Nothing names one organization or one product:

```yaml
adapters:
  identity: git_signers            # commands (sign.py). Unchanged
  web_identity: none               # new. none: the web app only reads | sso
sign_in:                           # new, used when web_identity is sso
  issuer: https://login.example.com/realms/demo      # everything else is read from its published configuration
  client_id: counterscribe
  subject_claim: sub               # sub | oid (Entra: the same person across apps)
  roles_claim: roles               # where the roles or groups are
  roles: {cs-owners: Business Owner, cs-analysts: Business Analyst}      # directory value -> role
  fresh:                           # how a new proof is asked for, at each signature
    ask: max_age                   # max_age | prompt_login | both
    context: ""                    # the organization's name for a stronger sign-in, when it has one
    clock_difference_seconds: 30   # 0 to 120
    early_token_seconds: 0         # commit 7: how early the service dates its tokens (iat). 0 to 600; 330 for Entra (2.2)
  session: {hours: 8, idle_minutes: 30}
```

- The client secret goes in `.env` as `COUNTERSIGN_OIDC_SECRET` (variables keep the old name). A hosted copy gets it from a secrets store (N-005).
- The issuer must be `https`. Plain `http` is accepted on this computer only, and never opens signing on the real project.
- **An unlisted setting stops the program,** as everywhere else.

### 2.2 Proving it again at each signature

**What the person does:** ticks, types the table's name, presses **Prove it's me and sign**, uses a passkey or password on the sign-in page, and lands back on the table with the result.

**What the server does:**

1. When you press the button, it checks the tick and the name. Then it makes a `nonce`: the hash of **exactly what is being signed** (action, item, fingerprint, reason, signer, role, end date)
   plus a random part. It notes the time and sends you to the sign-in page with that nonce, asking for a new sign-in.
2. The provider puts the nonce and the time you really signed in (`auth_time`) inside the ID token, and signs the token.
3. When you come back, the server accepts it only if **all** of this holds:

| Check | What it stops |
| --- | --- |
| The provider's signature, issuer, audience and expiry | A forged token, or one for another app |
| The nonce is the one made for this decision, unused | A proof made for one decision used for another, or used twice |
| `auth_time` is there, and is after we sent you away (within the clock difference) | A provider that quietly used an old sign-in, or a browser that removed our request for a new one |
| `auth_time` isn't later than `iat`, when the token was made. No clock difference is allowed: both times come from the provider's own clock. From commit 7, a provider that dates its tokens early may have an allowance (below) | A token whose times can't be true |
| `auth_time` is later than **every sign-in we already know of for you**: the one that opened this session, one in another window, and your last proof. No clock difference is allowed here, because all these times come from the provider's own clock | One sign-in used for two signatures, or the sign-in that opened the session used as a proof |
| The token holds no name, email or username (below) | Personal details kept for as long as the ledger |
| The same person as this session | Someone else finishing your signature |
| The stronger context, when the organization names one | A password where a security key is required |
| The role is still there in **this** token | A role taken away since you signed in |

4. The proof is then good for this decision, once, for 60 seconds. The page sends the ordinary Sign call, and the server works everything out again and compares, as it does today.

**Entra dates its tokens five minutes early** (the owner's test of 2026-12-30, section 8.2; others report the same [19]). After each new sign-in, `auth_time` was 298 to 300 seconds later than `iat`, so the strict rule would refuse every Entra sign-in and proof. `auth_time` is the right one of the two: it agreed with this computer's clock within
seconds. **So commit 7 builds an allowance,** `early_token_seconds`: how many seconds `auth_time` may be later than `iat`. It is 0 by default, 330 for Entra, and never more than 600 (10 minutes). Until then the strict rule stays, and Entra can't be used.

Whatever the allowance says, `auth_time` must still be after we sent the person away, and never in the future by our own clock, each within the clock difference.

**What else uses `iat`** (looked up in the code on 2026-12-30), and what five minutes change there:

| Rule | What five minutes early changes |
| --- | --- |
| A new token isn't from the future: `iat`, and `nbf` if it is there, at most the clock difference ahead of our clock | Never refuses Entra. But it catches less: a token would have to be more than five minutes ahead before it shows. Today this rule is also what keeps `auth_time` out of the future, through the strict rule. **With an allowance that no longer holds, so `auth_time` needs its own check against our clock** |
| `iat` must be there | Nothing |
| `verify`, on a saved proof: `auth_time` isn't later than `iat` | Every Entra proof would fail. **It needs the same change, in the same step.** It can't compare with our clock, because a proof is kept for years |
| The age of a token | **No rule measures it from `iat`,** so nothing breaks. A token is refused once `exp` has passed. How fresh a proof is comes from `auth_time`, the nonce, and our own clock: 10 minutes on the sign-in page, then 60 seconds. A later rule about age must not use `iat` |
| `proved_at` in the ledger, and "later than every sign-in we know of" | Nothing: both use `auth_time` |

**To decide in commit 7: how `verify` knows the allowance.** If it reads the setting, old proofs fail once the setting is lowered or the provider changes. My recommendation: `verify` allows the fixed limit of 600 seconds, because the app already applied the exact setting when it signed. The saved proof's form then doesn't change.

**Decided and built in commit 7 (the owner's choice):** the number that was used is saved inside the proof, so the entry's hash covers it. `verify` uses that number and never accepts more than 600. A proof saved before counts as 0.

**We never trust that asking was enough.** A missing `auth_time` is a refusal, "couldn't check", never a pass. If the sign-in that opened the session had none, that session can read but not sign.

**The first sign-in is never a proof.** Without the "every sign-in we know of" row, someone who signs in and signs a decision within 30 seconds could pass with that same sign-in, because of the clock difference. Commit 2 tests exactly that, and the same with a second window. What is left: a
sign-in to *another* app in the last 30 seconds, which we can't know of, could pass if the provider also ignored our request for a new one. A smaller `clock_difference_seconds` narrows that.

**The proof is kept.** The ID token and the provider's public key are saved beside the ledger, and the entry holds the hash of all that is saved: the token, the key, the random part and the subject claim. So none
of them can be changed later without a trace. The nonce covers what was signed, so anyone can check later that the holder of **that key** vouched for this person, for this decision. For a proof we ask for the `openid` scope only.

**What `verify` can't know: whether the key is really the provider's.** It checks a token against the key saved beside it. Someone who can write our files could add a new entry, with a token and a key they made themselves, and it would hold. So `verify` lists each
service and key it met, with the number of proofs and a short fingerprint of the key, and says that this last point is "not checked". Two later steps close most of that gap: the anchor also holds the keys' fingerprints (commit 5), and `check_sign_in.py` compares them with the keys the service publishes (commit 7). A service that
has changed its keys since no longer publishes the old ones, so the earlier anchors matter there.

**A saved proof never holds a name or an email.** Asking for little isn't enough, because a sign-in service can be set up to add them anyway. So before anything is saved, the server looks at every claim, nested ones included:

- It looks for the known claims for a name, email, username, phone, address or picture (`name`, `given_name`, `family_name`, `nickname`, `preferred_username`, `email`, `upn`, `unique_name` and the like), and for any value shaped like an email address, the subject and the roles included.
- If one is there, **nothing is saved and nothing is signed.** The message names the claim, never its value, and says what to change: "Your sign-in service adds `email` to the proof. Ask its admin to stop sending that claim to this app", with the setting's name for Keycloak and Entra.
- `check_sign_in.py` reports the same, and lists the *names* of all claims, so a person can spot one we can't recognize. That is the limit: a name under an invented claim, such as `field7`, can't be told from other text.
- The practice Keycloak would add names by default. Its setup makes `profile` and `email` optional, so only the first sign-in, which shows "Signing as", asks for `profile`. That token is never saved.

### 2.3 Which providers can do it

| Provider | How to ask | What it proves | License | Source |
| --- | --- | --- | --- | --- |
| Keycloak | `max_age=0` or `prompt=login`. Stronger levels can be set per sign-in | `auth_time`, level | Free, Apache-2.0 | [1] |
| Entra ID, free | `prompt=login`: "forces the user to enter their credentials on that request" | `auth_time`, which must be switched on as an optional claim. **Not how** the person signed in | Free | [2] [3], 8.2 |
| Entra ID with Conditional Access | The same, plus an authentication context (`acrs`), so an admin can require a security key | Sign-in frequency "Every time" allows **5 minutes** since the last one; **"Every time strict" (preview) allows 10 seconds** | P1, $7 per user a month | [4] [5] [6] |
| Okta | `max_age=0` or `prompt=login`; `acr_values` for a stronger factor | `auth_time`, `acr` | Workforce plans from $6 per user a month, $1,500 a year minimum | [7] [8] |
| Google | **Can't be used.** Its `prompt` takes `none`, `consent` and `select_account` only, so a new sign-in can't be asked for | - | - | [9] |

- **Microsoft's sign-in pages don't list `max_age` for Entra.** It worked in the owner's test (8.2), but what isn't documented can change without notice. So the setting for Entra stays `prompt_login`.
- **The token doesn't say that a passkey was used.** The owner signed in with a passkey and a PIN, and `amr`, the claim for the methods, was empty: it isn't in the token at all. So with free Entra a proof says *who* signed in and *when*, never *how*, and no screen or report may claim more. To know that a security key was used, an
  organization needs `acrs`, which needs P1.
- **`oid` wasn't in the token either,** with only `openid` asked for. A proof asks for nothing more, so for Entra `subject_claim` stays `sub`. With `oid`, every proof would be refused as incomplete.
- **The setup guide must say: after adding `auth_time`, check that it shows in the Token configuration list.** The owner's first try hadn't saved it, and the token gave no warning. Without it the app refuses to sign ("couldn't check"), and `check_sign_in.py` must name this as the likely cause.
- **The free Entra tier is enough** for a new sign-in per signature. It can't make that sign-in a security key: that needs P1.
- A new provider is accepted by a **check command** (`python scripts/check_sign_in.py`, run by a person): sign in twice, and it says which rows of the table in 2.2 hold. No provider is trusted from its documentation alone.

### 2.4 Roles from directory groups

**Use app roles where the provider has them** (Entra, Okta, Keycloak): an admin gives a group a role *in this app*, and the token says only that. Microsoft recommends the same. Raw groups work too, but have limits:

| Entra limit | What we do |
| --- | --- |
| Over 200 groups, the token leaves them all out and points to Microsoft Graph [10] | Refuse, and say "your groups didn't fit; ask an admin to use app roles". We never call Graph (a rule in CLAUDE.md) |
| "Groups assigned to the application" avoids that, but nested groups don't count | The setup guide says so |
| Giving an app role to a *group* needs P1. On the free tier, roles go to people one by one [11]. Seen in the test (8.2): a role given to a user arrived, and Entra didn't let a group be picked | The setup guide says so |

| Situation | What happens |
| --- | --- |
| **No role** | **No access** (the owner's change of 2026-12-29). You see one page: "You don't have access. Ask your administrator.", your own name, so that a wrong account shows, and a Sign out button. The service gives nothing else: no other names, counts, models, map or decisions, whatever address is asked for |
| **Several roles** | You may do what any of them allows. For a decision, the screen offers the signing roles that may make it. If only one may, it is used. The entry records the signing role that was used, never Viewer or Admin. No role is ever picked silently from several |
| **A role we don't know** | It is ignored, and never gives anything, also beside one we know. On its own it means no access |
| **Left, or the account was disabled** | The next signature fails at the provider, at once. An open session can read for up to 8 hours (30 minutes when idle). Old signatures stay valid: they were true when made |
| **They owned something** | Their models show "the owner has no account any more". An admin names a new owner in the settings. Nothing is reassigned by itself |

**Three kinds of role** (the owner's change of 2026-12-29). All come from the organization's own roles or groups, through `sign_in.roles`. The names on their side are theirs to choose, and nothing gives a role by itself.

| Kind | May | May not |
| --- | --- | --- |
| **Viewer** | Read the models they were given access to | Sign, withdraw or change anything |
| **Signing roles:** Business Analyst, Business Owner, Product Owner | Read their models, and make the decisions the settings allow for their role and team | Decide outside their role, team or models |
| **Admin** | Manage who has access, link people to signer IDs, and read the audit trail, as each of these gets built. Until there are admin screens, with commands and settings | **Sign, by default.** An admin who should also sign needs a signing role too |

- `signing.allowed_roles` doesn't change. Neither Viewer nor Admin can be added to it. Emergency signing by an admin (R-091) stays off and isn't built here.
- Admin doesn't mean "sees every model". Which models an admin sees is a setting, like for everyone else (section 4.1).

### 2.5 From a signed-in person to a signer ID

- A `people` list maps *issuer + subject* to a **signer ID**. A new person gets a random one, such as `p-7c1e09ab`, the first time they sign in with a role that signs. A Viewer or Admin gets none.
- **Your ID stays yours.** An admin links a subject to an existing signer ID with a command. It is never done from a name or an email, because those can change hands. Until then you are signed in, but as somebody new.
- Inside a request, `SsoSource.current()` returns the person of **that request**, held in a context variable that only `session.py` sets. The core asks as it does now. With nobody signed in, it refuses.

**What personal information is stored:**

| What | Where | How long |
| --- | --- | --- |
| Name, for "Signing as" on your own screen | The server's memory | Until the session ends |
| Issuer, subject, signer ID, date | `people`, in the database (or the git-ignored `governance/private/`, section 3.4) | Until an admin removes it. Signatures keep the signer ID |
| The proof token: subject, roles, times. Refused if it holds a name or an email (2.2) | `proofs`, in the database (or the git-ignored `governance/private/`) | As long as the ledger |
| Signer ID and role | The ledger | For good |
| Email, address, phone, IP address | **Nowhere** | - |

Screens keep showing a role and a date, never a name, apart from your own "Signing as".

### 2.6 Schema 4 (approved 2026-12-29)

Your 114 entries (55 without a schema number, 59 with schema 3) aren't touched and stay valid.

**Building this doesn't change your next ordinary signature.** `sign.py` keeps writing schema 3 on a ledger with no schema 4 entry. The first signed-in signature is the first schema 4 entry, and only after it does `sign.py` write schema 4 to **that** ledger, because schema numbers never go down.
The format is chosen inside the write lock, from the ledger as it is at that moment. Tests cover a ledger before, at and after the switch.

| Field | Git signature, after the switch | Signed-in signature |
| --- | --- | --- |
| `schema` | 4 | 4 |
| `identity` | `git_signers` | `sso` |
| `git_name`, `git_email` | As today | **Not allowed** |
| `proved_at` | Not allowed | When the person signed in, as the provider said it |
| `proof` | Not allowed | The hash of the whole saved proof (2.2) |
| Everything else | As schema 3 | As schema 3 |

So anyone can see how strong each signature is. A bulk sign-off's shared fields gain the new ones. Verifying a signed-in entry checks its saved proof as well; a missing proof is never "passed" (section 3.4 says what it is here and in CI).

### 2.7 Sessions, cookies and other sites

- The session lives on the server. The browser gets a random number in a cookie: `HttpOnly`, `SameSite=Strict`, for this address only. A hosted copy adds `Secure`.
- A second cookie, the **trip cookie**, is only for the way to the sign-in page and back. `HttpOnly`, `SameSite=Lax`, sent to `/auth/callback` only, 10 minutes, works once.
- 8 hours at most, 30 minutes idle. A new session number at each sign-in. **Sign out** ends ours and the provider's.
- No token is ever given to the browser's code or put in its storage.

**Coming back from the sign-in page.** That visit starts at another site, so the browser leaves the `Strict` session cookie out. The session cookie stays `Strict`; this is how the server finds its way:

1. **Before you leave,** the server stores a trip: the session it belongs to, the waiting decision, the nonce, the `state` and the PKCE secret. The trip cookie holds only a random number that points to it. One trip at a time per session: a second one replaces the first, and the first then says so.
2. **When you come back,** the browser sends the trip cookie, because this is an ordinary page visit (`GET`; the answer comes in the address, never as a form). The server finds the trip by it, compares `state`, and gets the session and the decision **from the trip**. Then it checks the token (2.2), and marks the proof as good for that
   session and that decision. It signs nothing and shows nothing about the session.
3. **It answers with a small page of our own, not a redirect.** A redirect would still count as coming from the other site: the browser would leave the session cookie out again, and our guard would refuse the page. The small page loads one script of ours, which opens the table's page in its place, so the code
   from the address isn't kept in the history either.
4. **That next visit starts at our own address,** so the `Strict` cookie is sent. The page makes the ordinary Sign call, which needs the session cookie **and** a proof marked for that same session. A trip finished in another browser is worth nothing.

At the first sign-in there is no session yet: step 2 makes one and sets the `Strict` cookie, and step 4 is the first visit that sends it.

**Tested in a real browser in commit 1,** with the made-up provider on `localhost` and the app on `127.0.0.1`, which a browser treats as two different sites. The tests: the session cookie is not sent to `/auth/callback`; the session and what was waiting are found anyway (in commit 1 that is the page to return to, from commit 2 the
decision); a missing, used or another person's trip cookie, or a wrong `state`, is refused; and the cookie is still `Strict`.

**Section 4 of the web app plan:**

| Protection there | Now |
| --- | --- |
| 127.0.0.1 only, fixed address | **Stays** until a hosted copy exists |
| `Host`, `Origin`, JSON only, no frames, no caching, no outside scripts | **Stay** |
| Every request another site starts is refused, except opening `/` | **Changes:** one more address, `GET /auth/callback`. It needs the trip cookie and its matching `state`, and it signs nothing |
| The one-time check: works once, 10 minutes, tied to decision and facts | **Stays,** and is also tied to the person |
| "Tied to the ledger's state" | **Changes** to "tied to this decision's state" (section 3.3) |
| One lock around check and write | **Stays** for the file; the database has its own |
| Errors never repeat what was typed; requests aren't logged | **Stay.** The audit trail is separate, with fixed words only |
| "Anyone at this Windows account can sign" | **Goes:** they need your passkey or password too |

**One honest gap:** a browser sends a cookie for 127.0.0.1 to every port on it, so another local server, such as OpenMetadata on 8585, can receive the session cookie. It could read screens with it. It can't sign, because that needs a new proof.

### 2.8 Can an AI agent sign?

| The agent can | What stops it from signing |
| --- | --- |
| Tick, type and click in the browser | The sign-in page asks for a proof it doesn't have |
| Do that while you are signed in | Nothing carries over: each signature needs its own new sign-in |
| Read a password the browser saved | **Nothing, if you use a password.** Use a passkey: Windows Hello asks for your PIN, finger or face outside the page |
| Control the whole desktop, and know your PIN | **Nothing** |
| Wait for you to sign, and change the page so you prove something else | **Not fully stopped.** The passkey window says "sign in", not what for. You come back to a page that names what was signed, and you can withdraw it |
| Change the program or the files on this computer | It could write a false entry, but **not a matching proof** from a provider that runs elsewhere. Verifying shows that |
| Use Docker on this computer | It could change a **local** provider's users. So a local provider never counts for the real project |

**In one sentence:** an agent in the browser can't sign alone when you use a passkey and the provider runs elsewhere; it could still mislead you. The CLAUDE.md rule stays.

## 3. The ledger in a database (N-004, N-007)

### 3.1 Tables

| Table | Holds | The app may |
| --- | --- | --- |
| `ledger` | `seq`, `raw` (the exact text of the line), `hash`, `prev`, `written_at` | Read, add |
| `signed_definitions` | Fingerprint, exact bytes | Read, add |
| `proofs` | Hash, ID token, provider key, the nonce's random part | Read, add |
| `audit` | Section 5 | Add. Reading needs a separate role |
| `people` | Section 2.5 | Read, add. An admin's command changes it |

- **The line is stored as text, not as fields,** because the chain hashes its exact bytes. `ledger.py` keeps every rule, so both stores share them.
- `PostgresLedgerStore` is a second class behind the same four methods, picked by `adapters.ledger_store: postgres`. The file stays for the local edition.
- `snapshots.py` gets a small interface of its own (read, add, list), with files and the database behind it.

### 3.2 Append-only, enforced by the database

| Database role | May | Used by |
| --- | --- | --- |
| `cs_owner` | Create and change tables | A person, for updates only. The app never has its password |
| `cs_app` | `SELECT` and `INSERT`. **No** `UPDATE`, `DELETE` or `TRUNCATE` | The web app |
| `cs_read` | `SELECT` on the ledger and definitions | Status, reports, MCP |
| `cs_backup` | `SELECT` | Backups |

A trigger on `ledger` also refuses a line whose `prev` isn't the newest hash, whose `seq` isn't the next, or whose `hash` isn't the text's. `prev` and `hash` are unique and never empty (the first entry has a fixed start value), so **two entries can never follow the same one.** Update, delete and
truncate raise an error for everyone.

**What this doesn't stop:** the tables' owner and the server's administrator. PostgreSQL says the right to drop or alter an object "is inherent in the owner, and cannot be granted or revoked" [12]. They can remove the
trigger and rewrite. The anchor (3.4) and the proofs (2.2) are what would show it.

### 3.3 Two people at the same moment

1. **Comparing.** The confirm step remembers what matters to this decision: the item's newest entry, its facts, what would change, the signer and role. Other people's signatures no longer cancel yours. If they
   change *your* table's result, you still see "something changed".
2. **Writing.** One transaction: take the lock, read the newest entry, check everything again, add the proof, the definition, the audit line and the entry, and finish. The next writer waits, then follows the new entry. All of it is saved or none.
   - **The lock is a transaction-level advisory lock** (`pg_advisory_xact_lock`, one fixed number for the ledger). A table lock won't do: PostgreSQL lets a role with only `SELECT` and `INSERT` take no table lock that keeps other writers out [12]. This lock needs no extra right, and ends by itself with the transaction.
   - The newest entry is read **after** the lock is held, in a statement of its own (`READ COMMITTED`), so it is never an old view.
   - **The lock is only good manners: nothing forces a writer to take it.** The real guarantee is the unique `prev` and the trigger (3.2). A writer that skips it can delay or refuse another's signature, never break the chain. The refused one sees "something changed, check again".
   - Any role that can connect could hold the lock. So waiting ends after 5 seconds (`lock_timeout`) with "Couldn't save. Nothing was signed."
3. **No answer.** If the connection drops, the page asks "was it signed?", as today. It never sends twice.

**How I'll test it:**

| Test | Must show |
| --- | --- |
| Many writers, different decisions. **Here:** 2 processes with 5 connections each, 20 decisions. **CI only:** 20 writers, 200 decisions | One entry for each decision, an unbroken chain, nothing twice |
| **A writer that skips the lock** and adds straight to the table, before, during and after another's write | The chain stays unbroken. One of two that follow the same entry is refused by the database |
| Someone holds the lock and doesn't let go | The wait ends in 5 seconds, and nothing is signed |
| Two people, the **same** table, let go together. **Here:** 5 times. **CI only:** 100 times | Exactly one signs each time. The other sees "Someone signed this decision in the meantime" |
| Two people, **different** tables | Both sign, in some order |
| The program is stopped at each step of the write | All or nothing, and the next writer isn't stuck |
| Each forbidden command, sent as `cs_app` straight to the database | Refused by PostgreSQL, not by our code |
| The same decision through the file and the database | The same line, byte for byte |

**Keeping the load low.** On this computer: at most two test processes, a few connections each, few repeats. The large version runs in GitHub Actions only, switched on by its own option in the workflow file. It can't go by `CI=true`, because the local pipeline sets that too. A safety check proves that
`run_pipeline.ps1` never uses the option. So the large version first runs when commit 3 is pushed, and commit 3 isn't fully proven until that passes.

### 3.4 Proofs with the file ledger, and the outside anchor

**This repo keeps the file (3.5), so its proofs are files too.** They go in the git-ignored `governance/private/`, with `people` and the audit trail. `.githooks/pre-commit` refuses anything staged from there.

**The order of saving,** because a file has no transaction. All of it under the ledger's lock, each step on disk before the next:

| | Saved | If the program stops right after it |
| --- | --- | --- |
| 1 | The proof | An unused proof. Harmless: `verify` counts it, and nothing deletes it |
| 2 | The signed definition, as today | The same, with an unused definition |
| 3 | The audit line, "signing", with the hash the entry will have | A line whose entry isn't in the ledger: `verify` reads it as "started, never finished" |
| 4 | **The ledger entry. Only this makes it signed** | Signed, with everything it needs |

So a crash can never leave a signature without its proof or its audit line. If step 1, 2 or 3 fails, nothing is signed.

**A proof that isn't there:**

| Where | What `verify` says | Fails? |
| --- | --- | --- |
| This computer, and by default anywhere | "Proof missing", and that decision stops counting until it is back | **Yes** |
| GitHub Actions, which can't see the proofs | "**not checked:** 3 proofs aren't kept in git", with the real count | No |
| Anywhere, a proof that is there but doesn't match | "Proof doesn't match" | **Yes** |

- CI says so with an option in the workflow file, `--proofs-elsewhere`, not by `CI=true`: the local pipeline sets that as well, and would then miss a lost proof. A safety check proves that only the workflow uses the option.
- With that option, a decision whose entry is valid still counts, so that CI can compare the committed pictures and results. CI signs nothing and calls no AI. "Not checked" is never shown as passed.

**The anchor.** The chain can't protect its newest entry, and someone with full database rights could rebuild all of it. So the newest hash must also be kept somewhere else.

**Now, the simplest honest version:** a command writes one line to `governance/ledger_anchors.jsonl`: the number of entries, the newest hash, the fingerprints of the sign-in services' keys that the proofs were made with, and the date. You commit and push it. It holds no name and no item. `verify` then checks that the database still has that
hash at that number.

| It proves | It doesn't prove |
| --- | --- |
| Entries up to that number haven't changed since the line was pushed | Anything about entries after it. Anchor often: that gap is the risk |
| A restored backup isn't missing entries the anchor knew | Who signed. That is the proof's job |
| | The exact time: a commit's date is whatever the computer said |
| | Anything against someone who controls the database **and** the repo, unless somebody else has a copy |

**Later, for a customer:** storage that nobody can change for a set time (such as Azure's immutable blobs), or a signed timestamp from an outside service. Both take the same line.

### 3.5 Your 114 entries

**Recommendation: `governance/signoffs.jsonl` stays the real ledger of this repo.** You are its only signer, git and GitHub are its anchor and backup, CI needs no database, and the README can point at a file anyone can check. A database here would move the truth into
a Docker volume on one computer. The database is for organizations, and for the practice copy. **Signing on a screen doesn't need it:** sign-in works with the file too.

The move is still built and **rehearsed on a copy**, because every customer will need it:

| Step | Check |
| --- | --- |
| 1. Verify the file | 114 entries, no problems |
| 2. Copy every line into an empty database in one transaction, by a command that refuses a table with anything in it | |
| 3. Compare | 114 entries; newest hash `sha256:cae755be57731a4c9def5cafe57a8de465a107bc4222ea41dfb9469fe7c0bbbd`; every definition's hash is its name |
| 4. Export again | The same file, byte for byte: SHA-256 `48c8e5670a716cecded82a09ddda22284c8304843f55ebd40cc5d5c7c4776e6c` |
| 5. Go back | Set `ledger_store: jsonl` and use the export. With new entries, the export is the old file plus lines at the end, so `check-append` passes |

These are today's values. If you sign something first, the numbers change and the steps don't.

### 3.6 Everything else the ledger relies on

| File | In a database edition |
| --- | --- |
| `governance/signed/` (114 definitions) | `signed_definitions`, same bytes, same hash |
| `rubric.yml`, `organization.yml`, `ai_policy.yml` | Stay in git. Each entry holds the rubric's version and hash |
| `signers.yml` | Stays for git signatures and the commit check. `people` replaces it for signed-in people |
| `draft_log.jsonl`, `model_writes.jsonl`, `catalog_writes.jsonl` | Stay files. They point at signed fingerprints and hold no signature. They move when drafting and writing run on a server |
| dbt results, `filing_reviews.csv`, model files, saved scans | Stay files, read from the project folder |
| Git history, for `check-append` | The database's permissions and the anchor. The check stays for the file |

### 3.7 Backups, and a restore that is tested

- **Backup:** `pg_dump`, plus the ledger as a plain `.jsonl` file, so it can be read without PostgreSQL. Saved in the git-ignored `backups/ledger/`.
- **With the file ledger, the backup holds the ledger, the definitions, the proofs, `people` and the audit trail.** Git has only the first two. A lost proof can't be made again.
- **It ends by telling you to keep a copy somewhere other than this computer,** such as an external drive, and how many proofs it holds. It copies nothing anywhere itself.
- **Restore:** always into a new, empty database or folder. Then: chain, definitions, proofs, number of entries, every entry's proof, and **the anchor**, so a backup that is too old is noticed.
- **CI does a full backup and restore on every push,** on made-up data. For a real database, a command does the same restore into a throwaway one and says when it last worked.
- A backup holds proofs and `people`, so it is as private as the database.

## 4. Who may do what

### 4.1 One place

`countersign_core/access.py`, a new module with two functions that every call goes through:

- **`may_see(person, model)`**: from settings, directory groups to models. **With real sign-in, nobody sees a model that no setting gives them,** a Viewer and an Admin included. Without a role nobody gets this far (section 2.4). With git, the answer stays "all".
  Until commit 4, everyone who gets in on a practice copy sees all its made-up models.
- **`may_sign(person, kind, place)`**: may see it, has a signing role for this kind, and speaks for its team. The rules are today's; `lineage.decisions.teams` can also name directory groups, not only signer IDs.

```yaml
access:
  models:
    - {match: "contoso-stores*", see: [cs-stores], sign: [cs-stores-owners]}
```

**Not seeing must not leak.** A table you may see can feed a report you may not. The map then shows a box "something you don't have access to", with no name. Counts cover only what you may see, search and the list of tables to link leave the rest out, and a hidden table's
address answers exactly like one that doesn't exist.

### 4.2 Separation of duties and a second approver

| | In this step? | Why, and how it fits |
| --- | --- | --- |
| **Second approver for exceptions** on certified content | **Next step,** first in line | It needs a second person, which this step makes possible, and an entry format of its own. The design: an `approve` entry that names the hash of the exception's entry. The approver must be another person with a role allowed to approve. Until then the exception doesn't count. If the exception is signed again, the approval ends |
| **Separation of duties** (N12: the signer can't also be the Collibra approver) | **With the Collibra connector** | There is nothing to compare with yet. Schema 4's signer IDs and `people` are what it will use. It stays off by default |

`on_certified: refuse` stays the only choice until then.

## 5. The audit trail (N-006)

The ledger holds decisions. The audit trail holds **what happened around them**, one line each, added and never changed.

| It records | It never records |
| --- | --- |
| Signed in, refused (with a fixed reason), signed out | Names, emails, IP addresses, passwords |
| A proof accepted or refused, and which check refused it | Tokens, cookies, one-time codes |
| Signed, withdrawn, refused, with the ledger entry's hash | What a person typed, or a formula, filter or value |
| Someone asked for something they may not see (a count, not what) | An AI prompt. Those stay in the gateway's own log (N-010) |
| People linked, anchor written, backup, restore, export | |
| The settings' fingerprint, when it differs from the last start | |

- Each line: time, signer ID (or "nobody"), a fixed word for what happened, and the entry's hash when there is one.
- **No signature without its audit line.** In the database, both are saved together or not at all. With the file, the line is saved just before the entry (3.4), so a crash can leave a line without a signature, never the reverse. If the trail can't be written, nobody can sign in or sign.
- It isn't chained. The database's permissions protect it, not a proof. If the two ever disagree, the ledger is right.
- Reading it needs its own role. How long it is kept is a setting, 365 days by default. Removing old lines is an owner's command, never the app's.
- Drafts, rejections and model or catalog writes join when their screens exist. Settings changes stay in git until there is a settings screen.

**N-010:** nothing here touches the gateway's log. On a server it needs its own protected place. That belongs to the hosting step, and no hosted copy may draft with AI before it.

## 6. What it changes for you

### 6.1 `sign.py`

**It stays, and you still run every sign command.** The web app signs lineage decisions only. dbt items, Power BI items, links, catalog entries and bulk signing have no screen yet.

- On a ledger with no signed-in signature, nothing changes at all: it writes schema 3, as today. After the first one, its signatures say `identity: git_signers`, so nobody can mistake one for a proven sign-in.
- **An honest weakness:** while both ways are open, a program that can run `sign.py` as you can still sign. An organization closes that way with `signing.require_sign_in: true`, which makes `sign.py` refuse. For you I suggest `false` until the other
  screens exist.
- Later, `sign.py` can open the browser for a proof itself. The flow is the same. Not in this step.

### 6.2 When the web app may sign on the real project

**All of these, and not before:**

1. Commits 1 to 6 are in, and the full pipeline passed.
2. You approved schema 4 and the new wording in 6.3 (done on 2026-12-29).
3. The sign-in provider **runs somewhere other than this computer**, uses `https`, and passed `check_sign_in.py` with you at the keyboard.
4. You sign in with a passkey, not a password.
5. You read the threat model (section 7) and accept what is left.
6. You set `web_identity: sso` yourself, link your own signer ID, sign one real decision, and `sign.py verify` passes with its proof.
7. You make a backup, which includes that proof (3.7), and keep a copy somewhere other than this computer.

The core checks what it can each time (provider, `https`, not this computer, a proof for this decision). **No single setting opens it.** Until then the real project only reads.

### 6.3 Rules and checks that need your decision

**CLAUDE.md, approved wording.** Each line goes in with the commit that needs it:

| Rule today | Approved |
| --- | --- |
| *(new)* | "Never keep the computer busy on purpose. At most two test processes at once. Repeat a new browser test 5 times at most. Stop every process and container you started." *(commit 1)* |
| "Claude may run several of these test commands side by side" | "... two of these ...", so that it agrees with the new line. *(commit 1)* |
| "It signs only in a practice copy that it made itself (from commit 4): on the real project it only reads." | "It signs in a practice copy that it made itself. On the real project it only reads, until a person proves who they are at each signature through a sign-in provider that doesn't run on this computer (`docs/plans/platform.md`, section 6.2)." *(commit 7)* |
| "Every exchange with AI goes through `ai_gateway.py`. No other script may ... import a network library", and its exceptions | Add: "`scripts/web_app/oidc_client.py` (sign-in) may reach only the host in `sign_in.issuer` and the addresses that host publishes for itself, and `countersign_core/postgres_store.py` only the database in `ledger_database`. *(As built in commit 3: only PostgreSQL on 127.0.0.1. The setting `ledger_database` comes with commit 7, because a practice copy has nothing to set.)* Neither sends anything to AI." *(commits 1 and 3)* |
| "Who is signing comes only from the identity source: today git plus `signers.yml`" and "No token, setting or environment variable names a signer." | "...: git plus `signers.yml` for commands, and the organization's sign-in for the web app. **No token names a signer, except an ID token the server itself fetched from the configured provider and checked in full.** No setting or environment variable names one." *(commit 1)* |
| "Signatures live only in the sign-off ledger" | Add: "a signed-in signature's proof is kept beside it, never in git, and never holds a name or an email." *(commit 2)* |
| "Claude ... never presses Sign or Withdraw" | Add: "or **Prove it's me**, and never signs in as a person, made-up ones included." *(commit 1)* |
| "CI uses no secrets" | Add: "CI's throwaway PostgreSQL runs on the job's own machine, holds made-up data and needs no secret." *(commit 3)* |

**Safety checks that change:** "only a person source is built", "only jsonl is built", "only the ledger store touches signoffs.jsonl", "only `ai_gateway.py` can reach a model", "only the named calls can be sent, and they are refused unless
this process made the practice copy", "the ledger store can only read and append" (both classes), and "no environment variable, setting or AI path becomes a signer". Each keeps its purpose and gains the new case. None is removed.

## 7. Threat model, on one page (N-011)

**What we protect:** that a signature was made by that person, for that text, at that time; that nobody can change it unseen; and that people see only their own models.

| Who | What they might try | What stops it | What is left |
| --- | --- | --- | --- |
| **A colleague** | Sign as you | A new sign-in at each signature, the same person as the session | They know your password: use passkeys |
| | Sign outside their role or team | Decided on the server, from the new token | A wrong group in the directory |
| | Look at a model they may not see | One access function, default no, nothing leaked in counts or errors | A wrong setting, and open points 1 and 2 below |
| | Say "I didn't sign that" | The provider's signed proof names the decision | You were misled about what you proved |
| **Another website** | Send a signature from your browser | Host, origin and cookie rules, one-time checks, a new proof | Nothing known |
| **An AI agent** | Click Sign | The proof (2.8). No AI tool can reach signing | Misleading you; a saved password |
| | Put instructions in a description | AI only drafts; a person reads and signs | A person who doesn't read |
| **A program on your computer** | Change the code or the file | Chain, anchor, proof from elsewhere | It can still stop you working, or show you false screens |
| **The database's administrator** | Rewrite the ledger | Anchor and proofs show it | Entries after the last anchor could be deleted unseen |
| **The provider's administrator** | Sign in as you | **Nothing on our side** | You trust your organization's directory. Its own log is the evidence |
| **Someone with a backup** | Read it | Metadata only. A proof with a name or an email is never saved | Subjects and definitions: protect it like the database |
| **A bad package or image** | Run its own code | Exact versions, checksums, a week's wait, few of them | A flaw nobody has found yet |

**Open points for the security review before a first customer** (1 and 2 found while building commit 4, 3 in commit 5):

1. **Typed text can still name something hidden.** A reason or explanation is kept back when it names a model, table, report or source that the reader can't see. A misspelled name, a single common word (such as "Orders") or a description in other words isn't noticed.
2. **People who may add a link can see the names of warehouse tables that no model reads.** Those tables belong to no model, so no access rule covers them.
3. **The audit trail can't tell two Viewers or Admins apart.** It names a person by signer ID, and only people who sign have one. Everybody else is written as "Somebody without a signer ID", so it shows that one of them signed in or asked for something hidden, but not which.

**Not covered:** wrong but honest definitions, a stolen unlocked computer with your PIN, and keeping the service up. **What AI can and can't see** doesn't change; the AI exposure report still shows it.

### What flows where

```mermaid
flowchart LR
  subgraph away["Somewhere else"]
    provider["Sign-in service<br/>your account and passkey"]
    ai["AI provider"]
  end
  subgraph here["This computer"]
    person(["You"])
    browser["Browser"]
    subgraph signing["A person's side"]
      app["Web app<br/>127.0.0.1:8511"]
      core["Core: may you see it, may you sign it,<br/>is the proof for this decision?"]
      private[("governance/private<br/>proofs, people, audit trail")]
    end
    ledger[("Sign-off ledger")]
    subgraph drafting["The AI's side"]
      drafts["Drafting commands and MCP server"]
      gateway["AI gateway<br/>allowed content, detectors, log"]
    end
    unsigned[("Unsigned drafts")]
    models[("Models and definitions")]
  end
  person -->|"passkey, outside the page"| provider
  person -->|"reads, ticks, types"| browser
  browser <-->|"cookie with a random number, no token"| app
  browser -->|"a number that names the decision, nothing else"| provider
  app <-->|"one code for one token, https"| provider
  app --> core
  models --> core
  core -->|"1. the proof"| private
  core -->|"2. the entry"| ledger
  models --> drafts
  drafts --> gateway
  gateway <-->|"allowed metadata only"| ai
  drafts --> unsigned
  unsigned -->|"a person reads, corrects and signs by command"| core
```

**The two sides meet in one place only: a person who reads a draft.** Nothing on the AI's side can load the code that signs, reach the sign-in service, or read `governance/private`. Nothing on a person's side sends anything to AI. The sign-in service
learns that you signed in, when, and a number. It never learns which decision, model or table. The AI provider never learns who signs.

### For the real project (commit 7)

| What could go wrong | What stops it | What is left |
| --- | --- | --- |
| One wrong setting opens signing | It needs the switch, a service with https that isn't on this computer, a role, and a proof for that decision. The core asks again at each signature | Somebody who can change this code can change that too. The proof is what they can't make |
| A service on this computer passes for one elsewhere | An address that names this computer, or is a bare number, is refused. The name is looked up before every call, and refused when it leads back here | **A virtual machine, a container with its own address, or a tunnel can't be told apart.** Only you know |
| Practice and real are mixed up | Other port, other cookies, no banner, a proof counts only from the service in the settings, and the confirm step says "the real ledger, for good" | A person who doesn't read |
| The allowance for early tokens hides something | At most 600 seconds, saved inside the proof, so the entry's hash covers it. A sign-in ahead of our own clock is refused whatever the allowance | A few minutes of looseness, if you set one. It is 0 |
| Somebody makes an account at the service | No role, no access. Sign-up is switched off there | The service's administrator can give a role: see above |
| A passkey isn't used | **Nothing here can see how you signed in,** unless the service names it in the token (`fresh.context`) | Only you know |
| The wrong person is linked to a signer ID | The command shows both sides, and a person types the ID. Names and addresses are never compared | The person who runs it |

## 8. Building and testing it for free

**You see every install and pull command first, and I wait for your OK,** also for what section 9 lists.

### 8.1 Keycloak in Docker, or Entra ID in the trial tenant

| | Keycloak on this computer | Entra ID in the trial tenant |
| --- | --- | --- |
| Cost | Free | Free until the trial ends |
| Lasts | As long as you like | The trial ends around January 5 |
| Several made-up people | Yes, made at each start | By hand, each with its own second factor |
| Works offline and in a throwaway copy | Yes | No |
| Shows a customer's real sign-in | No | Yes |
| Good for real signatures here | **No:** whoever controls this computer controls it | Yes |

**Recommendation: build on Keycloak, and do one small Entra test now.** I looked at others: Dex has no users of its own worth the name for this and asks another provider; ZITADEL is AGPL and needs its own database; authentik has a mixed license and more moving parts. Unit tests use
a made-up provider written for them (`tests/fake_oidc.py`), so CI never needs Keycloak.

### 8.2 One small test in the trial tenant: done on 2026-12-30

**The owner did this test, signing in with a passkey and a PIN.** What it showed comes first; the plan for it, as written before, follows.

| Try | `auth_time` | `auth_time` minus `iat` |
| --- | --- | --- |
| a, the first sign-in | There, once it was added as an ID claim | 298 seconds |
| b, a plain second visit | The same as in a | 135 seconds (an older sign-in, a newer token) |
| c, `prompt=login` | New | 300 seconds |
| d, `max_age=0` | New | 299 seconds |

- **`iat` is about five minutes early, and `auth_time` is right.** The last result was saved 7 seconds after its `auth_time` by this computer's clock, and more than five minutes after its `iat`. What follows from it is in section 2.2.
- **`prompt=login` and `max_age=0` both give a new sign-in.** We keep `prompt_login`, the documented one (2.3).
- **The app role arrived without P1,** given to a user. Entra didn't let a group be picked (2.4).
- **No name or email claim was in the token.** `amr` was empty, so nothing in it says that a passkey was used (2.3).
- **The first try had no `auth_time`:** the optional claim hadn't been saved, and nothing warned about it (step 3).

**The plan for the test.** The owner does it before January 5; commit 1 doesn't wait for it.

**What we learn that is harder later:** whether a real tenant (a) moves `auth_time` when asked for a new sign-in, (b) does it for `max_age=0`, which Microsoft doesn't document, (c) puts an app role in the token without P1, (d) leaves names out when only `openid` is asked for, and (e) dates its tokens early, so that `auth_time` is later than `iat` (2.2). Later we'd need another tenant, and Microsoft now lets only paying customers create one, or
people who open an Azure account [13].

**It isn't the last chance, though.** Microsoft's table for subscriptions gives 30 days "expired", then 90 days "disabled", before Entra ID is removed [14]. It is written for paid subscriptions and says nothing about apps of your own, so I wouldn't count on it. **The plan doesn't depend on
this test:** if you skip it, the check command does the same work before a first customer.

**What you would click** (at https://entra.microsoft.com, as the tenant's admin; no secret is made, and nobody else gets access):

1. **App registrations, New registration.** Name `counterscribe-signin-test`, "Single tenant". Redirect URI: **Web**, `http://localhost/signin-test`. Register. Note the **Application (client) ID** and **Directory (tenant) ID**.
2. **Authentication:** under "Implicit grant and hybrid flows", tick **ID tokens**. Save. (For this test only. The app itself won't use it.)
3. **Token configuration, Add optional claim, ID:** tick `auth_time`. Add. **Check that it now shows in the list:** if it wasn't saved, the token leaves it out without a warning.
4. **App roles, Create app role:** name `Business Owner`, for **Users/Groups**, value `business-owner`. Apply.
5. **Enterprise applications, `counterscribe-signin-test`, Users and groups, Add:** yourself, with that role. Look whether it lets you pick a *group*, and note yes or no.
6. **Overview:** note which license the tenant has (Free, P1 or P2). **Don't start another trial.**
7. In one browser window, open this address with your two IDs filled in, and sign in. The page at the end can't be opened, and that is expected: the answer is in the address bar.

   ```
   https://login.microsoftonline.com/TENANT/oauth2/v2.0/authorize?client_id=CLIENT&response_type=id_token&response_mode=fragment&scope=openid&redirect_uri=http%3A%2F%2Flocalhost%2Fsignin-test&nonce=a
   ```

8. Copy the whole address, then run this. It reads the clipboard and shows only times, the nonce, roles, methods and the *names* of the claims, never your name:

   ```powershell
   $t = (Get-Clipboard) -replace '.*id_token=([^&]+).*','$1'; $p = $t.Split('.')[1].Replace('-','+').Replace('_','/'); $p = $p.PadRight([math]::Ceiling($p.Length/4)*4,'='); [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($p)) | ConvertFrom-Json | ForEach-Object { $_ | Select-Object auth_time,iat,nonce,roles,amr,acrs,@{n='claim_names';e={$_.PSObject.Properties.Name -join ' '}} } | Format-List
   ```

9. Wait two minutes. In the same window, open the address again with `nonce=b`. Then with `nonce=c&prompt=login`. Then, two minutes later, with `nonce=d&max_age=0`. Run step 8 after each.
10. **Delete the app registration.** Then clear the clipboard. **Don't paste an address or a token into a chat;** the short output of step 8 is what I need.

| Try | What I expect | If not |
| --- | --- | --- |
| b, a plain second visit | No question asked; `auth_time` as in a | |
| c, `prompt=login` | You must sign in; `auth_time` is new | Entra Free can't be used for signing, and the plan must say so |
| c, `auth_time` beside `iat` (step 8 prints both) | Unknown. If `auth_time` isn't later than `iat`, the strict rule works | Note how many seconds later it is. The provider needs the allowance in 2.2; over 600 seconds, Entra can't be used until we decide again |
| d, `max_age=0` | Unknown | Entra keeps `prompt_login`, as planned |
| `roles` | `business-owner` | Roles come from groups instead |
| `claim_names` | No `name`, `email`, `preferred_username` or `upn` | The setup guide must say how to take that claim out |

I left out the web page Microsoft's guides use to read a token (jwt.ms): people report it was shut down this month, and your own computer can do it.

### 8.3 Memory: your computer froze once

Measured on 2026-12-29: 16 GB in the computer, **0.8 GB free**. Docker's virtual machine holds 8.1 GB. OpenMetadata's four containers use 5.7 GB of it and have run for 8 days.

| | Memory |
| --- | --- |
| OpenMetadata (measured) | 5.7 GB |
| Keycloak, limited to 1 GB. Its guide says at least 750 MB for a small one, 2 GB for a small production server [15] | up to 1.0 GB |
| PostgreSQL, limited to 256 MB (my estimate: about 100 MB used) | up to 0.25 GB |
| The web app (my estimate) | about 0.3 GB |
| **This step, all together** | **about 1.6 GB** |

- **Never both.** The start script looks first. If OpenMetadata is running or less than 3 GB is free, it stops and says what to do. It never stops your containers itself.
- To free the memory: `docker compose stop` in OpenMetadata's folder. The containers and their data stay as they are, and `docker compose start` brings them back. If Docker keeps the memory afterwards, close Docker Desktop and run `wsl --shutdown`.
- **Two of its containers (the server and MySQL) are set to restart whenever Docker does,** even after a stop. So after Docker Desktop is reopened, run `docker compose stop` again. The start script would notice them.
- No full pipeline while Keycloak runs. The pipeline needs PostgreSQL only.

### 8.4 PostgreSQL here and in CI

- **Here:** `docker run`, port 5433 on 127.0.0.1 only, a random password at each start. The practice database is thrown away at the end.
- **In CI:** a service container beside both jobs, pinned by its checksum. No secret. I expect about a minute more per job; that is an estimate until commit 3 runs.
- **The pipeline needs the database** from commit 3 on. `run_pipeline.ps1 -NoDatabase` runs the rest and ends with "**not checked:** the database tests". That is never a pass, so it doesn't count as the full run before a push.

### 8.5 Practice mode with several people

```powershell
powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples -People
```

It starts Keycloak and PostgreSQL with six made-up people (Contoso Owner, Analyst and Product, a Viewer, an Admin, and a Visitor who has no access), prints their throwaway passwords, and deletes everything at the end. **For two people at once,** use a normal window and a private one. The Owner and the Analyst both speak for the
Stores team, so both can open Price List and race. Without `-People`, practice works as today and needs no Docker.

The permission for made-up signers stays in the process's memory, and covers only the provider this process started. The real project refuses it.

### 8.6 What would cost money

**Nothing in commits 1 to 6.** Commit 7 needs a provider that runs elsewhere:

| What | Price | When |
| --- | --- | --- |
| Entra ID Free, through an Azure account | $0, but an Azure account asks for a card | Commit 7, if you choose it |
| Okta's free Integrator plan | $0. Made for testing integrations, and Okta may change its limits. Read its terms first | Commit 7, instead |
| Entra ID P1 | $7 per user a month, paid yearly [6] | Only to *require* a security key or use authentication contexts. The customer's cost |
| Okta | From $6 per user a month, $1,500 a year minimum [8] | The customer's cost |
| PostgreSQL in Azure, the smallest | About $16 a month: $0.017 an hour, and 32 GB at $0.115 [16] | The hosting step |
| Docker Desktop | Free for personal use, and for companies under 250 people **and** $10 million a year [17] | If that changes |

## 9. Packages and images

Checked on 2026-12-29 on PyPI, GitHub, Docker Hub and quay.io.

| | Version | Released | License | Support, and why this one |
| --- | --- | --- | --- | --- |
| [PyJWT](https://pypi.org/project/PyJWT/) | 2.15.1 | 2026-09-28 | MIT | **Installed already** (MCP brings it). Checks the token's signature and claims |
| [cryptography](https://pypi.org/project/cryptography/) | 50.0.2 | 2026-09-30 | Apache-2.0 or BSD | **Installed already.** 51.0.1 (2026-12-04) is newer; I'd move to it as its own small change |
| [psycopg](https://pypi.org/project/psycopg/) with `psycopg-binary` | 3.3.10 | 2026-12-08 | LGPL-3.0 | New. PostgreSQL's usual Python driver. 3.3.11 is 6 days old, so too new. LGPL is fine for a package we use and don't change; asyncpg (Apache-2.0) is the other choice if a lawyer ever objects |
| [PostgreSQL](https://www.postgresql.org/support/versioning/) image `postgres:18.7-alpine` | 18.7 | 2026-11-12 | PostgreSQL | Supported until November 2030. 19.0 came out on 2026-11-19; I'd wait for its first fixes |
| [Keycloak](https://www.keycloak.org/2026/12/keycloak-2684-released) image | 26.8.4 | 2026-12-21 | Apache-2.0 | Practice only. 26.8.4 fixes security problems, so not an older one. **Each version is supported only until the next, about every three months;** 27 is expected in March 2027 |

- Both images are pinned by checksum. You pull them yourself: about 125 MB for PostgreSQL, and I'll give Keycloak's size with the command.
- **The sign-in flow is our own code,** about 200 lines, around PyJWT. The other choice is Authlib 1.10.0 (BSD, 2026-12-21, 8 days old), which does more than we need. Ours can be held to one host, like the Power BI and OpenMetadata clients, and tested the same way. The risk is a mistake in it, so commit 1 tests every row
  in section 2.2 with a token that is wrong in just that way.
- No new browser package.
- **Windows 10:** normal support ended in October 2025. Extended updates now run until 2027-10-12 for those who enrolled [18]. Please check that this computer is, before it signs for real.

## 10. Commits

**Each one changes signing, settings or the practice copy, so each needs the full pipeline before it is committed.** You see screenshots first, as with the web app. None is taken by signing in or pressing Sign as somebody.

| | What it does | What you can see or check |
| --- | --- | --- |
| **1. Sign in** | Provider settings, sign-in, session, sign-out, the way back from the sign-in page (2.7), `people`, the Keycloak practice mode, the low-load rule in CLAUDE.md. Signing is off with `-People` for now | **Sign in as Contoso Owner, see "Signing as" and the role, sign out.** A Viewer and an Admin can look, and see "Signed in as". Someone without a role sees the no-access page and nothing else |
| **2. Prove it at each signature** | The proof and its order of saving, schema 4, roles from the token, several roles. A Viewer or Admin can't sign or get a proof, whatever the browser sends. The practice ledger is still a file | **Sign with a fresh sign-in.** The table shows the result. Go back, or cancel the sign-in: nothing is signed |
| **3. The database** | PostgreSQL store, definitions and proofs, permissions, comparing by decision, CI's database | **Two windows, two people, one table:** one signs, the other reads "Someone signed this decision in the meantime". Then two tables: both sign |
| **4. Who sees what** | `access.py`, groups for teams, hidden models. Which models each person sees | The Analyst sees Stores only. The map shows "something you don't have access to" |
| **5. Trail, backup, anchor** | The audit trail, which only an Admin reads, backup with the proofs, tested restore, anchor, which also holds the fingerprints of the keys | Sign, back up, restore, compare. Change a line in a practice database as its owner: `verify` says which |
| **6. Your 114, on a copy** | Move, compare, export, go back | One command: the same 114 entries, the same hash, the same file. **Your ledger isn't touched** |
| **7. The real project** | An outside provider, the check command (`check_sign_in.py`, which also compares the saved keys' fingerprints with the keys the service publishes, and, after a new sign-in, `auth_time` with `iat`), the allowance in 2.2 (0 by default, 330 seconds for Entra) with its own check that `auth_time` isn't in the future, the same allowance in `verify`, your signer ID, CLAUDE.md, the finished threat model | **Built.** The owner's service is an outside one, set up with a guide; nothing in the code names it. `ledger_database` was left out: the real ledger stays the file. **You sign one real decision on a screen.** Only if 6.2 holds. FEC has no gap today, so it would need something to decide (question 6) |

**Safety checks and tests** (checks are exact today; the rest is my estimate, and reports will give the runner's number):

| | Checks | New checks | Tests to add, about |
| --- | --- | --- | --- |
| Now | 232 | | |
| 1 | 236 | A token wrong in any one way is refused; sign-in reaches one host only; nobody gets in without a role, cookies and sessions, and the way back; no token, code or name in a log, page or error | 70 |
| 2 | 239 | No signature without a new proof for that very decision; neither schema 4 nor a saved proof holds a name or email, the 114 stay valid, and git signatures stay schema 3 until a signed-in one is there; a proof can't be used twice, by another person, or be the first sign-in | 50 |
| 3 | 242 | The database itself refuses edits; two writers never lose, double or misplace an entry; both stores write the same bytes | 50 |
| 4 | 244 | Every call goes through the one access function; nothing hidden leaks in counts, search or errors | 35 |
| 5 | 247 | What the trail may hold; a restore gives the same ledger; an old or changed ledger is caught by the anchor | 35 |
| 6 | 248 | A move changes no byte, and refuses a database that isn't empty | 15 |
| 7 | 249 | The real project signs only with an outside provider and a proof; no single setting opens it | 20 |

**Must not move:** the 114 entries and their newest hash, the policy fingerprint `6b3e75fe035a4aeb`, the FEC model's fingerprint `8c5f32754403e950`, the FEC picture and the pinned lineage results.

## 11. Room for what comes later

| Later | How this makes room |
| --- | --- |
| **Hosting templates** | Everything that differs is a setting or a secret. "127.0.0.1 only" is one rule in one file, to be decided then with `https` and `Secure` cookies |
| **More than one server** | Sessions and one-time checks sit behind two small classes. They move to the database then |
| **Teams** | It links to a table or decision by its ID. Signing always happens in the web app, with a proof |
| **Inbox and Review** | The same proof, access function and trail. A bulk sign-off uses one proof whose nonce covers the whole list |
| **Background AI drafting** | Runs under its own database role with no right to add to the ledger. It is never a person |
| **Hosted MCP server** | Uses `cs_read`. An agent acting for a person gets that person's `may_see`, never `may_sign` |
| **One shared helper for certificates** | On Windows, Python trusts every certificate in the computer's stores, and an expired one can hide a valid one with the same name. Sign-in leaves the expired ones out (`trusted()` in `oidc_client.py`). Power BI, Gemini, Claude and the FEC download still use Python's own way and could fail like that. One helper for all of them, with the same tests |
| **Seeing that a passkey was used** | Auth0's proof has an `amr` claim (how somebody signed in). Find out what it holds after a passkey and after a password, and whether Auth0 documents it. If it can tell them apart, condition 4 of section 6.2 could be checked, as a setting that other services can fill in too. Until then only the person knows |

**For the next code commit** (the owner, 2027-01-01): `scripts/check_ai_safety.py` copies `governance/` into a throwaway project in two
places, `_scan_project` and the model checks' project. Both must leave out the folder `private` by name, as `tests/support.py` does. Today
they skip `*.jsonl` and `*.json`, which covers the people file and the proofs, but a file saved there under another ending would be copied.
That commit gets a full pipeline run.

## 12. Risks

| Risk | What limits it |
| --- | --- |
| A mistake in our own sign-in code | PyJWT does the cryptography. One test per way a token can be wrong. The check command against each real provider. A review by someone else before a first customer |
| The proof annoys people who sign a lot | Bulk sign-off will take one proof. A passkey takes seconds |
| The computer runs out of memory again | Limits per container, and a start script that refuses (8.3) |
| "Every time strict" is a preview and may change | Nothing depends on it. `auth_time` is checked by us in every case |
| Entra dates its tokens five minutes early (seen in 8.2), so our strict rule refuses every Entra sign-in and proof. Microsoft doesn't document it, so it may change | Commit 7 builds the allowance: 0 by default, 330 seconds for Entra, never more than 10 minutes (2.2). `check_sign_in.py` compares the two times on a real token. Until then, and if the gap ever grows past the allowance, the app refuses: the safe side |
| Two ways to sign confuse people about strength | Each entry says which. Organizations can switch the commands off |
| Keycloak needs an update every few months | Practice only. A customer uses their own provider |
| Comparing by decision misses something the whole-ledger check caught | The rules run again inside the lock, and any difference in the result still stops it. Tests cover a change to a neighbouring table |
| It takes longer than it looks | Commits 1 to 3 are the demo. Stopping after any commit leaves everything working |

## 13. The owner's answers (2026-12-29)

The plan and all nine recommendations are approved, with seven changes.

| Question | Answer |
| --- | --- |
| 1. The real ledger for this repo | **The file** (3.5) |
| 2. Schema 4 | **Yes.** `sign.py` keeps writing schema 3 until a signed-in signature is in that ledger (2.6) |
| 3. Keep the provider's signed proof | **Yes,** never with a name or an email (2.2), and saved as section 3.4 says |
| 4. A provider on this computer opening real signing | **No.** Commit 7 waits until the owner chooses an outside one |
| 5. The Entra test | **The owner does it,** before January 5. Commit 1 doesn't wait for it (8.2). Done on 2026-12-30 |
| 6. The first real decision signed on a screen | **Decide at commit 7.** Never make up a gap |
| 7. A second approver | **The next step** (4.2) |
| 8. Packages and images | **Yes to the list in section 9.** Every install and pull command is shown first and waits for the owner's OK |
| 9. The CLAUDE.md wording | **Yes,** each line in the commit that needs it, plus the low-load rule (6.3) |

| Change | Where |
| --- | --- |
| 1. Keep the load low; the large tests in CI only | 3.3, 6.3 |
| 2. The first sign-in is not a proof | 2.2 |
| 3. No name or email in a saved proof | 2.2, 2.5 |
| 4. `sign.py` stays on schema 3 until the switch | 1.2, 2.6, 6.1 |
| 5. Proofs with the file ledger: order, CI, backup | 3.4, 3.7, 5, 6.2 |
| 6. An advisory lock, with the database's own rules as the guarantee | 3.2, 3.3 |
| 7. Coming back from the sign-in page | 2.7 |
| Also: `docker compose stop`, not `down` | 8.3 |

## 14. Sources

Read on 2026-12-29.

1. Keycloak, [Server administration guide](https://www.keycloak.org/docs/latest/server_admin/) (step-up, `max_age`, `prompt=login`); [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html): with `max_age`, `auth_time` is required
2. Microsoft, [Authorization code flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) and [OpenID Connect](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc) (`prompt`)
3. Microsoft, [Optional claims reference](https://learn.microsoft.com/en-us/entra/identity-platform/optional-claims-reference) (`auth_time`, `acrs`) and [ID token claims](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference) (`sub`, `oid`, `roles`)
4. Microsoft, [Session lifetime](https://learn.microsoft.com/en-us/entra/identity/conditional-access/concept-session-lifetime) ("Every time", "Every time strict (preview)", P1)
5. Microsoft, [Authentication context for developers](https://learn.microsoft.com/en-us/entra/identity-platform/developer-guide-conditional-access-authentication-context) (P1; not in the free edition)
6. Microsoft, [Entra pricing](https://www.microsoft.com/en-us/security/business/microsoft-entra-pricing) and [licensing](https://learn.microsoft.com/en-us/entra/fundamentals/licensing)
7. Okta, [Step-up authentication](https://developer.okta.com/docs/guides/step-up-authentication/main/) and [OpenID Connect API](https://developer.okta.com/docs/reference/api/oidc/). I read what they say about `max_age` and `prompt` in search results, not on the pages, so the check command matters here
8. Okta, [Pricing](https://www.okta.com/pricing/)
9. Google, [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) (`prompt` values)
10. Microsoft, [Group claims](https://learn.microsoft.com/en-us/entra/identity/hybrid/connect/how-to-connect-fed-group-claims) (200 groups, nested groups, app roles recommended)
11. Microsoft, [Assign users and groups to an app](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/assign-user-or-group-access-portal) (P1 for groups; no nesting)
12. PostgreSQL 18, [GRANT](https://www.postgresql.org/docs/18/sql-grant.html); [explicit locking](https://www.postgresql.org/docs/18/explicit-locking.html) (advisory locks) and [LOCK](https://www.postgresql.org/docs/18/sql-lock.html) (which rights a table lock needs); [`lock_timeout`](https://www.postgresql.org/docs/18/runtime-config-client.html); [pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html)
13. Microsoft, [Create a new tenant](https://learn.microsoft.com/en-us/entra/fundamentals/create-new-tenant)
14. Microsoft, [What happens when a subscription ends](https://learn.microsoft.com/en-us/microsoft-365/commerce/subscriptions/what-if-my-subscription-expires)
15. Keycloak, [Running in a container](https://www.keycloak.org/server/containers) (memory)
16. [Azure retail prices](https://prices.azure.com/api/retail/prices), East US: B1ms and storage, 730 hours a month
17. Docker, [Desktop license](https://docs.docker.com/subscription/desktop-license/)
18. Microsoft, [Windows 10 extended updates](https://www.microsoft.com/en-us/windows/extended-security-updates), from search results
19. Entra's early `iat`: seen in the owner's test of 2026-12-30 (8.2). Before that, from people's reports and search results, not Microsoft's documentation: [Microsoft Q&A](https://learn.microsoft.com/en-us/answers/questions/1377508/oauth-tokens-endpoint-issues-expired-token), [Keycloak forum](https://forum.keycloak.org/t/always-getting-token-was-issued-too-far-in-the-past-to-be-used-now-for-every-entraid-issued-token/31276), [OpenID Connect issue 2154](https://bitbucket.org/openid/connect/issues/2154/the-iat-claim-and-clock-skew-issues)

**Two address details for the build.** Passkeys need a domain name, never an IP address ([WebAuthn](https://www.w3.org/TR/webauthn-3/)), so the local Keycloak is opened as `localhost`, while the web app stays on `127.0.0.1`. And Entra accepts an `http://127.0.0.1` return address only when it is typed into the
app's manifest ([Redirect URIs](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url)).
