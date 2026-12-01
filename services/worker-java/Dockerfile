# NexaFlow render worker (Java 21): FreeMarker document rendering and SpEL approval routing.
# One image, three lab containers (render-docs, render-contracts, rules-approvals), selected with LAB_MODULE.
#
# Build context: the repository root (app/).

# ---------------------------------------------------------------- build (unit tests run here)
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY services/worker-java/pom.xml ./pom.xml
RUN mvn -B -q -Dstyle.color=never dependency:go-offline
COPY services/worker-java/src ./src
RUN mvn -B -Dstyle.color=never -Dsurefire.printSummary=true package

# ---------------------------------------------------------------- runtime
FROM eclipse-temurin:21-jre
RUN groupadd --system --gid 10001 svc-render \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
            --shell /usr/sbin/nologin svc-render
COPY --from=build /build/target/worker.jar /opt/worker/worker.jar
COPY --from=build /build/target/worker-tests.jar /opt/worker/test/worker-tests.jar
COPY --from=build /build/target/test-lib/junit-platform-console-standalone.jar /opt/worker/test/junit-platform-console-standalone.jar
COPY services/worker-java/run-tests /opt/worker/run-tests
RUN chmod 0755 /opt/worker/run-tests && chmod -R a+rX /opt/worker
ENV WORKER_STATE_DIR=/srv/worker \
    WORKER_PORT=8700
USER 10001:10001
WORKDIR /opt/worker
EXPOSE 8700
CMD ["java", "-Xmx64m", "-XX:MaxMetaspaceSize=64m", "-Xss512k", "-XX:+UseSerialGC", "-XX:-UsePerfData", \
     "-XX:TieredStopAtLevel=1", "-XX:ReservedCodeCacheSize=16m", "-Djava.io.tmpdir=/tmp", \
     "-jar", "/opt/worker/worker.jar"]
