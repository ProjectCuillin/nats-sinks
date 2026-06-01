# Oracle Label Security Integration Test Target

Oracle Label Security integration testing needs a real Oracle Database target
whose policy, labels, authorizations, and protected table have already been
prepared by an authorized database security administrator. `nats-sinks` does
not create those policies and should not require the runtime sink identity to
hold administrative Oracle Label Security privileges.

This page defines the safe test-target path that unblocks the Oracle Label
Security row-label mapping evaluation. It is intentionally synthetic, optional,
and local to a maintainer-controlled release validation run.

## Purpose

The target check answers a narrow question:

> Can a least-privileged `nats-sinks` runtime identity write, read back, and
> remove one synthetic row in a prepared Oracle Label Security test table?

It does not certify a production policy, validate real classifications, prove a
cross-domain release process, or test tactical data. It only gives the project
a safe place to evaluate whether future first-party row-label mapping code is
useful and testable.

## Target Options

Use one of these target shapes:

| Target shape | Use when | Notes |
| --- | --- | --- |
| Local Oracle Database container | A maintainer has a licensed, OLS-capable image and enough local resources. | Do not assume every Oracle Database container image includes Oracle Label Security. The test target must be prepared before the runtime probe runs. |
| OCI or lab Oracle Database | A controlled database environment is easier than local container setup. | Keep credentials, wallet material, endpoints, policy names, and database details outside the repository. |
| Manual certification path | A programme team owns the Oracle Label Security environment. | Run the same synthetic probe and attach only sanitized pass/fail evidence to local release notes or issue comments. |

Autonomous Database, Oracle Database Free, and older Oracle Database images
have target-specific feature and licensing behavior. Treat Oracle Label
Security availability as a deployment prerequisite that must be confirmed by
the database owner before running the probe.

## Prepared Database Responsibilities

The database administrator owns:

- enabling Oracle Label Security where applicable;
- creating the synthetic policy, levels, compartments, groups, and labels;
- creating or migrating the synthetic test table;
- authorizing the runtime test user for the synthetic label;
- granting only the minimum insert, read, and delete privileges required for
  the probe;
- ensuring the target table and policy contain no real mission or operational
  data.

The `nats-sinks` runtime test identity owns only the synthetic probe action.
It must not administer policies, alter user authorizations, create privileged
database objects, or inspect real rows.

The helper does not create Oracle Label Security policies. It validates local
connection settings and, when explicitly allowed, writes only one synthetic
probe row into a target that already exists.

## Non-Normative Test Table

The exact policy and table design belongs to the deployment. The probe assumes
only that a prepared table exposes three validated identifiers:

| Column role | Default identifier | Purpose |
| --- | --- | --- |
| event id | `EVENT_ID` | Synthetic probe row identity. |
| OLS row label | `OLS_ROW_LABEL` | Prepared policy label column or compatible mapping target. |
| payload | `PAYLOAD_JSON` | Small synthetic JSON payload. |

The table name defaults to `NATS_SINKS_OLS_CERT_EVENTS`. Override all
identifiers with environment variables when a target uses different names.
Identifiers are validated with the same Oracle allow-list rules used by the
Oracle sink. Values are written with bind variables.

## Running The Safe Probe

With no environment gate, the helper skips successfully:

```bash
python scripts/run-oracle-label-security-target-check.py
```

Validate local configuration without connecting to Oracle Database:

```bash
export NATS_SINKS_OLS_INTEGRATION=1
export NATS_SINKS_OLS_DSN="<configured-oracle-service-name>"
export NATS_SINKS_OLS_USER="<least-privileged-runtime-user>"
export NATS_SINKS_OLS_PASSWORD_ENV="ORACLE_PASSWORD"
export ORACLE_PASSWORD="<runtime-password-from-secret-store>"

python scripts/run-oracle-label-security-target-check.py --dry-run
```

Run the live synthetic write/read/delete probe only when the prepared target is
available:

```bash
python scripts/run-oracle-label-security-target-check.py --allow-write-probe
```

The command output is sanitized JSON. It does not print passwords, wallet
material, endpoints, policy details, payload bodies from the database, or local
file paths.

## Environment Variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `NATS_SINKS_OLS_INTEGRATION` | yes | Must be `1` to enable the target check. |
| `NATS_SINKS_OLS_DSN` | yes | Oracle service name or descriptor supplied locally. |
| `NATS_SINKS_OLS_USER` | yes | Least-privileged runtime probe user. |
| `NATS_SINKS_OLS_PASSWORD_ENV` | no | Name of the password environment variable. Defaults to `ORACLE_PASSWORD`. |
| `NATS_SINKS_OLS_TABLE` | no | Prepared table identifier. Defaults to `NATS_SINKS_OLS_CERT_EVENTS`. |
| `NATS_SINKS_OLS_ID_COLUMN` | no | Event id column. Defaults to `EVENT_ID`. |
| `NATS_SINKS_OLS_LABEL_COLUMN` | no | Row-label column. Defaults to `OLS_ROW_LABEL`. |
| `NATS_SINKS_OLS_PAYLOAD_COLUMN` | no | Payload column. Defaults to `PAYLOAD_JSON`. |
| `NATS_SINKS_OLS_SYNTHETIC_LABEL_VALUE` | no | Synthetic label value. Defaults to `SYNTHETIC_UNCLASSIFIED`. |
| `NATS_SINKS_OLS_CONFIG_DIR` | no | Oracle client config directory, if required locally. |
| `NATS_SINKS_OLS_WALLET_LOCATION` | no | Wallet location, if required locally. Keep out of evidence. |
| `NATS_SINKS_OLS_WALLET_PASSWORD_ENV` | no | Name of wallet password environment variable. |
| `NATS_SINKS_OLS_SSL_SERVER_DN_MATCH` | no | Optional boolean passed through to the Oracle client. |
| `NATS_SINKS_OLS_SSL_SERVER_CERT_DN` | no | Optional certificate DN passed through to the Oracle client. |
| `NATS_SINKS_OLS_TCP_CONNECT_TIMEOUT` | no | Optional positive Oracle client timeout. |
| `NATS_SINKS_OLS_RETRY_COUNT` | no | Optional non-negative Oracle client retry count. |
| `NATS_SINKS_OLS_RETRY_DELAY` | no | Optional non-negative Oracle client retry delay. |

## Release Validation Gate

The standard sink check keeps this target disabled unless a maintainer opts in:

```bash
NATS_SINKS_RUN_ORACLE_LABEL_SECURITY_TARGET=1 scripts/check-sinks.sh
```

The gate runs the dry-run by default. Add
`NATS_SINKS_ORACLE_LABEL_SECURITY_WRITE_PROBE=1` only for a prepared target
that is safe to modify with one synthetic row.

## Relationship To Row-Label Mapping

This target unblocks the design work for optional Oracle Label Security
row-label mapping by providing a safe verification boundary. Until a prepared
target is available and the live probe has passed, first-party runtime
row-label mapping should remain disabled or deferred. Documentation-only and
database-owned mapping patterns remain the supported approach.

Any future runtime mapping feature must preserve the normal delivery invariant:
commit first, ACK last, and design for redelivery. A policy, row-label,
privilege, schema, or mapping failure must not ACK the JetStream message.

## Evidence Rules

Keep evidence sanitized:

- record only skipped, configured, passed, or failed status;
- do not publish DSNs, hostnames, wallet paths, policy names, label values,
  usernames, passwords, payloads, or database error details;
- use synthetic labels and synthetic payloads only;
- keep raw logs under ignored local folders;
- summarize results in issue comments and release notes without live target
  details.

## Related Documentation

- [Oracle Label Security With Oracle Database](oracle-label-security.md)
- [Oracle Sink](../../oracle-sink.md)
- [Security Label Profile](../../security-label-profile.md)
- [Testing](../../testing.md)
- [Commit Then ACK](../../commit-then-ack.md)
