# Buy02

Buy02 is a Spring Boot microservices and Angular marketplace: products/images,
search and price sliders, shopping cart, Pay on Delivery, orders and customer/seller
analytics.

**On a new PC, follow steps 1–6 below in order.** Run commands in **Bash or Zsh on Linux**
from the repository root. They configure the existing host-Docker Jenkins setup;
you do not need Docker-in-Docker. Windows/macOS host setup is not covered here.

| What you want | URL after startup |
| --- | --- |
| Staging app built by Jenkins | **https://localhost:4300** |
| Jenkins | **http://localhost:8085** |
| SonarQube | **http://localhost:9000** |
| Nexus | **http://localhost:8081** |
| Optional local development app | https://localhost:4200 |

Port 4300 is used for staging; the optional development app uses 4200.
A fresh PC starts with empty application databases;
create your seller/client accounts through the website. Secrets and existing
application data are not included in a Git clone.

## 1. Install prerequisites and clone

For the Jenkins/staging path install:

- Git, Docker Engine with Docker Compose v2, Python 3, OpenSSL, curl and `iproute2`.
- A host JDK with `java` and `keytool` to generate the Nexus Java truststore.
- A browser and a Cloudinary account with working image-upload credentials.
- Internet access for Docker images, Jenkins plugins, Maven/npm dependencies and
  Cloudinary. Allow sufficient free RAM and disk for the builds and SonarQube.

Use the [Docker Engine installation instructions](https://docs.docker.com/engine/install/)
for your Linux distribution. Your normal user must be able to run Docker commands
without `sudo`, using either rootless Docker or your configured Docker permissions.
Jenkins contains Java 21, Node.js 24.20.0 and the build tools. Install the Java 21
JDK on the host to generate the Nexus truststore. Host Node.js and npm are for
local development.

```bash
git --version
docker info
docker compose version
python3 --version
openssl version
curl --version
ip -4 route
java -version
command -v keytool

git clone https://github.com/anass-asbai/nexus.git
cd nexus
```

Prepare the Linux host for SonarQube's embedded Elasticsearch:

```bash
sysctl vm.max_map_count
sysctl fs.file-max
ulimit -n
ulimit -u
```

The documented requirements are at least 524288 memory-map areas, 131072 file
descriptors and 8192 threads. If your values are lower, have the host administrator
apply the [SonarQube Linux prerequisites](https://docs.sonarsource.com/sonarqube-community-build/server-installation/pre-installation/linux).
For example, a lower memory-map limit can be raised with:

```bash
sudo sysctl -w vm.max_map_count=524288
```

That command lasts until reboot; the linked instructions explain persistent
settings and service limits. These are host prerequisites, not application settings.

## 2. Create private configuration — fresh PC only

This block generates new JWT, database, TLS-keystore and Sonar database passwords.
It stops if either configuration already exists, so it does not overwrite an
existing installation. Run it only for the first setup on a new PC.

```bash
umask 077
python3 - <<'PY'
from pathlib import Path
import secrets

folder = Path('jenkins-lab/jenkins-secrets')
app = folder / 'buy01-env'
sonar = Path('jenkins-lab/.env')
if app.exists() or sonar.exists():
    raise SystemExit('Configuration already exists. Keep it and continue with the next step.')
folder.mkdir(parents=True, exist_ok=True)
folder.chmod(0o700)
values = {'JWT_SECRET': secrets.token_hex(32), 'MONGO_ROOT_USERNAME': 'buy02_admin'}
for name in ('SERVER_SSL_KEY_STORE_PASSWORD', 'MONGO_ROOT_PASSWORD',
             'PRODUCT_MONGO_PASSWORD', 'MEDIA_MONGO_PASSWORD',
             'USER_MONGO_PASSWORD', 'ORDER_MONGO_PASSWORD'):
    values[name] = secrets.token_hex(24)
lines = []
for line in Path('.env.example').read_text().splitlines():
    key = line.split('=', 1)[0]
    lines.append(f'{key}={values[key]}' if key in values else line)
app.write_text('\n'.join(lines) + '\n')
sonar.write_text('SONAR_DB_PASSWORD=' + secrets.token_hex(24) + '\n')
app.chmod(0o600)
sonar.chmod(0o600)
print('Created private configuration. Set the three Cloudinary values next.')
PY
```

Open **`jenkins-lab/jenkins-secrets/buy01-env`** in your editor and replace only
these three example values with your Cloudinary account values:

| Variable | Where its value comes from |
| --- | --- |
| `CLOUDINARY_CLOUD_NAME` | Cloudinary dashboard's **Cloud name**, not the key's display name |
| `CLOUDINARY_API_KEY` | The active API key |
| `CLOUDINARY_API_SECRET` | The matching API secret |

Use valid `KEY=value` lines; quote values containing shell-special characters.
Keep the generated JWT/database/keystore values. Staging rejects unchanged example
Cloudinary values; image upload cannot work without real provider credentials.
Use current private credentials, not values copied from old source history.

Create the Jenkins administrator password using a hidden prompt:

```bash
bash -c '
  umask 077
  IFS= read -r -s -p "Choose a Jenkins admin password: " buy02_admin_password || exit 1
  printf "\n"
  [ -n "$buy02_admin_password" ] || exit 1
  password_file=jenkins-lab/jenkins-secrets/jenkins-admin-password
  printf "%s\n" "$buy02_admin_password" > "$password_file" && chmod 600 "$password_file"
'
```

This public repository needs no GitHub PAT. Leave `github-username` and `github-pat`
absent. They are optional for a private repository. Keep all secret files out of Git
and chat. Legacy internal names such as `buy01-env`, Java packages, browser storage
keys, Sonar project keys and volume names remain for compatibility; the website
brand is BUY02.

## 3. Generate matching HTTPS certificates

Run once for this fresh installation. The PKCS12 password is read from the
configuration generated above, so the gateway and keystore use the same password.

```bash
openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 365 \
  -keyout jenkins-lab/jenkins-secrets/gateway-keystore.key \
  -out jenkins-lab/jenkins-secrets/gateway-keystore.crt \
  -subj '/CN=localhost' \
  -addext 'subjectAltName=DNS:localhost,DNS:gateway,IP:127.0.0.1'

buy02_keystore_password=$(sed -n 's/^SERVER_SSL_KEY_STORE_PASSWORD=//p' jenkins-lab/jenkins-secrets/buy01-env)
export buy02_keystore_password
openssl pkcs12 -export -name gateway \
  -inkey jenkins-lab/jenkins-secrets/gateway-keystore.key \
  -in jenkins-lab/jenkins-secrets/gateway-keystore.crt \
  -out jenkins-lab/jenkins-secrets/gateway-keystore.p12 \
  -passout env:buy02_keystore_password
unset buy02_keystore_password
chmod 600 jenkins-lab/jenkins-secrets/*
```

These are self-signed local certificates. Accept/trust the localhost certificate
in your browser. On an existing installation, keep its certificates and
matching password rather than rerunning fresh-install steps.

## 4. Start SonarQube and create its token

```bash
docker compose --env-file jenkins-lab/.env -p jenkins-lab -f jenkins-lab/compose.yml config --quiet
docker compose --env-file jenkins-lab/.env -p jenkins-lab -f jenkins-lab/compose.yml \
  up -d --wait --wait-timeout 900 sonar-db sonarqube
```

Open **http://localhost:9000**. On a fresh instance sign in with `admin` / `admin`,
change the password, then open **My Account → Security → Generate Tokens**.
Generate an administrator **User Token** (not a Project Analysis Token).

Save it using this hidden Bash prompt. This also works when your terminal uses
Zsh. Pressing Enter without a token leaves the existing file intact.

```bash
bash -c '
  IFS= read -r -s -p "SonarQube administrator User Token: " token || exit 1
  printf "\n"
  if [ -z "$token" ]; then
    echo "Enter a SonarQube administrator User Token." >&2
    exit 1
  fi
  umask 077
  file=jenkins-lab/jenkins-secrets/sonar-bootstrap-token
  printf "%s\n" "$token" > "$file" && chmod 600 "$file"
'
```

Provision the seven projects, analysis tokens, exact project keys and internal
Jenkins quality-gate webhook:

```bash
docker compose --env-file jenkins-lab/.env -p jenkins-lab -f jenkins-lab/compose.yml \
  --profile bootstrap run --rm --no-deps sonar-init
```

Expected final message: **`Provisioning complete; recreate Jenkins to load secret files`**.
The bootstrap preserves existing valid projects/tokens on rerun; do not manually
create seven tokens or delete SonarQube volumes. Its project keys are
`buy01-product-service`, `buy01-user-service`, `buy01-media-service`,
`buy01-order-service`, `buy01-gateway`, `buy01-discovery`, `buy01-frontend`.

## 5. Start Jenkins and verify its configuration

Before starting Jenkins, complete [Nexus startup](#1-start-nexus),
[repository provisioning](#2-set-up-maven-repositories), and
[Docker registry trust](#trust-the-docker-registry-on-the-host). These steps
create the `nexus-ci` password file and the Docker connector that Jenkins uses.

Copy the Nexus public CA and Java truststore into the Jenkins secrets directory
and point `first-pipeline` at the same repository you cloned. Change the GitHub
owner and repository below if you cloned a different fork.

```bash
export NEXUS_TLS_DIR="$PWD/.local/nexus-tls"
install -m 0600 "$NEXUS_TLS_DIR/ca.crt" jenkins-lab/jenkins-secrets/nexus-ca.crt
install -m 0600 "$NEXUS_TLS_DIR/java-cacerts" jenkins-lab/jenkins-secrets/nexus-java-cacerts
(umask 077; printf '%s\n' anass-asbai/nexus > jenkins-lab/jenkins-secrets/github-release-repository)
test -s jenkins-lab/jenkins-secrets/NEXUS_CI_PASSWORD && \
  NEXUS_CI_NETWORK=true bash scripts/run-jenkins-host.sh
```

If the password file check fails, finish Nexus provisioning before starting Jenkins.

The launcher creates/reuses the Jenkins home and network, detects your Unix Docker
socket and host IPv4 address, and starts Jenkins without privileged DinD. Its
private host settings are saved in `.local/jenkins-host.env`. This Linux setup uses
one local Docker daemon; run trusted team builds only. If automatic address
selection is wrong, rerun with `JENKINS_TEST_HOST=<reachable-host-ip>`.
Jenkins uses `https://nexus.buy02.test:8443` for Maven and `nexus.buy02.test:5443`
for Docker with the `nexus-ci` credentials from provisioning.
Compose may report the running SonarQube and PostgreSQL containers as orphans
because Jenkins uses a separate Compose file in the same project. Keep those
containers running for the quality gates.

Open **http://localhost:8085**, username **`admin`**, with the password from step 2.
Check that these jobs exist:

| Job | Purpose |
| --- | --- |
| `first-pipeline` | Test/scan/build remote main and deploy staging |
| `pull-request-checks` | Build/test a selected team PR before merging; no deployment stage |

Verify the actual loaded Sonar credentials and permissions:

```bash
docker cp Jenkinsfile jenkins:/tmp/Buy02.Jenkinsfile
docker exec -i -e JENKINSFILE_TO_VALIDATE=/tmp/Buy02.Jenkinsfile \
  jenkins node < jenkins-lab/sonar-init/verify-jenkins.js
```

Expect **`Jenkinsfile successfully validated`**, seven **`PASS`** lines and
**`SAFE_ZONE_VERIFY_PASSED`**. JCasC configuration files alone do not establish that
Jenkins loaded the credentials. After changing secret files, wait for active builds
to finish and rerun the launcher so Jenkins reloads its startup credentials.

## 6. Build and deploy the application

Open **first-pipeline → Build Now → Console Output**. It checks out remote **main**
from the GitHub repository configured in step 5. Confirm the console shows the
commit you intend to test.

The run builds and tests the backend and frontend, checks seven SonarQube Quality
Gates, publishes six Maven JAR/POM pairs and seven Docker images to Nexus, then
deploys staging. A failing test or quality gate stops publishing. Scheduled runs
skip publishing and deployment.

When it finishes, check that **Deploy** succeeded, then open
**https://localhost:4300**. The first visit may require
accepting the local certificate. Confirm catalog requests actually work; container
health alone does not verify API access.

Register a **Merchant** account to add products with images, or a **Client** account
to browse and place Pay on Delivery orders. Use the profile page to update account
details and view analytics.

```bash
docker ps --filter name=buy02-staging
curl -kfsS https://localhost:4300/api/products/search
```

The app uses separate `buy02-staging-*` containers and database volumes. Its gateway
is loopback 8445, Kafka loopback 19092 and MongoDB loopback 37017/37019/37020/37021.
The frontend proxies `/api/**` to the gateway; services communicate through Eureka
and Kafka. Certificates and Mongo initialization scripts are copied into dedicated
named volumes so paths inside Jenkins are not mistaken for host filesystem paths.

To test publishing on code changes, also set up the [GitHub push trigger](#5-verify-jenkins-publishing).

## 7. Stop, restart and update

Stop or resume the already deployed app without changing its images or data:

```bash
docker ps -aq --filter label=com.docker.compose.project=buy02-staging | xargs -r docker stop
docker ps -aq --filter label=com.docker.compose.project=buy02-staging | xargs -r docker start
```

Starting containers may take time for Eureka registration and gateway routes to
recover. Check health and the real catalog again. To deploy a reviewed code update:

1. Merge its PR with green required checks and teammate approval.
2. `git pull --ff-only` on main in the host checkout to update mounted Jenkins config.
3. After active builds finish, rerun `NEXUS_CI_NETWORK=true bash scripts/run-jenkins-host.sh`
   if configuration or secrets changed, then **first-pipeline → Build Now**.

Keep secret files and Docker volumes between restarts. Changing a password in an
environment file does not change the user already initialized in Mongo/PostgreSQL.
Do not use volume deletion or `docker compose down -v` as ordinary restart commands.

## Development workflow and code quality

For a new team PR, open **pull-request-checks → Build with Parameters**, enter its
GitHub number as `PR_NUMBER`, and run it. Include that build link in the PR manually.
The controller-owned validator accepts same-repository PRs into main from trusted
team members, pins the exact head and merges current main for the build/tests.
Fork/untrusted author builds are rejected by this Docker lab. GitHub Actions
additionally runs unit, integration and browser E2E tests, builds, and isolated
whole-code Sonar scans. Main requires one approval, an up-to-date branch and green
**Tests and SonarQube gates** from GitHub Actions. Current configuration is recorded
in [.ci/main-ruleset.json](.ci/main-ruleset.json).

Jenkins retains main analysis history in the local SonarQube server. GitHub Actions
creates a disposable SonarQube server per run, so PR scans do not overwrite main.
Inspect its summary and `quality-<run>-<attempt>` artifact for results, coverage and
failure screenshots. The gate enforces at least 80% coverage, zero bugs/vulnerabilities/
code smells, zero new issues, limited new duplication and reviewed security hotspots.
Frontend additionally enforces 80% in statements, branches, functions and lines.

SonarQube improvements:

| Feedback | Improvement |
| --- | --- |
| `java:S1612` in order tests | Replaced a trivial lambda with `StatusChange::status` |
| `java:S2143` in analytics | Used `java.time`/UTC Instant date boundaries instead of legacy Date |
| `Web:S6821` on an Angular input named role | Renamed that input to `audience` |
| `Web:S6845` on non-interactive containers | Removed inappropriate tabindex attributes |
| `java:S1192` repeated Mongo expressions | Introduced shared operator/field constants |
| `java:S8924` Mockito test imports | Used the required static-import style without weakening assertions |

## Optional local development and automated tests

To build outside Jenkins, also install **Java 21 and Node.js 24.20.0/npm** on the
host. Maven wrappers download Maven; you do not need a separate Maven install.

```bash
java -version
node --version
npm --version
bash scripts/run-local.sh
```

This builds a separate local stack at **https://localhost:4200**. Its generated
configuration/certificates live under `.local/`. Set the three CLOUDINARY_* values
in `.local/app.env` and rerun the script for local uploads. This is a different
configuration and database from staging. The script generates secrets only if its
file is absent. This path supports development and the automated local E2E fixtures.

Backend unit/integration tests (Docker must be running for disposable MongoDB):

```bash
for service in product-service user-service media-service order-service gateway discovery; do
  (cd "$service" && bash ./mvnw -B clean verify) || exit 1
done
```

Frontend coverage, build and browser suite:

```bash
cd frontend
npm ci
npm run test:coverage
npm run build
npx puppeteer browsers install chrome
export PUPPETEER_EXECUTABLE_PATH="$(node --input-type=module -e 'import puppeteer from "puppeteer"; console.log(await puppeteer.executablePath())')"
cd ..
bash scripts/run-local.sh --skip-build
(cd frontend && npm run test:e2e)
```

The browser suite is fixed to the isolated **buy02-local** stack on 4200 and refuses
fixture writes to other Compose projects. Its eight scenarios cover search/sliders,
checkout, mixed sellers, cancellation, analytics/mobile dates, archive, API errors
and profile picker/save persistence. It creates random accounts/product fixtures
and removes its own records; product fixtures bypass Cloudinary. For real image
uploads, configure Cloudinary and use the seller product form. Failures save screenshots under ignored
`frontend/e2e/artifacts/`. CI sets `E2E_NO_SANDBOX=1` for its disposable runner;
use that option locally only if Chrome's sandbox cannot run in your environment.

Configuration/helper checks:

```bash
python3 -m unittest discover -s jenkins-lab/sonar-init -p 'test_*.py'
python3 -m unittest discover -s .ci -p 'test_*.py'
bash -n scripts/run-local.sh scripts/run-jenkins-host.sh jenkins-lab/docker-entrypoint.sh
```

## API and security reference

Browser requests use `/api` through Nginx and the gateway. Public catalog reads need
no login; protected requests use the JWT from login. Mutations also require the
CSRF cookie and `X-XSRF-TOKEN` obtained from `GET /api/csrf`; Angular handles both.
The gateway strips caller-supplied X-User-* headers and forwards verified identity.
Backend services enforce roles and ownership; only the gateway is the public API.
Authentication endpoints are necessarily available before login.

| Endpoint group | Main operations |
| --- | --- |
| `/api/auth/register`, `/api/auth/login` | Account creation/login |
| `/api/me` | GET/PUT own profile; seller avatar uses owned media |
| `/api/products/search` | GET keywords/category/minPrice/maxPrice/inStock/sort/page/size |
| `/api/products` | Seller create/edit/delete; own-product checks |
| `/api/media/images` | Seller image upload, maximum 2 MB; owned deletion |
| `/api/cart` | Client read/clear; `/items` add and `/items/{id}` update/remove |
| `/api/cart/review`, `/api/cart/checkout` | Review and confirm with delivery address and Idempotency-Key |
| `/api/orders/my`, `/api/orders/seller` | Paginated role-scoped lists with status/from/to/q filters |
| `/api/orders/{id}` | Owned details; `/cancel`, `/reorder`, `/status`, `/archive` actions |
| `/api/orders/analytics/me`, `/api/orders/analytics/seller` | Date-filtered customer/seller reports |

Finished-order removal is a personal archive, preserving snapshots and analytics.
Reorder adds available products to the cart for review; it does not silently place
a new order. Only delivered seller lines count in analytics. Date ranges include
both placement-day endpoints in UTC; seller reports never include another seller's
items. A mixed order stays In progress until its parts finish. All delivered becomes
Delivered; all cancelled becomes Cancelled; a terminal mixture becomes Completed.

Application errors follow `{ "code": "VALIDATION_FAILED", "message": "Invalid input data", "details": { "field": "Reason" } }`.
`details` is an object, including `{}` when no field detail applies. Typical statuses
are 400 validation, 401 authentication, 403 permissions/CSRF, 404 missing resource,
409 conflict, 502 provider failure and 503 unavailable dependency. Unexpected 500s
hide implementation details. Error responses exclude credentials, rejected secrets
and stack traces. Angular renders field details inline and safe general messages.

## Troubleshooting

| Symptom | Check/action |
| --- | --- |
| Docker permission denied | Fix your user's daemon/socket access; rerun `docker info` |
| SonarQube exits or stays unhealthy | Host limits, free memory/disk, then `docker compose --env-file jenkins-lab/.env -p jenkins-lab -f jenkins-lab/compose.yml logs --tail=80 sonarqube sonar-db`; redact secrets before sharing |
| Missing Sonar credentials/server in Jenkins | Run bootstrap, then recreate Jenkins with the launcher and run the verifier |
| Jenkins Docker/Testcontainers cannot connect | Check `.local/jenkins-host.env`; use a reachable host IP; rerun the launcher |
| Upload fails | Configure real Cloudinary values in the correct staging/local file, reload Jenkins secrets and redeploy for staging |
| Gateway fails to read PKCS12 | Keystore password must match SERVER_SSL_KEY_STORE_PASSWORD; preserve or regenerate a matching pair |
| App health green but API temporarily fails | Allow Eureka/gateway registration caches to refresh; check real catalog and authenticated order requests |
| Mongo/PostgreSQL authentication fails after editing passwords | Restore initialized credentials; changing env files does not migrate existing DB users |
| UI still shows old branding or behavior | Confirm reviewed main was deployed by Jenkins, then refresh the browser |
| GitHub check queued | It has not started a runner; inspect job steps before assuming a code failure |

Legacy `jenkins-lab/compose.yml` also supports the original privileged DinD lab;
`sonar-lab/compose.yml` is a compatibility include. The primary steps above use the
host-daemon controller file explicitly. Preserve legacy named volumes when updating
an existing installation; a new PC should follow the fresh setup without importing
other people's passwords or using reset/delete-volume commands.

## Nexus setup and publishing

Run these commands from the repository root. For first-time Jenkins setup, finish
the Nexus startup, repository provisioning and Docker trust below, then return to
[step 5](#5-start-jenkins-and-verify-its-configuration). The manual publishing
examples can be run separately to collect audit evidence.

### 1. Start Nexus

Create local TLS certificates once, then start Nexus and its registry proxy.
Reuse the same Compose project and data volume if Nexus is already installed.

```bash
test -d .local/nexus-tls || bash scripts/nexus/create_registry_tls.sh
export NEXUS_TLS_DIR="$PWD/.local/nexus-tls"
docker compose -p nexus -f nexus/docker-compose.yml -f nexus/compose.registry.yml \
  up -d --wait --wait-timeout 900
curl -fsS http://127.0.0.1:8081/service/rest/v1/status/writable
docker compose -p nexus -f nexus/docker-compose.yml exec -T nexus id
```

Nexus should be writable and run as the non-root user with UID `200`. The
`buy02-nexus-data` volume retains repositories and artifacts between restarts.

### 2. Set up Maven repositories

Use one `nexus-ci` account for all Maven and Docker CI/CD operations. Keep
administrator credentials limited to setup, outside CI. The existing setup
command creates `nexus-ci` when missing and preserves its password on reruns.

On a fresh instance, read the temporary `admin` password in your private terminal.

```bash
docker compose -p nexus -f nexus/docker-compose.yml exec -T nexus cat /nexus-data/admin.password
```

Sign in at [Nexus](http://127.0.0.1:8081) as `admin`, set a new password, disable
anonymous access and accept the Sonatype EULA. Then use the **new** password at
the hidden prompt to configure both Maven and Docker. Provisioning saves the
generated `nexus-ci` password in `jenkins-lab/jenkins-secrets/NEXUS_CI_PASSWORD`.

```bash
export NEXUS_URL=http://127.0.0.1:8081
bash -c '
  set -e
  export NEXUS_ADMIN_USERNAME=admin
  IFS= read -r -s -p "Nexus administrator password: " NEXUS_ADMIN_PASSWORD
  printf "\n"
  [ -n "$NEXUS_ADMIN_PASSWORD" ] || exit 1
  export NEXUS_ADMIN_PASSWORD
  python3 scripts/nexus/manage.py provision --apply
  python3 scripts/nexus/registry.py --verify
'
```

| Repository | Use |
| --- | --- |
| `maven-releases` | Hosted release JARs |
| `maven-snapshots` | Hosted snapshot JARs |
| `maven-central` | Proxy and cache for Maven Central |
| `maven-public` | Group endpoint for dependency and plugin resolution |
| `docker-hosted` | Hosted Docker images |

### Trust the Docker registry on the host

Add `127.0.0.1 nexus.buy02.test` to the Docker host's `/etc/hosts` with `sudoedit`.
Jenkins uses the same name through the Compose network. Install the public CA
into the active Docker daemon's certificate directory. [Docker certificate documentation](https://docs.docker.com/engine/security/certificates/)

For standard Linux Docker Engine, run the following command.

```bash
sudo install -D -m 0644 "$NEXUS_TLS_DIR/ca.crt" \
  /etc/docker/certs.d/nexus.buy02.test:5443/ca.crt
```

For rootless Docker Engine, use the rootless daemon's configuration directory.

```bash
install -D -m 0644 "$NEXUS_TLS_DIR/ca.crt" \
  "${XDG_CONFIG_HOME:-$HOME/.config}/docker/certs.d/nexus.buy02.test:5443/ca.crt"
```

For Docker CLI use from the host, also trust the public CA in your Linux system
CA store. On Debian or Ubuntu use these commands. On other distributions, use
the system CA installation command for your distribution.

```bash
sudo install -m 0644 "$NEXUS_TLS_DIR/ca.crt" /usr/local/share/ca-certificates/buy02-nexus.crt
sudo update-ca-certificates
curl --cacert "$NEXUS_TLS_DIR/ca.crt" -i https://nexus.buy02.test:5443/v2/
```

Expect `HTTP 401` and a `WWW-Authenticate: Bearer` header. Return to
[step 5](#5-start-jenkins-and-verify-its-configuration) to start Jenkins.

### 3. Publish, retrieve and verify Maven artifacts

On eligible main builds, Jenkins runs Maven's `deploy-file` goal after the
SonarQube Quality Gates.
`manage.py publish` builds and tests the services using
`nexus/maven/settings.xml`. Use an empty local Maven cache to demonstrate
dependency downloads through `maven-public`.

```bash
export NEXUS_URL=http://127.0.0.1:8081
export NEXUS_CI_USERNAME=nexus-ci
export NEXUS_CI_PASSWORD="$(cat jenkins-lab/jenkins-secrets/NEXUS_CI_PASSWORD)"
(
  set -ea
  source jenkins-lab/jenkins-secrets/buy01-env
  set +a
  python3 scripts/nexus/manage.py publish product-service
)
NEXUS_MAVEN_CACHE="$(mktemp -d)" \
  python3 scripts/nexus/manage.py resolve product-service --version 0.0.1-SNAPSHOT
```

Publishing verifies the JAR and POM SHA-256 checksums. Run the cache check with
both the `nexus-ci` variables above and the admin password to verify the stored
asset in `maven-central`.

```bash
bash -c '
  set -e
  export NEXUS_ADMIN_USERNAME=admin
  IFS= read -r -s -p "Nexus administrator password: " NEXUS_ADMIN_PASSWORD
  printf "\n"
  [ -n "$NEXUS_ADMIN_PASSWORD" ] || exit 1
  export NEXUS_ADMIN_PASSWORD
  python3 scripts/nexus/manage.py cache
'
```

To demonstrate version retrieval, use a separate test checkout
and two unused versions. Leave Discovery's Jenkins release version available
for the CI demo. Replace the example versions below if they already exist.

```bash
python3 scripts/nexus/manage.py set-version discovery 0.1.2
python3 scripts/nexus/manage.py publish discovery
python3 scripts/nexus/manage.py set-version discovery 0.1.3
python3 scripts/nexus/manage.py publish discovery
export NEXUS_MAVEN_CACHE="$(mktemp -d)"
python3 scripts/nexus/manage.py resolve discovery --version 0.1.2
python3 scripts/nexus/manage.py resolve discovery --version 0.1.3
unset NEXUS_MAVEN_CACHE
```

### 4. Publish and retrieve Docker images

After provisioning and configuring Docker trust, use `nexus-ci` to build and
test the six Maven JARs, then push and pull the Docker images. Run these commands
from your main checkout and use a unique tag for each run.

```bash
export NEXUS_TLS_DIR="$PWD/.local/nexus-tls"
export NEXUS_URL=http://127.0.0.1:8081
export NEXUS_CI_USERNAME=nexus-ci
export NEXUS_CI_PASSWORD="$(cat jenkins-lab/jenkins-secrets/NEXUS_CI_PASSWORD)"
export NEXUS_DOCKER_REGISTRY=nexus.buy02.test:5443
export NEXUS_CA_BUNDLE="$NEXUS_TLS_DIR/ca.crt"
(
  set -ea
  source jenkins-lab/jenkins-secrets/buy01-env
  set +a
  python3 scripts/nexus/manage.py build all
)
release_tag="audit-$(git rev-parse --short=12 HEAD)-$(date +%s)"
manifest="reports/nexus/$release_tag.json"
python3 scripts/nexus/images.py build --source-tag "$release_tag"
python3 scripts/nexus/images.py publish --source-tag "$release_tag" --tag "$release_tag" \
  --manifest "$manifest"
python3 scripts/nexus/images.py pull --manifest "$manifest"
```

The manifest records the Git commit and image digests. To retrieve a previous
release, pass its saved manifest to the same `pull` command.

### 5. Verify Jenkins publishing

After your first successful **Build Now** run, configure a webhook to test
automatic publishing. Under **Settings → Webhooks → Add webhook** in the GitHub
repository configured in step 5, set the payload URL to your Jenkins HTTPS address
plus `/github-webhook/`, choose `application/json`, and select push events. Use an
HTTPS endpoint that GitHub can reach and that forwards the webhook path to Jenkins
on port 8085. Jenkins already enables the GitHub push trigger for `first-pipeline`.
[GitHub webhook setup](https://docs.github.com/en/webhooks/using-webhooks/creating-webhooks) · [Jenkins GitHub plugin](https://plugins.jenkins.io/github/)

After a normal push or merge to `main`, check GitHub's **Recent Deliveries** for
a successful delivery and Jenkins for a new build of that commit. Verify the
tests, quality gates, Maven and Docker publishing stages, archived image digest
manifest and staging deployment. Save the relevant console output for the audit.

### 6. View the audit evidence

The [completion report](docs/NEXUS_COMPLETION_REPORT.md#jenkins-build-12-and-rollback-build-13)
documents the successful Jenkins build #12, its seven SonarQube Quality Gates,
and the controlled build #13 that recovered release #12. The
[Maven runbook](docs/NEXUS_MAVEN_RUNBOOK.md#repository-layout-and-access)
and [Docker CI runbook](docs/NEXUS_DOCKER_CI_RUNBOOK.md#4-build-publish-and-verify-images)
show the live Nexus inventories and commands for publishing, inspecting,
and retrieving releases.
