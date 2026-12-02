# Nexus/Maven completion report

## Final staging verification on 2026-12-01

[Jenkins first-pipeline #16](http://127.0.0.1:8085/job/first-pipeline/16/)
finished **SUCCESS** in 4 minutes 34 seconds against the current local source
snapshot. Every existing stage passed, including backend/frontend tests,
packaging, all seven SonarQube Quality Gates, six Maven JAR/POM publications,
seven Docker image builds/publications and staging deployment. The separate
browser E2E run passed all 8 tests. All 101 existing Nexus/Jenkins/Actions helper
tests, Jenkins declarative validation and actionlint passed. Nexus trusted TLS,
normal dependency retrieval and the active `nexus-ci` account's 14 repository
privileges were verified. The tracked-file scan found no known local secrets,
private keys or credential files.

Hosted GitHub Actions remains unverified: dispatch returned HTTP 422,
"Actions has been disabled for this repository." The migration details and
temporary Jenkins source configuration below still apply.

## Single-account migration verified on 2026-12-01

Jenkins [first-pipeline #15](http://127.0.0.1:8085/job/first-pipeline/15/)
finished **SUCCESS** in 4 minutes 34 seconds. It ran the current uncommitted
tracked source on top of `371ac6d51cfef7da7e09bc4b007c871909db5824`, using the
existing Jenkinsfile with every stage retained. The source setting was
temporarily changed from SCM to that exact pipeline script so no commit or push
was required. Application Java, Spring Boot and business logic were unchanged.

| Check | Result and evidence |
| --- | --- |
| Jenkins startup/JCasC | Healthy after rebuilding with the updated entrypoint; fully running with no JCasC initialization error |
| Nexus account | `nexus-ci` created through existing provisioning; a second live run preserved its saved password |
| Permissions | 14 repository privileges: browse/read on `maven-public`; browse/read/add/edit on the two Maven hosted repositories and `docker-hosted`; no admin, delete, wildcard or inherited roles |
| Jenkins credential | One Nexus username/password credential, ID and username `nexus-ci`; stored value matches the private startup secret |
| Backend tests | 446 passed; zero failures, errors or skips across six services |
| Frontend tests | 223 passed across 36 test files |
| SonarQube | Seven analysis tasks completed with Quality Gate `OK` |
| Maven publishing | All six SNAPSHOT JAR/POM pairs uploaded by the existing `deploy-file` implementation |
| Maven verification | All six hosted/group JAR/POM downloads match the exact local build SHA-256 values using `nexus-ci` over trusted TLS |
| Dependency retrieval | Existing `resolve discovery` succeeded over TLS with an empty temporary Maven dependency cache |
| Docker publishing | All seven images built, pushed and pulled with `nexus-ci`; unique tag `g371ac6d51cfe-b15` |
| Deployment | Compose succeeded; all 12 application/platform containers healthy; all seven application image IDs match the saved digest manifest |
| HTTPS health | Frontend port 4300 and gateway health port 8445 returned 200 using the deployed certificate as trust material; gateway status `UP` |
| Release state | `last-successful-release` is `15`; durable `releases/release-15.images` contains all seven pinned images |
| Rollback readiness | All seven release 14 images pulled and image IDs checked with `nexus-ci`; no retags, deployment disruption or release-pointer changes |
| Legacy accounts | Eight identified project reader/publisher accounts disabled after successful publishing; account records, passwords and roles preserved |
| Legacy job | `buy02-validation-20261201` disabled with configuration/history preserved; no enabled Jenkins job references the old credential IDs |
| Existing configuration tests | 31 Jenkins provisioning/configuration tests and 16 Actions helper tests passed locally |
| Secrets and diff | Reviewed tracked content and filenames for private material and known local secrets; final `git diff --check` passed |

### Temporary pipeline source until the updated source is published

`first-pipeline` currently retains the verified local pipeline script and
workspace. The original SCM configuration still targets remote `main`, which
references the old Nexus credential IDs. After the updated source is published
and merged into `main`, restore **Pipeline script from SCM** for the existing
job, repository `https://github.com/anass-asbai/nexus`, branch `*/main`, script
path `Jenkinsfile`, and its existing GitHub credential. A JCasC reload/restart
also restores that SCM definition; defer it until remote `main` uses `nexus-ci`.
The host backup is `.local/nexus-migration-20261201/original-config.xml`,
kept privately outside Git; an unchanged workspace backup remains in the
Jenkins home. The inline snapshot does not
automatically check out future source changes.

### Remaining verification limits

GitHub rejected a workflow dispatch on the already-published
`fix/nexus-jenkins-audit` branch with HTTP 422, **"Actions has been disabled for
this repository."** The repository Actions permission endpoint nevertheless
reports `enabled: true`; the repository is not archived or disabled. The cause
of this inconsistency could not be established through the available APIs.
Hosted execution needs to be restored before a current hosted result can be
claimed. The latest branch [hosted run](https://github.com/anass-asbai/nexus/actions/runs/46465446589)
failed at older commit `190f3fd` on nine stale pipeline assertions; the current
configuration checks pass locally. No hosted run includes the uncommitted
single-account changes.

A clean installation on another PC was **not tested** for this migration.
Creation of the missing account and repeat provisioning were verified against
the existing Nexus instance. The [Maven runbook](NEXUS_MAVEN_RUNBOOK.md#credentials-and-authentication)
documents private administrator input, initial Nexus login/EULA acceptance,
automatic secret-file creation and the protected Jenkins UI fallback. The
[Docker runbook](NEXUS_DOCKER_CI_RUNBOOK.md#5-connect-jenkins-and-configure-credentials)
documents the trust-file copies and Jenkins rebuild required on another PC.
The rollback execution branch was not invoked during this verification.

Verification ran before committing or pushing. The following sections are historical results
from earlier migrations, with their original dates and build numbers.

The original Nexus/Maven cutover was verified on 2026-11-17 at localhost port
8081. The audit evidence below adds the local Jenkins validation from
2026-11-26. The remaining sections retain the original cutover results.

## Jenkins build 12 and rollback build 13

Jenkins `first-pipeline` build **#12** passed 446 backend tests, 223 frontend
tests, and all seven SonarQube Quality Gates. It published all six existing Maven
JAR/POM pairs and verified their SHA-256 checksums. It also published all seven
Docker images, verified them by digest, and deployed a healthy staging release.
Both audit builds used Jenkins Replay with the local working tree.

![Jenkins build 12 console excerpt showing tests, publishing, and a healthy successful deployment](images/nexus/jenkins-pipeline-success.png)

*Selected lines from the original build #12 console show the test results,
publishing stages and final `SUCCESS`.*

![Jenkins build 12 SonarQube console excerpt with all seven project gate results marked OK](images/nexus/sonarqube-quality-gates.png)

*The build #12 console records the project key and SonarQube's `OK` result for
each of the seven projects.*

Build **#13** deliberately stopped only the new staging frontend after deployment.
The test removed the seven previous local Compose tags while leaving image layers
and registry references in place. Jenkins read the release #12 manifest, pulled
all seven pinned images, restored their local tags, and verified the running
image IDs and health of the recovered deployment. Build #13 finished
`FAILURE`, and release #12 remained the last successful release.

![Jenkins build 13 console excerpt showing a controlled failure and successful recovery of release 12](images/nexus/jenkins-rollback.png)

*Selected lines from the original build #13 console show the stopped frontend,
the recovery pulls, and `ROLLBACK SUCCESSFUL` followed by `Finished: FAILURE`.*

See the [Maven publishing example](NEXUS_MAVEN_RUNBOOK.md#jenkins-maven-publishing)
and the [manifest and recovery commands](NEXUS_DOCKER_CI_RUNBOOK.md#7-roll-back-and-troubleshoot).

## Verified results

| Check | Result | Evidence |
| --- | --- | --- |
| Six full application builds/tests | PASS | Previous host-access clean verify: 446 tests, zero failures/errors/skips; Java, Spring Boot and POM versions preserved |
| Nexus tooling tests | PASS | 45 tests, including cache path/checksum/retry and SNAPSHOT inventory regressions |
| Compose validation | PASS | Existing and final localhost port configurations validated |
| Maven configuration audit | PASS | Six POM coordinates, deployment IDs and settings mirror checked |
| Administrator authentication/configuration | PASS | Four required Maven repositories and readiness verified |
| Existing SNAPSHOT inventory | PASS | All six found through repository-scoped Maven groupId/artifactId/baseVersion queries |
| Artifact downloads/checksums | PASS | JAR and POM bytes match hosted/group/local SHA-256 for all six |
| Maven version retrieval | PASS | All six 0.0.1-SNAPSHOT artifacts resolved through Nexus on final port 8081 after cutover |
| Proxy caching | PASS | Repeated group/proxy downloads match the stored maven-central asset's SHA-256 |
| Runtime | PASS | Healthy, writable, non-root UID/GID 200, 127.0.0.1:8081 with buy02-nexus-data |
| Git secret/data scans | PASS | Current tracked content/path checks found no private credential files, archives, databases or secret signatures |
| Scoped diff whitespace | PASS | Nexus files and updated documentation pass |
| Entire worktree whitespace | FAIL | Pre-existing unrelated CRLF/trailing whitespace; those files were not modified by this cleanup |

## Published artifacts

All listed base versions are **0.0.1-SNAPSHOT** in **maven-snapshots**. Nexus
stores timestamped builds beneath these base versions. Latest checks only read
existing artifacts; nothing was republished or overwritten.

| Service | Maven coordinate |
| --- | --- |
| discovery | com.buy01:discovery:0.0.1-SNAPSHOT |
| gateway | com.buy01:gateway:0.0.1-SNAPSHOT |
| user-service | com.buy01:user-service:0.0.1-SNAPSHOT |
| product-service | com.buy01:product-service:0.0.1-SNAPSHOT |
| media-service | com.buy-01:media:0.0.1-SNAPSHOT |
| order-service | com.buy01:order-service:0.0.1-SNAPSHOT |

The cache verification failure was caused by comparing paths without accounting
for Nexus's leading slash. Verification now normalizes that slash, checks the
stored proxy asset SHA-256 and permits bounded retries (1, 2, 4 seconds).
Matching download bytes alone cannot pass. The helper's final inventory filter
now uses `maven.baseVersion`, which correctly finds timestamped SNAPSHOT builds.

## Responsibility handoff

- **Anas — completed:** Docker Compose deployment of Nexus, Maven repository
  provisioning, Maven publishing/retrieval/versioning, dependency proxy/cache,
  authenticated repository operations, verification and Nexus documentation.
- **Ayoub — integration responsibility:** application Dockerfiles/images,
  Docker image publishing/retrieval and CI/CD integration. No application
  Dockerfiles or CI pipelines were modified by this cleanup.
- **Cutover completed:** only Nexus was recreated on localhost 8081. The same
  buy02-nexus-data volume and image are retained. Windows HTTP, readiness,
  writability, UID/GID 200, all six artifact checksums and caching passed.

CI inputs: NEXUS_URL, NEXUS_CI_USERNAME and NEXUS_CI_PASSWORD, supplied through
the single Jenkins username/password credential `nexus-ci`. Administrator credentials
must never be supplied to Maven/CI. Remote CI needs an authenticated TLS endpoint
or SSH tunnel; do not broaden the localhost bind.

## Preserved data and deferred work

The native installation and `/var/lib/nexus` are preserved. The verified archive
`/var/backups/nexus/native-3.98.1-01-20261117T115025Z.tar` remains available;
recorded SHA-256:
`6e191d2ae6b34e798b0ecef0b5c9f3b4935ae1101e66a125802f0ffeb169dfdf`.
The approved Nexus container recreation and port mapping change were executed.
Read-only before/after hashes and metadata prove the complete native installation
and data are unchanged. The backup SHA-256 still matches the verified archive;
the native service remains inactive. Docker volume name, driver, mountpoint and
creation timestamp are unchanged. No artifacts, volumes or backups were deleted.
The private credential file is byte-for-byte unchanged; endpoint overrides are
in memory only. No credentials were reset.

Fresh Compose startup, private admin setup and idempotent provisioning were
verified in the separate onboarding instance on port 28081. Its end-to-end
publish test remains subject to operator EULA acceptance; it is distinct from
the fully verified migrated instance on 8081. The test volume is retained.

Full-worktree whitespace cleanup is outside Anas's Nexus scope; stage only the
reviewed Nexus changes. No automatic commit, push or merge was performed.

See [NEXUS_MAVEN_RUNBOOK.md](NEXUS_MAVEN_RUNBOOK.md) for onboarding, backup,
rollback, CI endpoints and the completed cutover record.

## Post-cutover results

All requested post-cutover checks PASS, including actual Maven retrieval of all
six versions through port 8081. Windows HTTP returned 200, both status
and writable endpoints returned 200, and no blob-store read-only warnings were
found in the recreated container logs. Each service's JAR and POM SHA-256 matches
its hosted download, group download and local build. No artifacts were
republished. The existing unmanaged-volume Compose warning was informational;
identity checks confirm the original volume was reused rather than replaced.
There are no remaining cutover verification failures. The existing worktree
whitespace issues and Ayoub's CI/image integration
remain separate from the completed deployment.
