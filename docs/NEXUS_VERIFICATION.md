# Nexus verification record

The current single-account migration was verified by successful
[Jenkins build #15](http://127.0.0.1:8085/job/first-pipeline/15/) on 2026-12-01:
446 backend tests, 223 frontend tests, seven passing Quality Gates, six Maven
JAR/POM publications and seven Docker image publications, followed by a healthy
staging deployment. `nexus-ci` is the only active service account; eight obsolete
project accounts are disabled. Release 15 is recorded, and the seven images
from release 14 were retrieved safely for rollback readiness.

See the [current completion report](NEXUS_COMPLETION_REPORT.md#single-account-migration-verified-on-2026-12-01)
for exact evidence, temporary Jenkins source configuration, the blocked hosted
Actions run and the untested clean-PC installation. The table below is the
historical November cutover record.

This file records only checks performed in the current Docker migration. See
[NEXUS_COMPLETION_REPORT.md](NEXUS_COMPLETION_REPORT.md) for the concise status
and [NEXUS_MAVEN_RUNBOOK.md](NEXUS_MAVEN_RUNBOOK.md) for operational commands.

| Check | Result | Evidence |
| --- | --- | --- |
| Compose configuration | PASS | `docker compose -f nexus/docker-compose.yml config --quiet` |
| Image compatibility | PASS | Pinned Sonatype tag `3.98.1` reports Nexus `3.98.1-01` |
| Backup integrity | PASS | Recorded SHA-256 and archive verification succeeded |
| Source preservation | PASS | Backup compared against native source; native data retained |
| Docker health/readiness | PASS | Health, status and writable endpoints returned HTTP 200 at port 8081 |
| Windows browser access | PASS | Windows HTTP request returned 200 on final port 8081 |
| Container identity | PASS | Runtime UID/GID is 200:200 |
| Volume writability | PASS | Restored database/blob paths writable by container process |
| Blob preservation | PASS | 3,373 blob files present; no read-only warnings observed |
| Native installation/backup retained | PASS | Native service stopped; source and archive retained |
| Maven local configuration audit | PASS | `python3 scripts/nexus/manage.py audit` |
| Nexus tooling tests | PASS | 45 tests after native-only test removal |
| Six application builds | PASS | 446 tests total; Maven Central used directly |
| Maven publish/download/cache through Nexus | PASS | Six SNAPSHOT artifacts, SHA-256 comparisons, Maven retrieval and stored proxy asset verified |
| Port 8081 cutover | PASS | Approved recreation completed; same volume, Windows HTTP 200, checksums/cache verified |

No result in the blocked rows should be treated as passed. The existing Java,
Spring Boot and POM configuration was not changed for this deployment.

Final host-access rerun on 2026-11-17: all six builds PASS, 446 tests, zero failures/errors/skips. The initial sandbox run failed on socket/Mockito restrictions and was cancelled.
