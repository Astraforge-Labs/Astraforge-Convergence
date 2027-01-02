# Single sign-on and provisioning

AstraForge uses OpenID Connect for single sign-on (SSO) and SCIM 2.0 for provisioning. Accounts can be created at the first sign-in (just-in-time provisioning), by SCIM, or by invitation. You set up the sign-in under **Administration, Single sign-on**, and provisioning under **Teams, Provisioning**, as a platform administrator. Keep one or two administrators with a password for the day when single sign-on does not work.

These steps follow the public documentation of each product. They were tested with simulated services that send the same messages. Keycloak was tested as a real server, and sign-in with Entra ID in one test tenant. Okta, SailPoint and SCIM from Entra ID have not been tested live yet.

## How access is decided

- A person is recognized by the provider and their permanent ID there, never by email address.
- Everyone whom your provider lets in gets an account at the first sign-in. Nobody has to be invited in AstraForge first. You can limit this to people with a mapped role, or turn it off, in the settings of the provider.
- New people start with what **Administration, Single sign-on, What new people start with** says: only their own chat, to-dos, calendar and files, or a role in a team that you choose, such as a team called Everyone. Mapped roles come on top. **Teams, People** shows who is new and has nothing else yet.
- A new role counts with the next click. To see its sections in the menu, reload the page.
- Roles from the identity provider and roles given by hand are kept apart. A sync never removes a role that someone gave by hand, except through a governance tool.
- Disabling a person ends their sessions at once. Their work and history stay.
- AstraForge never lets a tool remove the last platform administrator.
- A tool that takes access from more than 10 people and more than a quarter of everyone within a day is paused. An administrator looks and resumes it.

## Several providers, a test, and no passwords

- **Save as many providers as you need**, also Entra ID and Okta at the same time, or two tenants of Entra ID after a merger. The client secret is kept encrypted and is never shown again.
- **Test sign-in** opens your provider in a window and checks everything that a real sign-in checks. It says who came back and signs nobody in. A provider can be enabled only after a test has passed. After a change of its address, client ID or secret, test it again.
- **Enable** puts its button on the sign-in page, such as *Login with Entra SSO*. With two enabled providers there are two buttons. **Turn off** keeps the settings and signs out everyone who came through it. AstraForge names the people who then have no other way in.
- **To move from one provider to the other**, enable both for a while. Each person opens **Settings, Account** and connects the new one. Someone without a password needs a single sign-on that is less than ten minutes old for that. Then turn the old one off. Accounts, work and roles stay.
- **Only the company sign-in** ends passwords for everyone but one or two emergency administrators. Two are safer. To allow passwords again, a second administrator has to agree when there is one.
- No change may leave you without an administrator who can sign in. If it happens all the same, `astraforge --config FOLDER server rescue EMAIL` on the server makes a way in.

## From passwords to single sign-on

People who started with a password keep their account, their work and their roles. Nothing is copied.

1. Add single sign-on as below. To manage roles in AstraForge only, leave the roles from groups empty.
2. Each person signs in with their password once more, opens **Settings, Account**, and presses **Connect**. They type their password and a code, sign in at the company, and come back to the same account.
3. They sign out and come in through **Login with …**. When that works, **Turn off my password** ends the old way.
4. **Teams, People** shows who signs in with a password, with the company, or with both.

Somebody new gets an invitation as before, and can accept it with the company account instead of a password.

Whoever presses **Login with …** before that gets no second account. The page says to sign in the old way first and to connect. AstraForge never joins two accounts because their email addresses are the same. Whoever can write an address into a directory could otherwise open somebody else's account. One administrator always keeps a password. When someone needs theirs again, an administrator makes a reset link.

## Entra ID

Sign-in:

1. In Entra ID, register an application. Copy the redirect address from AstraForge into a **Web** platform.
2. Create a client secret.
3. Create app roles, for example `AstraForge.Payments.Developer`, and assign people or groups to them in the enterprise application. App roles have no limit of 200 groups, and their names are readable.
4. Decide who may sign in. Entra ID lets in everyone of the tenant, with its guests. To choose people yourself, open **Enterprise apps**, your app, **Properties**, set **Assignment required** to **Yes**, and add them under **Users and groups**.
5. In AstraForge, choose **Entra ID** and enter the tenant ID, the client ID and the secret. Test it, then enable it.
6. Map each app role to a team and a role. Leave this out when you give roles in AstraForge.

Provisioning:

1. In AstraForge, choose **Add provisioning**, then **Adds people for Entra ID**. In the settings of the provider, choose that nobody gets an account at the first sign-in.
2. In the enterprise application, open **Provisioning**, choose automatic, and enter the SCIM address and the bearer token.
3. In the attribute mappings, map `objectId` to `externalId`. AstraForge matches it with the claim `oid` at sign-in.
4. Assign groups and turn provisioning on. Map the names of these groups to roles in AstraForge.

## Okta

1. Create an app integration with OpenID Connect and the type **Web Application**. Copy the redirect address from AstraForge.
2. Add a `groups` claim to the ID token, with a filter for the groups that AstraForge should see.
3. In AstraForge, choose **Okta** and enter the address where your people sign in, for example `COMPANY.okta.com`, the client ID and the secret. Test it, then enable it.
4. For provisioning, add an app with SCIM 2.0 and a header token. Use `userName` as the unique field, and push the groups that you mapped. In AstraForge, choose `sub` as the claim that matches provisioned people, and send the Okta user ID as `externalId`.

## SailPoint Identity Security Cloud

SailPoint should be a **governance tool**: it reads every account, sees each role in each team as an entitlement, gives and removes access after a request or certification, and disables leavers.

In AstraForge, choose **Add provisioning**, then **Governs all accounts and roles**. Keep the values that are shown once.

In SailPoint, create a source with the SCIM 2.0 connector. The fields are described in [SailPoint's own guide](https://documentation.sailpoint.com/connectors/scim_2_0/saas/help/connecting.html).

| Field in SailPoint | Value from AstraForge |
|---|---|
| Base URL or host URL | SCIM address |
| Authentication type | OAuth 2.0 |
| Grant type | Client credentials |
| OAuth 2.0 token URL | Token address |
| Client ID and client secret | The values that were shown once |

Then set up the source:

1. **Test the connection** and discover the schema. `userName` is the account name, `id` the account ID.
2. **Correlation:** match `externalId` with the ID that you use for people, for example the employee number. Use the email address only when nothing better exists, because it can change hands.
3. **Aggregate accounts**, then **entitlements** of the type group. Each entitlement is named after a team and a role, for example `Payments: Developer`. A role for all teams of a division is called `Division Shops: Developer`. The name `Everywhere: Platform administrator` gives full control, so mark it as privileged and require approval.
4. **Create profile:** `userName`, `externalId`, `displayName`, `emails` and `active`.
5. **Access profiles:** put the entitlements of a job into an access profile, such as "Payments developer".
6. **Certification:** when a reviewer revokes an entitlement, SailPoint removes the person from the group, and the right ends with their next click.
7. **Leavers:** use the disable action for the account. AstraForge treats a delete as disable too, because the history still needs the person.

### The requests, one by one

You can run these with any HTTP client to check a server before you connect SailPoint. The same requests run in AstraForge's own tests.

Get a token:

```http
POST /scim/token
Content-Type: application/x-www-form-urlencoded

grant_type=client_credentials&client_id=CLIENT_ID&client_secret=CLIENT_SECRET
```

Read accounts in pages, and find an entitlement:

```http
GET /scim/v2/Users?startIndex=1&count=100
```

```http
GET /scim/v2/Groups?filter=displayName eq "Payments: Developer"
```

Create an account:

```http
POST /scim/v2/Users

{
  "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
  "userName": "asha.rao@example.com",
  "externalId": "E1007",
  "displayName": "Asha Rao",
  "name": {"givenName": "Asha", "familyName": "Rao"},
  "emails": [{"value": "asha.rao@example.com", "type": "work", "primary": true}],
  "active": true
}
```

Give access, then remove it after a certification:

```http
PATCH /scim/v2/Groups/GROUP_ID

{
  "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
  "Operations": [{"op": "add", "path": "members", "value": [{"value": "USER_ID"}]}]
}
```

```http
PATCH /scim/v2/Groups/GROUP_ID

{
  "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
  "Operations": [{"op": "remove", "path": "members[value eq \"USER_ID\"]"}]
}
```

Disable a leaver:

```http
PATCH /scim/v2/Users/USER_ID

{
  "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
  "Operations": [{"op": "replace", "path": "active", "value": false}]
}
```

## SAML

AstraForge itself speaks only OpenID Connect. Entra ID, Okta and Ping offer both, so use that first. If your company allows only SAML, put Keycloak in between. `deploy/saml` has a ready realm for it.

1. Add `KEYCLOAK_HOST`, `KEYCLOAK_ADMIN_PASSWORD` and `KEYCLOAK_DATABASE_PASSWORD` to `deploy/container/.env`. Use long random passwords.
2. In `deploy/saml/realm.json`, replace both `CHANGE-ME.example.com` addresses with yours.
3. In `deploy/container`, run `docker compose -f compose.yaml -f ../saml/compose.yaml up -d --wait`.
4. Open `https://KEYCLOAK_HOST/admin` from your own network, sign in as `admin`, and choose the realm **astraforge**.
5. Under **Identity providers**, add **SAML** with the alias `company`. Import the metadata of your company's identity provider. Keep signature checks on, ask for signed assertions, and choose the persistent name ID.
6. Add mappers of the type **Attribute Importer** for `email`, `firstName`, `lastName`, `employee` and `groups`. `employee` must be a permanent number that SCIM also sends as `externalId`.
7. Give your company's administrators the metadata address of the broker, which Keycloak shows on the same page.
8. Copy the secret of the client `astraforge` from Keycloak. In AstraForge, add a provider of the kind **Another provider** with the issuer `https://KEYCLOAK_HOST/realms/astraforge`, the claim `groups`, and `employee` as the claim that matches provisioned people.

The administration pages of Keycloak answer only to private addresses. Give your own administrator account there a second factor, and delete the first `admin` account.

## When something does not work

| What you see | What to do |
|---|---|
| "nobody has given you access" at sign-in | Compare the group or app role with the mappings. Entra ID sends groups by object ID, not by name |
| "more groups than Entra ID sends" | Use app roles, or send only the groups assigned to the application |
| 401 from SCIM | The token was removed or has expired. Create a new provisioning entry |
| 503 from SCIM | The tool is paused. Check why it wants to remove so many people, then resume it |
| 409 from SCIM | The user name is taken, or this is the last platform administrator |

Every change is in the history with the name of the tool that made it.
