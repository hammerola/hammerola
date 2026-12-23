// Jenkins-аналог release-images.yml: по git-тегу релиза собирает образ хаба
// из корневого Dockerfile и образ KiCad-сайдкара из kicadsvc/, параллельно и
// независимо, как jobs hub и kicad в workflow. Каждый пушится в ghcr.io как
// :<тег релиза> и :latest только после своей проверки: хаб — ci/smoke.py,
// сайдкар — экспорт демо-платы KiCad в GLB.
//
// Имена образов не настраиваются: ghcr.io/<org>/<repo> и ghcr.io/<org>/<repo>-kicad
// из remote.origin.url, как делает jenkins-pipeline-lib.
//
// Джоба берёт этот файл из репозитория (нужен scm). Запуск:
//   - multibranch с discovery тегов: сборка тега = релиз, тег берётся из TAG_NAME;
//     ветки и pull request'ы этот файл не собирает (NOT_BUILT);
//   - или с параметром RELEASE_TAG, руками либо вебхуком.
// На агенте нужны docker и python3 (ci/smoke.py — только стандартная библиотека).

properties([
    disableConcurrentBuilds(),
    buildDiscarder(logRotator(numToKeepStr: '50')),
    parameters([
        string(name: 'RELEASE_TAG', defaultValue: '',
               description: 'git-тег релиза; пусто — берётся собираемый тег multibranch-джобы')
    ])
])

def release = (params.RELEASE_TAG ?: env.TAG_NAME ?: '').trim()
if (!release) {
    currentBuild.result = 'NOT_BUILT'
    currentBuild.description = 'не релиз: RELEASE_TAG пуст, и это не сборка тега'
    echo currentBuild.description
    return
}
// В workflow тег санитизируется; здесь кривой тег отклоняется: значение
// попадает в shell-команды, поэтому допускается только docker-формат.
if (!(release ==~ /[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}/)) {
    error("'${release}' не годится как docker-тег: допустимы [A-Za-z0-9_.-], первый символ [A-Za-z0-9_]")
}
def dockerTag = release == 'latest' ? 'release-latest' : release

// Имена контейнеров проверок. Агент постоянный и общий, поэтому в имени джоба и
// номер сборки; только [a-z0-9-] и не длиннее 40: имя сайдкара — ещё и DNS-имя,
// по которому к нему ходит зонд (метка DNS — до 63 символов).
def uniq = (env.BUILD_TAG ?: "build-${env.BUILD_NUMBER}").toLowerCase().replaceAll('[^a-z0-9]', '-')
if (uniq.length() > 40) {
    uniq = uniq.substring(uniq.length() - 40)
}

// Аналог concurrency group release-images, cancel-in-progress: false. В multibranch
// каждый тег — отдельная джоба, disableConcurrentBuilds их между собой не разводит,
// поэтому блокировка общая на репозиторий: релизы идут по одному, :latest — от последнего.
def group = env.BRANCH_NAME ? env.JOB_NAME.replaceFirst('/[^/]+$', '') : env.JOB_NAME

// Исходники релиза и имя образа из адреса репозитория; своё в каждой ветке parallel.
def releaseSource = { String suffix ->
    if (env.TAG_NAME == release) {
        checkout scm
    } else {
        // Тег задан параметром: checkout scm принёс бы ветку джобы, а теги multibranch
        // по умолчанию не скачивает. Те же remote и учётки, что у джобы.
        checkout([$class: 'GitSCM',
                  branches: [[name: "refs/tags/${release}"]],
                  extensions: [[$class: 'CloneOption', noTags: false, shallow: false]],
                  userRemoteConfigs: scm.userRemoteConfigs])
    }
    def source = wbDockerRelease.sourceIdentity()
    "ghcr.io/${source.organisation}/${source.repository}${suffix}".toString()
}

// Логин через отдельный DOCKER_CONFIG, push с ретраями — как у wbDockerBuild.
// Порядок как в workflow: :latest двигается только после тега релиза.
def pushBoth = { String image ->
    wbDockerRelease.withRegistryLogin([registryCredentials: 'ghcr-push']) {
        wbDockerRelease.registryCommand("docker push '${image}:${dockerTag}'", "pushing ${image}:${dockerTag}")
        wbDockerRelease.registryCommand("docker push '${image}:latest'", "pushing ${image}:latest")
    }
}

lock(resource: "release-images:${group}") {
    parallel(
        hub: {
            node('devenv-image-builder') {
                timestamps {
                    def image
                    stage('Hub: checkout') {
                        image = releaseSource('')
                        currentBuild.description = "${image}:${dockerTag}"
                    }
                    try {
                        stage('Hub: build') {
                            timeout(time: 20, unit: 'MINUTES') {
                                sh "docker build --pull --memory=2g --memory-swap=2g . --file Dockerfile " +
                                   "--tag '${image}:${dockerTag}' --tag '${image}:latest'"
                            }
                        }
                        stage('Hub: smoke') {
                            // Шлюз между сборкой и push: красный смоук — в реестр ничего не уходит.
                            // 16 минут, не 15 как в workflow: худший случай самого смоука — 15,5.
                            withEnv(["SMOKE_IMAGE=${image}:${dockerTag}",
                                     "SMOKE_NAME=smoke-${uniq}"]) {
                                try {
                                    timeout(time: 16, unit: 'MINUTES') {
                                        sh 'python3 ci/smoke.py'
                                    }
                                } finally {
                                    // Смоук держит три контейнера: <имя>, <имя>-guard, <имя>-cmd.
                                    // Убитый по таймауту их оставит, а агент не одноразовый.
                                    sh '''
                                        for suffix in "" -guard -cmd; do
                                            docker rm -f -v "$SMOKE_NAME$suffix" >/dev/null 2>&1 || true
                                        done
                                    '''
                                }
                            }
                        }
                        stage('Hub: push') {
                            timeout(time: 15, unit: 'MINUTES') {
                                pushBoth(image)
                            }
                        }
                    } finally {
                        sh "docker rmi '${image}:${dockerTag}' '${image}:latest' >/dev/null 2>&1 || true"
                    }
                }
            }
        },
        kicad: {
            node('devenv-image-builder') {
                timestamps {
                    def image
                    stage('KiCad: checkout') {
                        image = releaseSource('-kicad')
                    }
                    try {
                        stage('KiCad: build') {
                            timeout(time: 20, unit: 'MINUTES') {
                                // --provenance=false знает только buildx; старый сборщик на нём падает,
                                // а аттестаций и так не пишет
                                sh """
                                    provenance=''
                                    if docker build --help 2>/dev/null | grep -q -- '--provenance'; then
                                        provenance='--provenance=false'
                                    fi
                                    docker build --pull \$provenance kicadsvc --file kicadsvc/Dockerfile \\
                                        --tag '${image}:${dockerTag}' --tag '${image}:latest'
                                """
                            }
                        }
                        stage('KiCad: check export') {
                            // Демо-плата KiCad через HTTP-экспорт сайдкара, все 3D-модели на месте;
                            // шлюз между сборкой и push, как смоук у хаба.
                            withEnv(["KICAD_IMAGE=${image}:${dockerTag}",
                                     "KICAD_NAME=kicad-${uniq}",
                                     "KICAD_PROBE_NAME=kicad-probe-${uniq}"]) {
                                try {
                                    timeout(time: 10, unit: 'MINUTES') {
                                        sh '''
                                            set -e
                                            docker network create "$KICAD_NAME"
                                            docker run -d --name "$KICAD_NAME" --network "$KICAD_NAME" \\
                                              --memory=1536m --memory-swap=1536m "$KICAD_IMAGE"
                                            docker run --rm -i --name "$KICAD_PROBE_NAME" --network "$KICAD_NAME" \\
                                              --memory=96m --memory-swap=96m "$KICAD_IMAGE" \\
                                              python3 - "http://$KICAD_NAME:8080" <<'EOF'
import io, sys, tarfile, time, urllib.error, urllib.request
body = io.BytesIO()
with tarfile.open(fileobj=body, mode="w") as tar:
    tar.add("/usr/share/kicad/demos/pic_programmer", arcname=".")
request = urllib.request.Request(
    sys.argv[1] + "/export?board=pic_programmer.kicad_pcb&format=glb&flag=--subst-models",
    data=body.getvalue(), method="POST")
for attempt in range(30):
    try:
        answer = urllib.request.urlopen(request, timeout=300).read()
        break
    except urllib.error.HTTPError as error:
        sys.exit(f"the sidecar answered {error.code}: {error.read().decode()[-2000:]}")
    except urllib.error.URLError:
        time.sleep(1)
else:
    sys.exit("the sidecar did not answer within 30 s of starting")
with tarfile.open(fileobj=io.BytesIO(answer)) as tar:
    glb = tar.extractfile("export.glb").read()
    output = tar.extractfile("output.txt").read().decode()
missing = [line for line in output.splitlines() if "Could not add 3D model" in line]
if not glb.startswith(b"glTF") or missing:
    sys.exit(f"no GLB, or 3D models not found: {missing[:5]}\\n{output[-2000:]}")
print(f"sidecar ok: {len(glb)} bytes of GLB, every 3D model found")
EOF
                                        '''
                                    }
                                } finally {
                                    // В workflow за этим следил одноразовый раннер.
                                    sh '''
                                        docker rm -f "$KICAD_PROBE_NAME" >/dev/null 2>&1 || true
                                        docker rm -f "$KICAD_NAME" >/dev/null 2>&1 || true
                                        docker network rm "$KICAD_NAME" >/dev/null 2>&1 || true
                                    '''
                                }
                            }
                        }
                        stage('KiCad: push') {
                            timeout(time: 15, unit: 'MINUTES') {
                                pushBoth(image)
                            }
                        }
                    } finally {
                        sh "docker rmi '${image}:${dockerTag}' '${image}:latest' >/dev/null 2>&1 || true"
                    }
                }
            }
        }
    )
}
