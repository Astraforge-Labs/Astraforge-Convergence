# SPDX-License-Identifier: AGPL-3.0-only
"""Signs a person in with SAML against a real Keycloak, which plays the company and the broker in two realms.

The person was created by SCIM before, and the sign-in must reach exactly that person. Run by the GitHub workflow.
"""

import html
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).parents[2]))
from astraforge import access
from astraforge.accounts import Accounts, Refused
from astraforge.scim import Scim
from astraforge.server import App
from astraforge.sso import SignOn

BASE, OURS = os.environ.get("KEYCLOAK", "https://localhost:8443"), "https://a.example.com"


def call(method, path, body=None, token=None, form=None):
    data = urlencode(form).encode() if form else json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        BASE + path,
        data,
        {
            "Content-Type": "application/x-www-form-urlencoded" if form else "application/json",
            **({"Authorization": "Bearer " + token} if token else {}),
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request) as reply:
            raw = reply.read()
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"{method} {path}: {exc.code} {exc.read()[:500]}") from None
    return json.loads(raw) if raw else None


class Stop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Browser:
    def __init__(self):
        self.open_url = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()), Stop())

    def go(self, address, form=None):
        """Follows redirects and the forms that send themselves. Returns the address back at AstraForge, or a page that waits for a person."""
        for _ in range(30):
            if address.startswith(OURS):
                return address, ""
            try:
                with self.open_url.open(address, urlencode(form).encode() if form else None) as reply:
                    page = reply.read().decode()
            except urllib.error.HTTPError as exc:
                if exc.code not in (301, 302, 303, 307):
                    raise SystemExit(
                        f"{address}: {exc.code} {re.sub('<[^>]+>', ' ', exc.read().decode())[:800]}"
                    ) from None
                address, form = urljoin(address, exc.headers["Location"]), None
                continue
            target, fields = self.form(page)
            if "SAMLRequest" in fields or "SAMLResponse" in fields:
                address, form = urljoin(address, target), fields
                continue
            return address, page
        raise SystemExit("Too many steps.")

    @staticmethod
    def form(page):
        found = re.search(r"<form[^>]*action=\"([^\"]*)\"", page, re.I)
        fields = {}
        for tag in re.findall(r"<input[^>]*>", page, re.I):
            named = dict((k.lower(), html.unescape(v)) for k, v in re.findall(r"(\w+)=\"([^\"]*)\"", tag))
            if "name" in named:
                fields[named["name"]] = named.get("value", "")
        return html.unescape(found[1]) if found else "", fields


def company(token):
    """A realm that plays the identity provider of the company, with two people."""
    broker = f"{BASE}/realms/astraforge"
    attribute = lambda n, multi=False: {
        "name": n,
        "protocol": "saml",
        "protocolMapper": "saml-user-attribute-mapper",
        "config": {
            "user.attribute": n,
            "attribute.name": n,
            "attribute.nameformat": "Basic",
            "aggregate.attrs": str(multi).lower(),
        },
    }
    prop = lambda n: {
        "name": n,
        "protocol": "saml",
        "protocolMapper": "saml-user-property-mapper",
        "config": {"user.attribute": n, "attribute.name": n, "attribute.nameformat": "Basic"},
    }
    person = lambda n, number, groups: {
        "username": n,
        "enabled": True,
        "emailVerified": True,
        "email": "shared@example.com" if n == "ben" else f"{n}@example.com",
        "firstName": n.title(),
        "lastName": "Test",
        "attributes": {"employee": [number], "groups": groups},
        "credentials": [{"type": "password", "value": "test-only", "temporary": False}],
    }
    call(
        "POST",
        "/admin/realms",
        {
            "realm": "company",
            "enabled": True,
            "sslRequired": "external",
            "components": json.loads((Path(__file__).parent / "realm.json").read_text())["components"],
            "users": [person("asha", "E1007", ["Developers", "Others"]), person("ben", "E1008", ["Others"])],
            "clients": [
                {
                    "clientId": broker,
                    "protocol": "saml",
                    "redirectUris": [broker + "/*"],
                    "attributes": {
                        "saml.assertion.signature": "true",
                        "saml.server.signature": "true",
                        "saml.client.signature": "false",
                        "saml.force.post.binding": "true",
                        "saml_name_id_format": "persistent",
                        "saml_force_name_id_format": "true",
                    },
                    "protocolMappers": [
                        prop("email"),
                        prop("firstName"),
                        prop("lastName"),
                        attribute("employee"),
                        attribute("groups"),
                    ],
                }
            ],
        },
        token,
    )
    config = call(
        "POST",
        "/admin/realms/astraforge/identity-provider/import-config",
        {"providerId": "saml", "fromUrl": f"{BASE}/realms/company/protocol/saml/descriptor"},
        token,
    )
    config |= {
        "entityId": broker,
        "nameIDPolicyFormat": "urn:oasis:names:tc:SAML:2.0:nameid-format:persistent",
        "principalType": "SUBJECT",
        "validateSignature": "true",
        "wantAssertionsSigned": "true",
        "syncMode": "FORCE",
        "wantAuthnRequestsSigned": "false",
    }
    call(
        "POST",
        "/admin/realms/astraforge/identity-provider/instances",
        {
            "alias": "company",
            "displayName": "Company",
            "providerId": "saml",
            "enabled": True,
            "trustEmail": True,
            "firstBrokerLoginFlowAlias": "first broker login",
            "config": config,
        },
        token,
    )
    for theirs in ("email", "firstName", "lastName", "employee", "groups"):
        call(
            "POST",
            "/admin/realms/astraforge/identity-provider/instances/company/mappers",
            {
                "name": theirs,
                "identityProviderAlias": "company",
                "identityProviderMapper": "saml-user-attribute-idp-mapper",
                "config": {
                    "syncMode": "FORCE",
                    "attribute.name": theirs,
                    "attribute.name.format": "ATTRIBUTE_FORMAT_BASIC",
                    "user.attribute": theirs,
                },
            },
            token,
        )
    client = call("GET", "/admin/realms/astraforge/clients?clientId=astraforge", token=token)[0]
    call(
        "PUT",
        f"/admin/realms/astraforge/clients/{client['id']}",
        {**client, "redirectUris": [OURS + "/auth/sso/callback"], "secret": "test-only-secret"},
        token,
    )


def main():
    token = call(
        "POST",
        "/realms/master/protocol/openid-connect/token",
        form={"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": "test-only"},
    )["access_token"]
    company(token)
    with tempfile.TemporaryDirectory() as folder, access.acting_as(access.LOCAL_PERSON):
        app = App(Path(folder))
        accounts = Accounts(app.db, app.vault, app.people)
        sso = SignOn(app.db, app.vault, app.people, accounts, OURS)
        scim = Scim(app.db, app.people, sso.directory, OURS)
        team = app.people.add_team("Payments", None)["id"]
        provider = sso.save(
            {
                "name": "Company",
                "issuer": f"{BASE}/realms/astraforge",
                "client_id": "astraforge",
                "secret": "test-only-secret",
                "claim": "groups",
                "match_claim": "employee",
                "add_people": False,
                "mappings": [{"value": "Developers", "team": team, "role": "developer"}],
            }
        )["id"]
        secret = scim.add_client({"name": "Tool", "provider": provider})["token"]
        made = {}
        for name, number in (("asha", "E1007"), ("ben", "E1008")):
            status, made[name] = scim.answer(
                "POST",
                "Users",
                {},
                {"userName": f"{name}@example.com", "externalId": number, "displayName": name.title()},
                "Bearer " + secret,
            )
            assert status == 201, made[name]

        def sign_in(name, test=""):
            address, cookie = sso.start(provider, test=test)
            browser = Browser()
            address, page = browser.go(address + "&kc_idp_hint=company")
            if page:
                target, fields = browser.form(page)
                if "password" not in fields:
                    raise SystemExit("No sign-in form: " + re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", page))[:800])
                address, page = browser.go(
                    urljoin(address, target), {**fields, "username": name, "password": "test-only"}
                )
            if page:
                raise SystemExit("Stopped at a page: " + re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", page))[:800])
            found = sso.finish({k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}, cookie, None)
            return found if test else accounts.who(found)

        sign_in("asha", test=made["asha"]["id"])  # a provider counts only after a test that signs nobody in
        assert not sso.public()
        sso.switch(provider, True)
        for _ in range(2):  # the first time links the account, the second time uses the link
            who = sign_in("asha")
            assert who.id == made["asha"]["id"] and set(who.rights) == {team}, who
        try:
            sign_in("ben")
            raise SystemExit("Ben has no mapped group and still came in.")
        except Refused:
            pass
        assert len(app.people.everyone()) == 2
    print("SAML sign-in reached the person that SCIM created. A person without a mapped group stayed out.")


main()
