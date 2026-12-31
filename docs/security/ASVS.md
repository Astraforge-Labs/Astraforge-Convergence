# Review against OWASP ASVS 5.0, levels 1 and 2

Each point of the [standard](https://github.com/OWASP/ASVS/tree/v5.0.0) has a line here. The topics are in our own words, so read the standard for the exact text.

This is a review by the makers. It does not replace a review by someone else or a penetration test.

- **Tested:** an automatic test shows it. The name says where: `accounts.test_x` is in `tests/test_accounts.py`.
- **Read:** checked by reading the code or a document, without a test.
- **Your setup:** depends on how you run AstraForge. The files in `deploy/` do it.
- **Gap:** not or only partly met. Decide whether you can accept it.
- **Does not apply:** AstraForge has no such part.

| Result | Points |
| --- | --- |
| Tested | 167 |
| Read | 33 |
| Your setup | 14 |
| Gap | 3 |
| Does not apply | 36 |

| Point | Topic | Result | Proof or reason |
| --- | --- | --- | --- |
| 1.1.1 | Decoding once | Read | web.py splits the address once; JSON is read once in Request.json |
| 1.1.2 | Encoding last | Tested | `server.test_interface_never_builds_html_from_text` |
| 1.2.1 | HTML output | Tested | `server.test_interface_never_builds_html_from_text`, `web.test_requests_and_errors` |
| 1.2.2 | Addresses built from input | Tested | `connectors.test_values_cannot_change_the_address` |
| 1.2.3 | JSON output | Tested | `web.test_requests_and_errors` |
| 1.2.4 | SQL | Tested | `review.test_sql_built_from_text_is_marked_and_explained` |
| 1.2.5 | Commands of the system | Tested | `review.test_no_shell_and_no_code_from_text` |
| 1.2.6 | LDAP, XPath and LaTeX | Does not apply | Not used |
| 1.2.7 | LDAP, XPath and LaTeX | Does not apply | Not used |
| 1.2.8 | LDAP, XPath and LaTeX | Does not apply | Not used |
| 1.2.9 | Regular expressions from input | Read | re.escape is used; people cannot enter expressions |
| 1.3.1 | HTML editors | Does not apply | There are none. Text is shown as text |
| 1.3.2 | Code from text | Tested | `review.test_no_shell_and_no_code_from_text` |
| 1.3.3 | Dangerous places for data | Tested | `connectors.test_values_cannot_change_the_address`, `work.test_unsafe_choices_are_refused` |
| 1.3.4 | SVG files | Tested | `tickets.test_files_cannot_run` |
| 1.3.5 | Template languages and Markdown | Tested | `server.test_interface_never_builds_html_from_text` |
| 1.3.6 | Requests to inner addresses | Tested | `connectors.test_unsafe_addresses`, `connectors.test_redirects_are_stopped` |
| 1.3.7 | Templates | Tested | `work.test_unsafe_choices_are_refused`, `work.test_every_combination_is_valid_yaml` |
| 1.3.8 | JNDI and memcache | Does not apply | Not used |
| 1.3.9 | JNDI and memcache | Does not apply | Not used |
| 1.3.10 | Format texts | Read | str.format is used only with our own texts |
| 1.3.11 | Mail headers | Tested | `tickets.test_one_email_with_everything_new` |
| 1.4.1 | Memory | Does not apply | Python and JavaScript manage memory |
| 1.4.2 | Memory | Does not apply | Python and JavaScript manage memory |
| 1.4.3 | Memory | Does not apply | Python and JavaScript manage memory |
| 1.5.1 | XML | Tested | `security.test_dangerous_and_wrong_files` |
| 1.5.2 | Stored objects | Tested | `review.test_no_shell_and_no_code_from_text` |
| 2.1.1 | Rules for values, written down | Read | docs/openapi.json and the messages of each check |
| 2.1.2 | Rules for values that belong together | Gap | Checked in code and tests, but there is no single written list |
| 2.1.3 | Limits, written down | Read | docs/SERVER.md and docs/security/THREAT_MODEL.md |
| 2.2.1 | Allowed values | Tested | `work.test_validation`, `board.test_wrong_designs`, `catalog.test_wrong_values` |
| 2.2.2 | Checks on the server | Tested | `access.test_server_answers_403_and_changes_nothing`, `isolation.test_every_role_with_every_request` |
| 2.2.3 | Values that belong together | Tested | `board.test_own_fields_check_their_values`, `rules.test_wrong_rules` |
| 2.3.1 | Steps in order | Tested | `security.test_only_an_approved_commit_is_released`, `connectors.test_expired_approval_does_nothing` |
| 2.3.2 | Limits of the work | Tested | `board.test_a_limit_holds_also_at_the_same_moment`, `rules.test_many_rules_cannot_flood_a_ticket` |
| 2.3.3 | All or nothing | Tested | `database.test_a_failed_write_leaves_nothing_behind`, `catalog.test_import_is_all_or_nothing` |
| 2.3.4 | No double use | Tested | `database.test_an_approval_runs_once_when_confirmed_many_times_at_once` |
| 2.4.1 | Too many calls | Tested | `limits.test_too_many_requests_wait`, for each person and token. Visitors are limited at sign-in, and otherwise in your proxy |
| 3.2.1 | Files shown as something else | Tested | `tickets.test_files_cannot_run`, `web.test_every_reply_carries_the_safety_headers` |
| 3.2.2 | Text shown as text | Tested | `server.test_interface_never_builds_html_from_text` |
| 3.3.1 | Cookies | Tested | `review.test_the_session_cookie` |
| 3.3.2 | Cookies | Tested | `review.test_the_session_cookie` |
| 3.3.3 | Cookies | Tested | `review.test_the_session_cookie` |
| 3.3.4 | Cookies | Tested | `review.test_the_session_cookie` |
| 3.4.1 | HSTS | Tested | `review.test_the_headers_of_the_server` |
| 3.4.2 | Other origins | Tested | `review.test_no_other_origin_is_allowed` |
| 3.4.3 | Safety headers | Tested | `web.test_every_reply_carries_the_safety_headers`, `review.test_the_headers_of_the_server` |
| 3.4.4 | Safety headers | Tested | `web.test_every_reply_carries_the_safety_headers`, `review.test_the_headers_of_the_server` |
| 3.4.5 | Safety headers | Tested | `web.test_every_reply_carries_the_safety_headers`, `review.test_the_headers_of_the_server` |
| 3.4.6 | Safety headers | Tested | `web.test_every_reply_carries_the_safety_headers`, `review.test_the_headers_of_the_server` |
| 3.5.1 | Requests from other websites | Tested | `web.test_requests_from_other_websites_are_refused`, `accounts.test_another_website_cannot_sign_someone_in_or_out` |
| 3.5.2 | Requests from other websites | Tested | `web.test_requests_from_other_websites_are_refused`, `accounts.test_another_website_cannot_sign_someone_in_or_out` |
| 3.5.3 | Reading never changes anything | Tested | `review.test_reading_changes_nothing` |
| 3.5.4 | A host name of its own | Your setup | docs/SERVER.md |
| 3.5.5 | postMessage | Tested | `review.test_the_page_uses_no_risky_parts` |
| 3.7.1 | Old browser parts | Tested | `review.test_the_page_uses_no_risky_parts` |
| 3.7.2 | Redirects to other places | Read | Only to the sign-in service and GitHub that an administrator has set |
| 4.1.1 | Content types | Tested | `web.test_every_reply_carries_the_safety_headers` |
| 4.1.2 | HTTP to HTTPS | Your setup | The proxy files in deploy/ redirect only pages |
| 4.1.3 | Headers of the proxy | Tested | `web.test_only_our_proxies_are_believed` |
| 4.2.1 | Limits of a request | Your setup | waitress and the proxy. The versions are pinned |
| 4.3.1 | GraphQL and WebSocket | Does not apply | Not used |
| 4.3.2 | GraphQL and WebSocket | Does not apply | Not used |
| 4.4.1 | GraphQL and WebSocket | Does not apply | Not used |
| 4.4.2 | GraphQL and WebSocket | Does not apply | Not used |
| 4.4.3 | GraphQL and WebSocket | Does not apply | Not used |
| 4.4.4 | GraphQL and WebSocket | Does not apply | Not used |
| 5.1.1 | File kinds and sizes, written down | Read | docs/security/THREAT_MODEL.md |
| 5.2.1 | File size | Tested | `web.test_a_too_large_body_is_refused_before_it_is_read`, `security.test_dangerous_and_wrong_files` |
| 5.2.2 | Kind of a file | Tested | `files.test_the_content_must_fit_to_the_name`. Readers go by content |
| 5.2.3 | Packed files | Tested | `work.test_archive_links_are_not_followed`, `review.test_a_packed_bomb_is_refused`, `files.test_a_file_that_grows_inside_is_stopped` |
| 5.3.1 | Files that run | Tested | `tickets.test_files_cannot_run` |
| 5.3.2 | Paths | Tested | `files.test_nothing_leads_out_of_the_folder`, `web.test_files_outside_the_page_folder_stay_private`, `work.test_unsafe_paths` |
| 5.4.1 | File names | Tested | `tickets.test_files_cannot_run` |
| 5.4.2 | File names | Tested | `tickets.test_files_cannot_run` |
| 5.4.3 | Malware scan | Tested | `files.test_a_scanner_decides_and_no_answer_means_no`. It works when you set up ClamAV, see docs/SERVER.md |
| 6.1.1 | Protection against guessing, written down | Read | docs/security/THREAT_MODEL.md |
| 6.1.2 | Words that a password may not have | Read | docs/security/THREAT_MODEL.md |
| 6.1.3 | All ways to sign in, written down | Read | docs/security/THREAT_MODEL.md |
| 6.2.1 | Length of a password | Tested | `accounts.test_weak_passwords` |
| 6.2.2 | Changing a password | Tested | `accounts.test_changing_the_password_needs_both_factors_and_ends_all_sessions` |
| 6.2.3 | Changing a password | Tested | `accounts.test_changing_the_password_needs_both_factors_and_ends_all_sessions` |
| 6.2.4 | Common passwords | Tested | `review.test_common_passwords` |
| 6.2.5 | Any characters | Tested | `review.test_passwords_are_taken_as_they_are` |
| 6.2.6 | Password fields | Tested | `review.test_password_fields` |
| 6.2.7 | Password fields | Tested | `review.test_password_fields` |
| 6.2.8 | Passwords as typed, also long ones | Tested | `review.test_passwords_are_taken_as_they_are` |
| 6.2.9 | Passwords as typed, also long ones | Tested | `review.test_passwords_are_taken_as_they_are` |
| 6.2.10 | No forced change | Read | There is no end date for a password |
| 6.2.11 | Words of the place | Tested | `accounts.test_weak_passwords` |
| 6.2.12 | Leaked passwords | Tested | `accounts.test_leaked_passwords_are_refused_without_asking_anyone`. A short list comes with AstraForge, and `ASTRAFORGE_LEAKED` names a full one |
| 6.3.1 | Guessing | Tested | `accounts.test_attempts_are_limited_and_recover` |
| 6.3.2 | Default accounts | Tested | `accounts.test_setup_makes_one_administrator_and_works_once` |
| 6.3.3 | Second factor | Tested | `accounts.test_the_whole_way_in_and_out` |
| 6.3.4 | No hidden way in | Tested | `accounts.test_nothing_else_is_public` |
| 6.4.1 | First secrets | Tested | `people.test_invitations_work_once_and_only_while_the_inviter_may_give_the_role` |
| 6.4.2 | Secret questions | Read | There are none |
| 6.4.3 | Reset | Tested | `accounts.test_a_reset_link_replaces_everything_once` |
| 6.4.4 | Lost second factor | Your setup | An administrator makes the reset link and has to check who is asking |
| 6.5.1 | Codes work once | Tested | `accounts.test_a_code_works_once_also_at_the_same_moment`, `accounts.test_recovery_codes_work_once_and_are_stored_as_hashes` |
| 6.5.2 | Stored recovery codes | Tested | `accounts.test_recovery_codes_work_once_and_are_stored_as_hashes` |
| 6.5.3 | Random codes | Tested | `review.test_secrets_come_from_a_safe_source` |
| 6.5.4 | Random codes | Tested | `review.test_secrets_come_from_a_safe_source` |
| 6.5.5 | Life of a code | Tested | `accounts.test_codes_from_long_ago_or_later_are_refused_and_small_clock_differences_are_fine` |
| 6.6.1 | Codes by phone | Does not apply | Not offered |
| 6.6.2 | Codes belong to one try | Tested | `sso.test_state_belongs_to_one_browser_and_one_try`, `tokens.test_device_sign_in` |
| 6.6.3 | Guessing of codes | Tested | `tokens.test_guessing_device_codes_is_limited` |
| 6.8.1 | Several identity providers | Tested | `sso.test_same_email_never_joins_two_people` |
| 6.8.2 | Signed answers | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 6.8.3 | SAML answers once | Your setup | Keycloak does this. See deploy/saml |
| 6.8.4 | Strength of the company sign-in | Gap | AstraForge does not ask the provider which factors were used. Set the rule there |
| 7.1.1 | Sessions, written down | Read | docs/security/THREAT_MODEL.md |
| 7.1.2 | Sessions, written down | Read | docs/security/THREAT_MODEL.md |
| 7.1.3 | Sessions, written down | Read | docs/security/THREAT_MODEL.md |
| 7.2.1 | Session secrets | Tested | `accounts.test_sessions_change_end_and_expire`, `review.test_secrets_come_from_a_safe_source` |
| 7.2.2 | Session secrets | Tested | `accounts.test_sessions_change_end_and_expire`, `review.test_secrets_come_from_a_safe_source` |
| 7.2.3 | Session secrets | Tested | `accounts.test_sessions_change_end_and_expire`, `review.test_secrets_come_from_a_safe_source` |
| 7.2.4 | Session secrets | Tested | `accounts.test_sessions_change_end_and_expire`, `review.test_secrets_come_from_a_safe_source` |
| 7.3.1 | End of a session | Tested | `accounts.test_sessions_change_end_and_expire` |
| 7.3.2 | End of a session | Tested | `accounts.test_sessions_change_end_and_expire` |
| 7.4.1 | Sign-out | Tested | `accounts.test_the_whole_way_in_and_out` |
| 7.4.2 | Disabled people | Tested | `accounts.test_an_invited_person_joins_and_a_disabled_one_is_out_at_once` |
| 7.4.3 | Sessions after a change | Tested | `accounts.test_changing_the_password_needs_both_factors_and_ends_all_sessions` |
| 7.4.4 | Sign-out in sight | Tested | At the top of every page and in Settings, Account. `review.test_sign_out_is_on_every_page` |
| 7.4.5 | An administrator ends sessions | Tested | `accounts.test_an_invited_person_joins_and_a_disabled_one_is_out_at_once` |
| 7.5.1 | Sign in again for a change | Tested | `accounts.test_changing_the_password_needs_both_factors_and_ends_all_sessions` |
| 7.5.2 | List of sessions | Tested | `accounts.test_a_person_sees_where_they_are_signed_in_and_ends_one` |
| 7.6.1 | Sessions and the company sign-in | Tested | `sso.test_group_changes_apply_at_the_next_sign_in_and_hand_given_roles_stay` |
| 7.6.2 | A session needs a click | Tested | `sso.test_state_belongs_to_one_browser_and_one_try` |
| 8.1.1 | Rules of access, written down | Read | docs/plan/ARCHITECTURE.md and docs/openapi.json |
| 8.1.2 | Rules for single fields | Read | docs/plan/ARCHITECTURE.md, Built-in roles |
| 8.2.1 | Access to functions | Tested | `access.test_every_route_is_on_the_reviewed_list`, `people.test_each_role_against_each_permission`, `isolation.test_every_role_inside_its_own_team` |
| 8.2.2 | Access to records | Tested | `isolation.test_every_role_with_every_request` |
| 8.2.3 | Access to fields | Tested | `keys.test_no_route_returns_a_saved_key`, `security.test_a_manager_sees_numbers_only`, `closed.test_only_named_people_see_a_ticket_in_any_answer` |
| 8.3.1 | The server decides | Tested | `access.test_server_answers_403_and_changes_nothing` |
| 8.4.1 | Teams are apart | Tested | `isolation.test_every_role_with_every_request`, `isolation.test_looking_at_the_other_team_is_refused`, `closed.test_the_database_keeps_areas_apart_when_the_app_forgets` |
| 9.1.1 | Signed tokens | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 9.1.2 | Signed tokens | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 9.1.3 | Signed tokens | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 9.2.1 | Signed tokens | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 9.2.2 | Signed tokens | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 9.2.3 | Signed tokens | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 9.2.4 | Signed tokens | Tested | `sso.test_wrong_tokens_are_refused`, `sso.test_a_token_signed_by_someone_else_is_refused` |
| 10.1.1 | Where tokens go | Tested | `grants.test_the_whole_way` |
| 10.1.2 | Sign-in to other services | Tested | `sso.test_state_belongs_to_one_browser_and_one_try`, `grants.test_the_whole_way` |
| 10.2.1 | Sign-in to other services | Tested | `sso.test_state_belongs_to_one_browser_and_one_try`, `grants.test_the_whole_way` |
| 10.2.2 | Sign-in to other services | Tested | `sso.test_state_belongs_to_one_browser_and_one_try`, `grants.test_the_whole_way` |
| 10.3.1 | Tokens for this API | Tested | `tokens.test_a_token_does_what_its_owner_may_do_within_its_scope`, `tokens.test_wrong_ended_and_revoked_tokens` |
| 10.3.2 | Tokens for this API | Tested | `tokens.test_a_token_does_what_its_owner_may_do_within_its_scope`, `tokens.test_wrong_ended_and_revoked_tokens` |
| 10.3.3 | Tokens for this API | Tested | `tokens.test_a_token_does_what_its_owner_may_do_within_its_scope`, `tokens.test_wrong_ended_and_revoked_tokens` |
| 10.3.4 | Strength of a token | Does not apply | A token cannot approve, decide or change an account |
| 10.4.1 | Return addresses | Does not apply | AstraForge offers only the device flow and client credentials |
| 10.4.2 | Authorization codes | Does not apply | As above |
| 10.4.3 | Authorization codes | Does not apply | As above |
| 10.4.4 | Grants | Tested | `scim.test_wrong_clients_get_no_token` |
| 10.4.5 | Refresh tokens | Does not apply | None are given out |
| 10.4.6 | PKCE as a server | Does not apply | As above |
| 10.4.7 | Open registration | Does not apply | There is none |
| 10.4.8 | Refresh tokens | Does not apply | None are given out |
| 10.4.9 | Taking a token back | Tested | `tokens.test_wrong_ended_and_revoked_tokens` |
| 10.4.10 | Clients prove who they are | Tested | `scim.test_wrong_clients_get_no_token` |
| 10.4.11 | Small scopes | Tested | `tokens.test_a_token_does_what_its_owner_may_do_within_its_scope` |
| 10.5.1 | OpenID Connect | Tested | `sso.test_wrong_tokens_are_refused` |
| 10.5.2 | OpenID Connect | Tested | `sso.test_wrong_tokens_are_refused` |
| 10.5.3 | OpenID Connect | Tested | `sso.test_wrong_tokens_are_refused` |
| 10.5.4 | OpenID Connect | Tested | `sso.test_wrong_tokens_are_refused` |
| 10.5.5 | Back-channel sign-out | Does not apply | Not offered |
| 10.6.1 | OpenID provider | Does not apply | AstraForge is not one |
| 10.6.2 | OpenID provider | Does not apply | AstraForge is not one |
| 10.7.1 | Permission for a device | Tested | `tokens.test_device_sign_in` |
| 10.7.2 | Permission for a device | Tested | `tokens.test_device_sign_in` |
| 10.7.3 | Taking a permission back | Tested | `tokens.test_wrong_ended_and_revoked_tokens` |
| 11.1.1 | Keys, written down | Read | docs/security/THREAT_MODEL.md |
| 11.1.2 | Keys, written down | Read | docs/security/THREAT_MODEL.md |
| 11.2.1 | Tested implementations | Read | The packages cryptography and argon2-cffi, and the standard library of Python |
| 11.2.2 | Changing keys | Tested | `keys.test_rotation_while_another_server_runs`, `keyservice.test_seal_open_and_rotate` |
| 11.2.3 | Strength | Read | AES-256, Ed25519 and SHA-256 |
| 11.3.1 | Encryption | Tested | `keys.test_changed_moved_or_foreign_data_is_refused` |
| 11.3.2 | Encryption | Tested | `keys.test_changed_moved_or_foreign_data_is_refused` |
| 11.3.3 | Encryption | Tested | `keys.test_changed_moved_or_foreign_data_is_refused` |
| 11.4.1 | Hashes | Tested | `review.test_weak_hashes_are_not_used` |
| 11.4.2 | Stored passwords | Tested | `review.test_passwords_are_stored_with_argon2id` |
| 11.4.3 | Hashes in signatures | Tested | `review.test_weak_hashes_are_not_used` |
| 11.4.4 | Keys from passwords | Does not apply | No key is made from a password |
| 11.5.1 | Random values | Tested | `review.test_secrets_come_from_a_safe_source` |
| 11.6.1 | Signatures | Tested | `updates.test_a_good_release_passes_and_a_changed_one_is_refused`, `evidence.test_evidence_can_be_checked_without_astraforge` |
| 12.1.1 | TLS versions | Your setup | The proxy files in deploy/. Outgoing requests use the defaults of Python and OpenSSL |
| 12.1.2 | TLS versions | Your setup | The proxy files in deploy/. Outgoing requests use the defaults of Python and OpenSSL |
| 12.1.3 | Client certificates | Does not apply | Not used |
| 12.2.1 | TLS outside | Tested | `connectors.test_unsafe_addresses`, `web.test_settings` |
| 12.2.2 | Public certificates | Your setup | deploy/container/Caddyfile gets one |
| 12.3.1 | TLS inside | Your setup | Say sslmode=verify-full in the address of the database. The check of the server and the page System warn when it is missing and the database is on another machine |
| 12.3.2 | Checking certificates | Read | net.py uses ssl.create_default_context, and nothing turns it off |
| 12.3.3 | TLS between proxy and app | Your setup | Both run on one computer by default. Use TLS when they do not |
| 12.3.4 | TLS between proxy and app | Your setup | Both run on one computer by default. Use TLS when they do not |
| 13.1.1 | Services outside, written down | Read | docs/CONNECTORS.md and docs/INTEGRATIONS.md |
| 13.2.1 | Sign-in between parts | Your setup | The database needs a password or a managed identity. Metrics need a secret |
| 13.2.2 | Small rights | Tested | `database.test_a_strong_account_is_refused`, `database.test_the_app_account_cannot_change_tables_or_history` |
| 13.2.3 | Default passwords | Tested | `install.test_install_backup_and_restore` |
| 13.2.4 | Allowed addresses | Tested | `connectors.test_unsafe_addresses`, `tickets.test_channel_addresses` |
| 13.2.5 | Allowed addresses in the network | Your setup | Set it in your firewall. docs/CONNECTORS.md lists the hosts |
| 13.3.1 | A store for secrets | Tested | `keyservice.test_moving_from_a_key_file`, `keys.test_the_database_alone_reveals_nothing` |
| 13.3.2 | Who reads secrets | Tested | `keys.test_no_route_returns_a_saved_key` |
| 13.4.1 | No source control files | Tested | `web.test_files_outside_the_page_folder_stay_private` |
| 13.4.2 | No debugging | Tested | `web.test_unexpected_errors_hide_the_details` |
| 13.4.3 | No lists of folders | Tested | `web.test_files_outside_the_page_folder_stay_private` |
| 13.4.4 | TRACE | Tested | `review.test_other_methods_are_refused` |
| 13.4.5 | Watching addresses | Tested | `web.test_health` |
| 14.1.1 | Levels of data | Read | docs/security/THREAT_MODEL.md |
| 14.1.2 | Levels of data | Read | docs/security/THREAT_MODEL.md |
| 14.2.1 | Secrets in addresses | Tested | `review.test_no_secret_travels_in_an_address` |
| 14.2.2 | Caches | Tested | `web.test_every_reply_carries_the_safety_headers` |
| 14.2.3 | Third parties | Tested | `review.test_the_page_loads_nothing_from_elsewhere` |
| 14.2.4 | Protection of data | Tested | `keys.test_the_database_alone_reveals_nothing`, `history.test_every_change_makes_one_event_without_private_text` |
| 14.3.1 | After sign-out | Tested | `review.test_sign_out_clears_the_browser` |
| 14.3.2 | No store in the browser | Tested | `web.test_every_reply_carries_the_safety_headers` |
| 14.3.3 | Data kept in the browser | Tested | `review.test_what_the_browser_keeps` |
| 15.1.1 | Time for updates | Read | SECURITY.md |
| 15.1.2 | Parts list | Tested | `review.test_the_parts_list` |
| 15.1.3 | Slow work, written down | Read | docs/security/THREAT_MODEL.md |
| 15.2.1 | Old parts | Your setup | The checks on GitHub look for known vulnerabilities each time and once a week |
| 15.2.2 | Slow work | Tested | `jobs.test_a_long_job_keeps_its_hold`, `web.test_a_too_large_body_is_refused_before_it_is_read` |
| 15.2.3 | No test code | Read | The package holds only the folder astraforge |
| 15.3.1 | Only the needed fields | Gap | Lists return chosen fields. A project returns whole ticket rows, all visible to the reader |
| 15.3.2 | Redirects | Tested | `connectors.test_redirects_are_stopped` |
| 15.3.3 | Extra fields | Tested | `review.test_extra_fields_change_nothing` |
| 15.3.4 | Address of the visitor | Tested | `web.test_only_our_proxies_are_believed` |
| 15.3.5 | Types | Tested | `review.test_wrong_types_never_break_the_server` |
| 15.3.6 | Prototypes | Read | Data from outside is never merged into objects by its own names |
| 15.3.7 | Repeated values | Read | The first source wins: a reading request uses only its address, a changing one only its body |
| 16.1.1 | Logs, written down | Read | docs/SERVER.md, Watch it |
| 16.2.1 | Who, what, when | Tested | `history.test_every_change_makes_one_event_without_private_text` |
| 16.2.2 | Time | Read | Seconds since 1970 in UTC |
| 16.2.3 | Where logs go | Read | The database, the output of the service and one optional file |
| 16.2.4 | Format | Tested | `operations.test_a_request_can_be_followed_into_its_job_without_private_text` |
| 16.2.5 | Secrets in logs | Tested | `operations.test_a_new_field_needs_a_look_first` |
| 16.3.1 | Sign-ins | Tested | `accounts.test_the_whole_way_in_and_out`, `review.test_refused_sign_ins_are_kept` |
| 16.3.2 | Refused requests | Tested | `review.test_refused_requests_are_counted` |
| 16.3.3 | Attempts to get around a check | Tested | `limits.test_a_refused_attempt_is_in_the_history_once`, `limits.test_administrators_hear_of_someone_who_searches` |
| 16.3.4 | Unexpected errors | Tested | `updates.test_a_failing_request_is_counted_without_its_content` |
| 16.4.1 | Lines in logs | Tested | `operations.test_a_wrong_trace_from_outside_is_replaced` |
| 16.4.2 | Changed logs | Tested | `history.test_a_changed_event_is_found`, `database.test_the_app_account_cannot_change_tables_or_history` |
| 16.4.3 | A copy outside | Tested | `history.test_removing_the_newest_events_is_found_with_the_outside_copy` |
| 16.5.1 | Messages of errors | Tested | `web.test_unexpected_errors_hide_the_details` |
| 16.5.2 | When a service is down | Tested | `keyservice.test_an_outage_is_bridged_for_a_short_time_and_then_recovers`, `jobs.test_a_service_failure_is_tried_again_with_growing_waits_then_listed` |
| 16.5.3 | Errors never open a door | Tested | `security.test_everything_that_stands_in_the_way`, `connectors.test_expired_approval_does_nothing` |
| 17.1.1 | WebRTC | Does not apply | Not used |
| 17.2.1 | WebRTC | Does not apply | Not used |
| 17.2.2 | WebRTC | Does not apply | Not used |
| 17.2.3 | WebRTC | Does not apply | Not used |
| 17.2.4 | WebRTC | Does not apply | Not used |
| 17.3.1 | WebRTC | Does not apply | Not used |
| 17.3.2 | WebRTC | Does not apply | Not used |
