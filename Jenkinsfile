def backendServices = ['discovery', 'gateway', 'user-service', 'product-service', 'media-service', 'order-service']
def services = backendServices + ['frontend']

pipeline {
    agent any

    options {
        disableConcurrentBuilds()
    }

    triggers {
        githubPush()
        cron('H H(1-4) * * *')
    }

    environment {
        BRANCH_NAME = "${env.GIT_BRANCH ? env.GIT_BRANCH.replace('origin/', '') : 'main'}"
        BACKEND_SERVICES = "${backendServices.join(' ')}"
        APP_SERVICES = "${services.join(' ')}"
        MAVEN_SETTINGS = "${env.WORKSPACE}/nexus/maven/settings.xml"
        NEXUS_URL = credentials('nexus-url')
        NEXUS_READER = credentials('nexus-maven-reader')
        NEXUS_READ_USERNAME = "${NEXUS_READER_USR}"
        NEXUS_READ_PASSWORD = "${NEXUS_READER_PSW}"
        NEXUS_JAVA_TRUSTSTORE = credentials('nexus-java-truststore')
        JAVA_TOOL_OPTIONS = "-Djavax.net.ssl.trustStore=\"${NEXUS_JAVA_TRUSTSTORE}\" -Djavax.net.ssl.trustStorePassword=changeit"
    }

    stages {
        stage('Docker Check') {
            steps {
                sh 'docker version'
            }
        }

        // ========================================
        // 2. Backend Tests
        // ========================================
        stage('Product Service Tests') {
            steps {
                dir('product-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B clean test'
                }
            }
        }

        stage('User Service Tests') {
            steps {
                dir('user-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B clean test'
                }
            }
        }

        stage('Media Service Tests') {
            steps {
                dir('media-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B clean test'
                }
            }
        }

        stage('Order Service Tests') {
            steps {
                dir('order-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B clean test'
                }
            }
        }

        stage('Gateway Tests') {
            steps {
                withCredentials([
                    file(
                        credentialsId: 'buy01-env',
                        variable: 'ENV_FILE'
                    )
                ]) {
                    dir('gateway') {
                        sh '''
                            set +x
                            set -a
                            . "$ENV_FILE"
                            set +a
                            bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B clean test
                        '''
                    }
                }
            }
        }

        stage('Discovery Tests') {
            steps {
                dir('discovery') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B clean test'
                }
            }
        }

        stage('Frontend Tests') {
            steps {
                dir('frontend') {
                    sh 'npm ci'
                    sh 'CI=true npm run test:coverage'
                }
            }
        }

        // ========================================
        // 3. Package Backend + JaCoCo XML report
        // ========================================
        // Tests already ran. No clean here: preserve target/jacoco.exec.
        stage('Package Backend') {
            steps {
                dir('product-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B verify -DskipTests'
                }
                dir('user-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B verify -DskipTests'
                }
                dir('media-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B verify -DskipTests'
                }
                dir('order-service') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B verify -DskipTests'
                }
                withCredentials([file(credentialsId: 'buy01-env', variable: 'ENV_FILE')]) {
                    dir('gateway') {
                        sh '''
                            set +x
                            set -a
                            . "$ENV_FILE"
                            set +a
                            bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B verify -DskipTests
                        '''
                    }
                }
                dir('discovery') {
                    sh 'bash ./mvnw -s "$WORKSPACE/nexus/maven/settings.xml" -B verify -DskipTests'
                }
            }
        }

        // ========================================
        // 4. Check Backend Artifacts
        // ========================================
        stage('Check Backend Artifacts') {
            steps {
                sh 'python3 scripts/nexus/images.py check-jars'
            }
        }

        // ========================================
        // 5. Frontend CI
        // ========================================
        stage('Package Frontend') {
            steps {
                dir('frontend') {
                    sh 'npm run build'
                    sh 'ls -la dist/frontend/browser'
                }
            }
        }

        stage('SonarQube') {
            steps {
                script {
                    if (env.BRANCH_NAME != 'main') {
                        error('Community Build analysis is restricted to main')
                    }

                    for (service in services) {
                        def name = service.replace('-service', '')
                        def credential = "sonar-${name}-token"
                        def projectKey = env.getProperty("SONAR_${name.toUpperCase()}_PROJECT_KEY")
                        if (!projectKey?.trim()) {
                            error("Missing SonarQube project key for ${service}; run sonar-init and restart Jenkins")
                        }

                        dir(service) {
                            withSonarQubeEnv(installationName: 'SonarQube', credentialsId: credential) {
                                withCredentials([string(credentialsId: credential, variable: 'SONAR_TOKEN')]) {
                                    withEnv(["SONAR_PROJECT_KEY=${projectKey}"]) {
                                        if (service == 'frontend') {
                                            sh 'sonar-scanner -Dsonar.projectKey="$SONAR_PROJECT_KEY"'
                                        } else {
                                            sh '''
                                                bash ./mvnw -s "$MAVEN_SETTINGS" -B \\
                                                    org.sonarsource.scanner.maven:sonar-maven-plugin:5.8.0.7211:sonar \\
                                                    -Dsonar.projectKey="$SONAR_PROJECT_KEY" \\
                                                    -Dsonar.coverage.jacoco.xmlReportPaths=target/site/jacoco/jacoco.xml
                                            '''
                                        }
                                    }
                                }
                            }
                            timeout(time: 10, unit: 'MINUTES') {
                                def gate = waitForQualityGate(credentialsId: credential, abortPipeline: true)
                                if (gate.status != 'OK') {
                                    error("SonarQube quality gate failed for ${service}: ${gate.status}")
                                }
                            }
                        }
                    }
                }
            }
        }

        stage('Publish Maven Artifacts to Nexus') {
            when {
                expression {
                    env.BRANCH_NAME == 'main' && !env.CHANGE_ID &&
                        !currentBuild.getBuildCauses('hudson.triggers.TimerTrigger$TimerTriggerCause')
                }
            }
            steps {
                withCredentials([
                    usernamePassword(credentialsId: 'nexus-maven-publisher', usernameVariable: 'NEXUS_PUBLISH_USERNAME', passwordVariable: 'NEXUS_PUBLISH_PASSWORD')
                ]) {
                    sh(script: '''
                        set +x
                        set -eu
                        publish_plan=$(python3 - <<'PY'
                        from pathlib import Path
                        from xml.etree import ElementTree as ET

                        ns = {'m': 'http://maven.apache.org/POM/4.0.0'}
                        services = ('discovery', 'gateway', 'user-service', 'product-service',
                                    'media-service', 'order-service')
                        for service in services:
                            pom = Path(service) / 'pom.xml'
                            project = ET.parse(pom).getroot()
                            group, artifact, version = (
                                project.findtext('m:' + key, default='', namespaces=ns).strip()
                                for key in ('groupId', 'artifactId', 'version')
                            )
                            if not all((group, artifact, version)):
                                raise SystemExit(f'Missing Maven coordinates: {pom}')
                            jar = Path(service) / 'target' / f'{artifact}-{version}.jar'
                            if not jar.is_file() or jar.stat().st_size == 0:
                                raise SystemExit(f'Missing or empty packaged JAR: {jar}')
                            snapshot = version.endswith('-SNAPSHOT')
                            repository = 'maven-snapshots' if snapshot else 'maven-releases'
                            server = 'nexus-snapshots' if snapshot else 'nexus-releases'
                            print(service, group, artifact, version, repository, server)
                        PY
                        )
                        export NEXUS_URL="${NEXUS_URL%/}"
                        while read -r service group artifact version repository server; do
                            jar="$WORKSPACE/$service/target/$artifact-$version.jar"
                            pom="$WORKSPACE/$service/pom.xml"
                            (
                                cd "$service"
                                bash ./mvnw -s "$MAVEN_SETTINGS" -B -ntp \\
                                    org.apache.maven.plugins:maven-deploy-plugin:3.1.4:deploy-file \\
                                    -DrepositoryId="$server" -Durl="$NEXUS_URL/repository/$repository/" \\
                                    -DgroupId="$group" -DartifactId="$artifact" -Dversion="$version" \\
                                    -Dpackaging=jar -Dfile="$jar" -DpomFile="$pom" -DgeneratePom=false
                            )
                        done <<PLAN
                        $publish_plan
                        PLAN
                    '''.stripIndent(24))
                }
            }
        }

        stage('Build Images') {
            steps {
                sh '''
                    set -eu
                    for service in $APP_SERVICES; do
                        docker build --load -t "$service:$BUILD_NUMBER" "$service"
                    done
                '''
            }
        }

        stage('Release') {
            when {
                expression {
                    env.BRANCH_NAME == 'main' && !env.CHANGE_ID &&
                        !currentBuild.getBuildCauses('hudson.triggers.TimerTrigger$TimerTriggerCause')
                }
            }

            stages {
                stage('Publish Images') {
                    steps {
                        withCredentials([
                            string(credentialsId: 'nexus-docker-registry', variable: 'NEXUS_DOCKER_REGISTRY'),
                            usernamePassword(credentialsId: 'nexus-docker-publisher', usernameVariable: 'NEXUS_DOCKER_PUBLISH_USERNAME', passwordVariable: 'NEXUS_DOCKER_PUBLISH_PASSWORD')
                        ]) {
                            sh '''
                                set +x
                                set -eu
                                DOCKER_CONFIG=$(mktemp -d)
                                export DOCKER_CONFIG
                                trap 'rm -rf "$DOCKER_CONFIG"' EXIT
                                printf '%s\\n' "$NEXUS_DOCKER_PUBLISH_PASSWORD" |
                                    docker login --username "$NEXUS_DOCKER_PUBLISH_USERNAME" --password-stdin "$NEXUS_DOCKER_REGISTRY"

                                commit=$(git rev-parse --short=12 HEAD)
                                mkdir -p reports/nexus
                                for service in $APP_SERVICES; do
                                    repository="$NEXUS_DOCKER_REGISTRY/buy02/$service"
                                    image="$repository:g$commit-b$BUILD_NUMBER"
                                    docker tag "$service:$BUILD_NUMBER" "$image"
                                    output=$(docker push "$image")
                                    digest=$(printf '%s\\n' "$output" | awk '/digest: sha256:/ {print $3}')
                                    if [ -z "$digest" ]; then
                                        echo "Missing registry digest for $image" >&2
                                        exit 1
                                    fi
                                    echo "Published $image@$digest" >&2
                                    printf '%s %s@%s\\n' "$service" "$repository" "$digest"
                                done > "reports/nexus/release-$BUILD_NUMBER.images"
                            '''
                        }
                    }
                }

                stage('Prepare Deployment Files') {
                    steps {
                        withCredentials([
                            file(credentialsId: 'gateway-p12', variable: 'P12_FILE'),
                            file(credentialsId: 'gateway-crt', variable: 'CRT_FILE'),
                            file(credentialsId: 'gateway-key', variable: 'KEY_FILE')
                        ]) {
                            sh '''
                                set +x
                                cert_dir="/var/jenkins_home/deploy-secrets/${DEPLOY_PROJECT:-buy01}/certs"
                                mkdir -p "$cert_dir"
                                install -m 600 "$P12_FILE" "$cert_dir/gateway-keystore.p12"
                                install -m 644 "$CRT_FILE" "$cert_dir/gateway-keystore.crt"
                                install -m 600 "$KEY_FILE" "$cert_dir/gateway-keystore.key"

                                if [ -n "${DEPLOY_CERT_VOLUME:-}" ]; then
                                    docker volume create "$DEPLOY_CERT_VOLUME" > /dev/null
                                    tar -C "$cert_dir" -cf - gateway-keystore.p12 gateway-keystore.crt gateway-keystore.key |
                                        docker run --rm -i --network none --entrypoint tar \\
                                            -v "$DEPLOY_CERT_VOLUME:/certs" nginx:alpine --no-same-owner -xf - -C /certs
                                fi
                                if [ -n "${DEPLOY_MONGO_INIT_VOLUME:-}" ]; then
                                    docker volume create "$DEPLOY_MONGO_INIT_VOLUME" > /dev/null
                                    tar -C docker/mongo -cf - init-mongo.js |
                                        docker run --rm -i --network none --entrypoint tar \\
                                            -v "$DEPLOY_MONGO_INIT_VOLUME:/init" nginx:alpine --no-same-owner -xf - -C /init
                                fi
                            '''
                        }
                    }
                }

                stage('Deploy') {
                    steps {
                        withCredentials([
                            file(credentialsId: 'buy01-env', variable: 'ENV_FILE'),
                            string(credentialsId: 'nexus-docker-registry', variable: 'NEXUS_DOCKER_REGISTRY'),
                            usernamePassword(credentialsId: 'nexus-docker-reader', usernameVariable: 'NEXUS_DOCKER_READ_USERNAME', passwordVariable: 'NEXUS_DOCKER_READ_PASSWORD')
                        ]) {
                            sh '''
                                set +x
                                project="${DEPLOY_PROJECT:-buy01}"
                                state="/var/jenkins_home/deploy-secrets/$project"
                                manifest="reports/nexus/release-$BUILD_NUMBER.images"
                                set -eu
                                DOCKER_CONFIG=$(mktemp -d)
                                export DOCKER_CONFIG
                                trap 'rm -rf "$DOCKER_CONFIG"' EXIT

                                node jenkins-lab/check-deploy-env.mjs "$ENV_FILE"
                                printf '%s\\n' "$NEXUS_DOCKER_READ_PASSWORD" |
                                    docker login --username "$NEXUS_DOCKER_READ_USERNAME" --password-stdin "$NEXUS_DOCKER_REGISTRY"

                                pull_images() {
                                    test -r "$2" && test -s "$2" || { echo "Missing, empty or unreadable release manifest: $2" >&2; return 1; }
                                    while read -r service image; do
                                        docker pull "$image" || { echo "Failed to pull $image" >&2; return 1; }
                                        docker tag "$image" "$service:$1" || { echo "Failed to tag $service:$1" >&2; return 1; }
                                    done < "$2"
                                }

                                deploy() {
                                    APP_IMAGE_TAG="$1" docker compose -p "$project" --env-file "$ENV_FILE" \\
                                        up -d --pull never --wait --wait-timeout 300
                                }

                                pull_images "$BUILD_NUMBER" "$manifest" || { echo 'Image preparation failed; deployment aborted.' >&2; exit 1; }
                                if deploy "$BUILD_NUMBER"; then
                                    mkdir -p "$state/releases"
                                    cp "$manifest" "$state/releases/"
                                    printf '%s\\n' "$BUILD_NUMBER" > "$state/last-successful-release.tmp"
                                    mv "$state/last-successful-release.tmp" "$state/last-successful-release"
                                    exit 0
                                fi

                                echo "Deployment failed for build $BUILD_NUMBER"
                                if [ ! -r "$state/last-successful-release" ]; then
                                    echo 'Rollback unavailable because no healthy release is recorded.'
                                    exit 1
                                fi
                                previous=$(cat "$state/last-successful-release")
                                case "$previous" in
                                    ''|0*|*[!0-9]*) echo 'Invalid rollback release number.'; exit 1 ;;
                                esac

                                previous_manifest="$state/releases/release-$previous.images"
                                if [ -f "$previous_manifest" ]; then
                                    pull_images "$previous" "$previous_manifest" || { echo 'Rollback image preparation failed.' >&2; exit 1; }
                                elif [ -f "$state/releases/release-$previous.json" ]; then
                                    node -e '
                                        const { images } = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
                                        for (const { service, repository, digest } of images) {
                                            console.log(service, repository + "@" + digest);
                                        }
                                    ' "$state/releases/release-$previous.json" > "$DOCKER_CONFIG/previous.images"
                                    pull_images "$previous" "$DOCKER_CONFIG/previous.images" || { echo 'Rollback image preparation failed.' >&2; exit 1; }
                                else
                                    echo "Rollback manifest missing for build $previous: $previous_manifest (or legacy .json)" >&2
                                    exit 1
                                fi
                                if ! deploy "$previous"; then
                                    echo "Rollback to build $previous failed to restore healthy services." >&2
                                    exit 1
                                fi
                                echo "Rolled back to build $previous"
                                exit 1
                            '''
                        }
                    }
                }
            }
        }
    }

    post {
        always {
            script {
                if (env.WORKSPACE) {
                    archiveArtifacts artifacts: '**/target/site/jacoco/**, frontend/coverage/frontend/**, reports/nexus/release-*.images',
                        allowEmptyArchive: true
                    junit testResults: '**/target/surefire-reports/*.xml', allowEmptyResults: true
                }
            }
        }
        cleanup {
            script {
                if (env.CI_NOTIFY_EMAIL?.trim() && (currentBuild.currentResult in ['SUCCESS', 'FAILURE'])) {
                    try {
                        mail to: env.CI_NOTIFY_EMAIL, subject: "Jenkins build #${env.BUILD_NUMBER} ${currentBuild.currentResult}",
                            body: "See ${env.BUILD_URL} for details."
                    } catch (Exception ignored) {
                        echo 'Email notification could not be delivered.'
                    }
                }
            }
        }
    }
}
