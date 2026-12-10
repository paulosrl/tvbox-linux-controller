# AWS Lambda & Alexa Skill Artifacts

- `lambda_function.py` — Python 3.13 Lambda handler reading `SQS_QUEUE_URL`, `STATUS_API_URL`, `STATUS_API_TOKEN`, and `COMMAND_HMAC_KEY` from environment variables (using generic host names `Desktop` and `Server`).
- `interaction-model.json` — Alexa Custom Skill interaction model (`pt-BR`) with `LigarComputadorIntent`, `DesligarComputadorIntent` (mandatory verbal confirmation), and `ConsultarStatusIntent` (10 sample utterances).

Customize the host names (`Desktop`, `Server`) in both files and in `/etc/alexa-aws/controle-permissoes.json` before deploying.
