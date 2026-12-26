# Security

## Reporting a problem

Please don't open a public issue for a security problem. Use GitHub's
"Report a vulnerability" button on the Security tab of this repo instead.

## How the app is protected

- No secrets in the code. Everything sensitive comes from environment variables.
- Admin routes need a long Bearer token and are switched off when it is missing or short.
- Repeated wrong tokens lock out that address for 15 minutes.
- Rate limits on every API route.
- All database queries use placeholders. Input never becomes part of the SQL text.
- Strict input checks: https links only, fixed formats for dates, slugs, chains and addresses.
- Strict security headers and a Content Security Policy on the site and the API.
- CORS is closed unless you list allowed sites.
- The site builds pages from plain text only, so stored text can't run as code.
- Error messages never show internal details.
- Pinned package versions, weekly dependency audits, secret scanning and code scanning in CI.
