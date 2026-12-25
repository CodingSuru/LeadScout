# Vendored third-party code

`verifier/`, `data/disposable_domains.txt` and `LICENSE` are copied unmodified from
https://github.com/koprjaa/email-verifier (MIT License, (c) Jan Alexandr Kopriva).
LeadScout calls its `EmailVerifier.verify_single_email()` for SMTP / catch-all / disposable checks.
To update: replace the `verifier/` folder with the newer upstream copy.
